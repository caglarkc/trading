#!/usr/bin/env python3
"""Upload sealed bundles via narrowly scoped rclone; verify a full readback."""
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import time
import uuid


def rclone_arguments(config, project):
    return [str(project / 'bin' / 'rclone'), '--config', config['rclone_config'],
            '--log-level', 'ERROR', '--contimeout', '20s', '--timeout', '2m',
            '--retries', '3', '--low-level-retries', '5']


def run_checked(arguments):
    result = subprocess.run(arguments, capture_output=True)
    if result.returncode:
        # Provider error output can contain request parameters. Never log it verbatim.
        raise RuntimeError('Rclone operation failed, exit=' + str(result.returncode))
    return result.stdout


def upload_and_verify(path, expected_hash, expected_bytes, config, project):
    base = rclone_arguments(config, project)
    remote = config['rclone_remote'].rstrip('/') + '/' + path.name
    run_checked(base + ['copyto', str(path), remote, '--immutable', '--checksum',
                        '--drive-chunk-size', '32M', '--transfers', '1', '--checkers', '2'])
    metadata = json.loads(run_checked(base + ['lsjson', remote, '--stat']))
    if metadata.get('Size') != expected_bytes or not metadata.get('ID'):
        raise ValueError('Remote object metadata mismatch')
    digest, count = hashlib.sha256(), 0
    process = subprocess.Popen(base + ['cat', remote], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for chunk in iter(lambda: process.stdout.read(1024 * 1024), b''):
            count += len(chunk)
            if count > expected_bytes:
                raise ValueError('Remote object exceeds sealed size')
            digest.update(chunk)
        if process.wait() != 0 or count != expected_bytes or digest.hexdigest() != expected_hash:
            raise ValueError('Independent Drive download checksum mismatch')
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait()
        process.stdout.close()
    return {'verification': 'download_sha256', 'verified_sha256': digest.hexdigest(),
            'verified_bytes': count, 'drive_file_id': metadata['ID'],
            'parent_folder_id': config['folder_id'],
            'verified_at': dt.datetime.now(dt.timezone.utc).isoformat()}


def checkpoint(batches, config, project, packing):
    name = 'checkpoint-' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex
    plain = batches.root / 'outbox' / (name + '.sqlite3')
    compressed = plain.with_suffix('.sqlite3.gz')
    with sqlite3.connect(plain) as target:
        batches.db.backup(target)
    with plain.open('rb') as source, gzip.open(compressed, 'wb', compresslevel=6) as target:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            target.write(block)
    plain.unlink()
    receipt = upload_and_verify(compressed, packing.file_hash(compressed), compressed.stat().st_size,
                                config, project)
    pointer = batches.root / 'latest-cloud-checkpoint.json'
    pointer.write_text(json.dumps({'name': compressed.name, **receipt}))
    run_checked(rclone_arguments(config, project) + ['copyto', str(pointer),
                config['rclone_remote'].rstrip('/') + '/' + pointer.name, '--checksum'])
    compressed.unlink()


def loop(root, config_path, project, packing, stop):
    state_path = root / 'drive-state.json'
    while not stop.is_set():
        phase, extra, delay = 'idle', {}, 10
        batches = None
        try:
            config = json.loads(config_path.read_text())
            if (root / 'PAUSE').exists():
                phase = 'paused_by_user'
            elif not config.get('rclone_config') or not Path(config['rclone_config']).exists():
                phase = 'awaiting_drive_authorization'
            else:
                batches = packing.Batches(root)
                row = batches.db.execute("SELECT * FROM drive_batches WHERE state='ready' ORDER BY created_at LIMIT 1").fetchone()
                if row:
                    phase = 'uploading'
                    state_path.write_text(json.dumps({'phase': phase, 'batch_id': row['id'], 'updated_at': time.time()}))
                    path = root / 'outbox' / row['name']
                    receipt = upload_and_verify(path, row['sha256'], row['bytes'], config, project)
                    if not (root / 'PAUSE').exists():
                        extra = batches.verify(row['id'], receipt, config['folder_id'])
                        batches.db.execute("INSERT OR REPLACE INTO settings VALUES('checkpoint_needed','1')")
                        batches.db.commit()
                        checkpoint(batches, config, project, packing)
                        batches.db.execute("UPDATE settings SET value='0' WHERE key='checkpoint_needed'")
                        batches.db.commit()
                        phase = 'verified_and_pruned'
                        delay = 1
                else:
                    pending = batches.db.execute("SELECT value FROM settings WHERE key='checkpoint_needed'").fetchone()
                    if pending and pending[0] == '1':
                        checkpoint(batches, config, project, packing)
                        batches.db.execute("UPDATE settings SET value='0' WHERE key='checkpoint_needed'")
                        batches.db.commit()
                        phase = 'checkpoint_verified'
        except BlockingIOError:
            phase = 'waiting_for_batch_lock'
        except Exception as exc:
            phase, extra, delay = 'upload_error', {'error_type': type(exc).__name__}, 300
        finally:
            if batches:
                batches.close()
        state_path.write_text(json.dumps({'phase': phase, **extra, 'updated_at': time.time()}))
        stop.wait(delay)
