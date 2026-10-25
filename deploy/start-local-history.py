#!/usr/bin/env python3
"""Start/inspect/stop the collector from the authorized desktop session.

launchd-owned Python may require additional Desktop-folder permissions. A child
of the desktop session keeps its existing access; the heartbeat restarts it.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stop', action='store_true')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--status', action='store_true')
    args = parser.parse_args()
    project = Path(__file__).resolve().parent.parent
    runtime = project / 'runtime' / 'historical'
    root = runtime / 'archive'
    pid_path = runtime / 'collector.pid'
    pid = int(pid_path.read_text()) if pid_path.exists() else 0
    running = False
    if pid:
        command = subprocess.run(['ps', '-p', str(pid), '-o', 'command='], capture_output=True, text=True).stdout
        running = str(project / 'deploy' / 'run-local-history.py') in command and str(root) in command
    if args.stop:
        (root / 'PAUSE').touch()
        if running:
            os.killpg(pid, signal.SIGTERM)
        print(json.dumps({'phase': 'paused_by_user', 'was_running': running}))
        return
    if args.resume:
        (root / 'PAUSE').unlink(missing_ok=True)
    if args.status or running or (root / 'PAUSE').exists():
        print(json.dumps({'running': running, 'pid': pid, 'paused': (root / 'PAUSE').exists()}))
        return
    with (runtime / 'collector.log').open('ab') as out, (runtime / 'collector-error.log').open('ab') as err:
        child = subprocess.Popen([sys.executable, '-u', str(project / 'deploy' / 'run-local-history.py'),
                                  '--root', str(root), '--env-file', str(project / '.env.historical'),
                                  '--config', str(runtime / 'drive-config.json')],
                                 cwd=project, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                 start_new_session=True)
    pid_path.write_text(str(child.pid))
    print(json.dumps({'running': True, 'pid': child.pid}))


if __name__ == '__main__':
    main()
