#!/usr/bin/env python3
"""Mac collector with a bounded local spool and connector-driven Drive outbox."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import threading
import time


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--env-file', required=True)
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    for line in Path(args.env_file).read_text().splitlines():
        if line and not line.startswith('#'):
            key, value = line.split('=', 1)
            os.environ[key] = value
    config = json.loads(Path(args.config).read_text())
    core = load('history_collector', 'collect-price-history.py')
    packing = load('history_batches', 'history-drive-batches.py')
    root = Path(args.root)
    archive = core.Archive(root, '2023-10-25', '2026-10-23')
    uploader = load('history_uploader', 'history-drive-uploader.py')
    stop = threading.Event()
    thread = threading.Thread(target=uploader.loop,
                              args=(root, Path(args.config), Path(__file__).resolve().parent.parent,
                                    packing, stop), daemon=True)
    thread.start()
    last_housekeeping, local_size, phase = 0, 0, 'starting'
    try:
        while True:
            if time.monotonic() - last_housekeeping >= 10:
                config = json.loads(Path(args.config).read_text())
                last_housekeeping = time.monotonic()
                local_size = packing.tree_bytes(root)
                pending = archive.db.execute("SELECT count(*) FROM jobs WHERE state='pending'").fetchone()[0]
                phase = 'collecting' if pending else 'collection_exhausted'
                if local_size >= config['local_limit_bytes'] - 2_000_000_000:
                    phase = 'waiting_for_drive'
                if shutil.disk_usage(root).free < 12 * 1024**3:
                    phase = 'waiting_for_disk'
                if (root / 'PAUSE').exists():
                    phase = 'paused_by_user'
                if phase != 'paused_by_user':
                    try:
                        batches = packing.Batches(root)
                    except BlockingIOError:
                        batches = None
                    if batches:
                        try:
                            for batch in batches.db.execute("SELECT id FROM drive_batches WHERE state='verified'").fetchall():
                                batches.prune(batch['id'])
                            batches.prepare(target=config['bundle_target_bytes'], force=not pending,
                                            limit=config['local_limit_bytes'])
                        finally:
                            batches.close()
                state = {'phase': phase, 'local_bytes': local_size,
                         'local_limit_bytes': config['local_limit_bytes'], 'pending_jobs': pending,
                         'updated_at': time.time(), 'folder_url': config['folder_url']}
                temporary = root / 'local-state.json.tmp'
                temporary.write_text(json.dumps(state))
                temporary.replace(root / 'local-state.json')
            if phase == 'collecting' and archive.step():
                continue
            time.sleep(1)
    finally:
        stop.set()
        archive.db.close()
        archive.lock.close()


if __name__ == '__main__':
    main()
