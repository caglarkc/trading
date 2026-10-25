#!/usr/bin/env python3
"""Seal immutable raw blobs for Drive; prune only after downloaded SHA256 proof.

Uploads use the connected Drive tool. This script holds no Drive credentials.
"""
import argparse
import datetime as dt
import fcntl
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tarfile
import uuid


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def tree_bytes(root):
    total = 0
    for path in Path(root).rglob('*'):
        try:
            if path.is_file():
                total += path.stat().st_size
        except FileNotFoundError:
            pass  # A verified uploader can reclaim a blob during this scan.
    return total


class Batches:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.lock = (self.root / 'drive-batches.lock').open('a')
        fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.db = sqlite3.connect(self.root / 'manifest.sqlite3', timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS drive_batches(
            id TEXT PRIMARY KEY, name TEXT, state TEXT, bytes INTEGER,
            sha256 TEXT, drive_file_id TEXT, receipt TEXT, created_at TEXT);
          CREATE TABLE IF NOT EXISTS drive_batch_items(
            batch_id TEXT,path TEXT PRIMARY KEY,original_sha256 TEXT,
            gzip_sha256 TEXT,bytes INTEGER);
          CREATE TABLE IF NOT EXISTS cloud_blobs(
            path TEXT PRIMARY KEY,drive_file_id TEXT,batch_id TEXT,verified_at TEXT);
        ''')
        (self.root / 'outbox').mkdir(exist_ok=True)

    def close(self):
        self.db.close()
        self.lock.close()

    def prepare(self, target=1_000_000_000, force=False, limit=50_000_000_000):
        # Broken building records have no authority to delete anything. Rebuild safely.
        for row in self.db.execute("SELECT id,name FROM drive_batches WHERE state='building'").fetchall():
            for suffix in ('', '.partial'):
                path = self.root / 'outbox' / (row['name'] + suffix)
                path.unlink(missing_ok=True)
            self.db.execute('DELETE FROM drive_batch_items WHERE batch_id=?', (row['id'],))
            self.db.execute('DELETE FROM drive_batches WHERE id=?', (row['id'],))
        self.db.commit()
        candidates = self.db.execute('''SELECT DISTINCT r.path,r.sha256 FROM responses r
            WHERE NOT EXISTS(SELECT 1 FROM drive_batch_items b WHERE b.path=r.path)
            ORDER BY r.path''').fetchall()
        picked, size = [], 0
        for row in candidates:
            if len(picked) >= 5000:
                break
            path = self.root / row['path']
            if not path.is_file():
                raise ValueError('Unarchived source file missing: ' + row['path'])
            length = path.stat().st_size
            if picked and size + length > target:
                break
            picked.append((row, length))
            size += length
        if not picked or (size < target * 0.95 and not force and len(picked) < 5000):
            return None
        # Room for the tar and metadata; the original blobs stay until verification.
        if tree_bytes(self.root) + size + 16_000_000 > limit:
            return None
        if shutil.disk_usage(self.root).free < size + 12 * 1024**3:
            return None
        batch_id = uuid.uuid4().hex
        name = 'history-' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + batch_id + '.tar'
        self.db.execute('INSERT INTO drive_batches VALUES(?,?,?,?,?,?,?,?)',
                        (batch_id, name, 'building', None, None, None, None,
                         dt.datetime.now(dt.timezone.utc).isoformat()))
        self.db.commit()
        temp = self.root / 'outbox' / (name + '.partial')
        index = {'version': 1, 'batch_id': batch_id, 'blobs': [], 'responses': [],
                 'range': json.loads(self.db.execute("SELECT value FROM settings WHERE key='range'").fetchone()[0])}
        with tarfile.open(temp, mode='w', format=tarfile.PAX_FORMAT) as archive:
            for row, length in picked:
                path = self.root / row['path']
                digest = hashlib.sha256()
                with gzip.open(path, 'rb') as raw:
                    for chunk in iter(lambda: raw.read(1024 * 1024), b''):
                        digest.update(chunk)
                if digest.hexdigest() != row['sha256']:
                    raise ValueError('Original source checksum mismatch')
                compressed_hash = file_hash(path)
                archive.add(path, arcname=row['path'], recursive=False)
                index['blobs'].append({'path': row['path'], 'sha256': row['sha256'],
                                       'gzip_sha256': compressed_hash, 'bytes': length})
                index['responses'].extend(dict(r) for r in self.db.execute('SELECT * FROM responses WHERE path=?', (row['path'],)))
                self.db.execute('INSERT INTO drive_batch_items VALUES(?,?,?,?,?)',
                                (batch_id, row['path'], row['sha256'], compressed_hash, length))
            body = json.dumps(index, ensure_ascii=False).encode()
            info = tarfile.TarInfo('bundle-manifest.json')
            info.size = len(body)
            archive.addfile(info, io.BytesIO(body))
        with temp.open('rb') as stream:
            os.fsync(stream.fileno())
        final = temp.with_suffix('')
        os.replace(temp, final)
        descriptor = os.open(final.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        self.db.execute("UPDATE drive_batches SET state='ready',bytes=?,sha256=? WHERE id=?",
                        (final.stat().st_size, file_hash(final), batch_id))
        self.db.commit()
        return dict(self.db.execute('SELECT * FROM drive_batches WHERE id=?', (batch_id,)).fetchone())

    def verify(self, batch_id, receipt, folder_id):
        row = self.db.execute('SELECT * FROM drive_batches WHERE id=?', (batch_id,)).fetchone()
        if not row:
            raise ValueError('Unknown batch')
        if (receipt.get('verification') != 'download_sha256'
            or receipt.get('parent_folder_id') != folder_id
            or receipt.get('verified_sha256') != row['sha256']
            or receipt.get('verified_bytes') != row['bytes']
            or not receipt.get('drive_file_id')):
            raise ValueError('Drive verification receipt does not match the sealed batch')
        self.db.execute("UPDATE drive_batches SET state='verified',drive_file_id=?,receipt=? WHERE id=?",
                        (receipt['drive_file_id'], json.dumps(receipt), batch_id))
        for item in self.db.execute('SELECT path FROM drive_batch_items WHERE batch_id=?', (batch_id,)).fetchall():
            self.db.execute('INSERT OR REPLACE INTO cloud_blobs VALUES(?,?,?,?)',
                            (item['path'], receipt['drive_file_id'], batch_id, receipt.get('verified_at')))
        self.db.commit()
        return self.prune(batch_id)

    def prune(self, batch_id):
        batch = self.db.execute('SELECT * FROM drive_batches WHERE id=?', (batch_id,)).fetchone()
        if not batch or batch['state'] not in ('verified', 'pruned'):
            raise ValueError('Refusing to prune an unverified upload')
        # All checks run before the first deletion. A corrupt/changed file stays local.
        items = self.db.execute('SELECT * FROM drive_batch_items WHERE batch_id=?', (batch_id,)).fetchall()
        paths = [(self.root / row['path'], row['gzip_sha256']) for row in items]
        paths.append((self.root / 'outbox' / batch['name'], batch['sha256']))
        for path, expected in paths:
            if path.exists() and (not path.is_relative_to(self.root) or file_hash(path) != expected):
                raise ValueError('Local file changed after sealing; refusing deletion')
        freed = 0
        for path, _ in paths:
            if path.exists():
                freed += path.stat().st_size
                path.unlink()
        self.db.execute("UPDATE drive_batches SET state='pruned' WHERE id=?", (batch_id,))
        self.db.commit()
        return {'batch_id': batch_id, 'freed_bytes': freed, 'drive_file_id': batch['drive_file_id']}

    def status(self):
        return {'batches': [dict(r) for r in self.db.execute('SELECT * FROM drive_batches ORDER BY created_at')],
                'local_bytes': tree_bytes(self.root),
                'cloud_blob_count': self.db.execute('SELECT count(*) FROM cloud_blobs').fetchone()[0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    prepare = sub.add_parser('prepare')
    prepare.add_argument('--force', action='store_true')
    prepare.add_argument('--target-bytes', type=int, default=1_000_000_000)
    sub.add_parser('status')
    verify = sub.add_parser('verify')
    verify.add_argument('--batch-id', required=True)
    verify.add_argument('--receipt', required=True)
    verify.add_argument('--folder-id', required=True)
    sub.add_parser('checkpoint')
    args = parser.parse_args()
    batches = Batches(args.root)
    try:
        if args.command == 'prepare':
            result = batches.prepare(target=args.target_bytes, force=args.force)
        elif args.command == 'verify':
            result = batches.verify(args.batch_id, json.loads(Path(args.receipt).read_text()), args.folder_id)
        elif args.command == 'checkpoint':
            name = 'checkpoint-' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '.sqlite3'
            path = batches.root / 'outbox' / name
            with sqlite3.connect(path) as destination:
                batches.db.backup(destination)
            result = {'path': str(path), 'sha256': file_hash(path), 'bytes': path.stat().st_size}
        else:
            result = batches.status()
        print(json.dumps(result))
    finally:
        batches.close()


if __name__ == '__main__':
    main()
