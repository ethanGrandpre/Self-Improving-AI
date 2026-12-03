#!/usr/bin/env python3
"""Protected launcher and text fallback. No prompts needed to begin evolution."""
import argparse
import json
from pathlib import Path
import signal
import sys
import time

from protected.supervisor import Supervisor
from protected.inference import hardware

def main():
    parser = argparse.ArgumentParser(description='Recursive Lab: local, measured software evolution')
    parser.add_argument('--data', type=Path, default=Path.home()/'Library/Application Support/RecursiveLab')
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--no-autostart', action='store_true')
    parser.add_argument('--check', action='store_true', help='Check hardware, sandbox, model and storage; do not evolve')
    parser.add_argument('--benchmark', action='store_true')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--emergency-stop', action='store_true', help='Latch stop and signal running supervisor')
    args = parser.parse_args()
    if args.status:
        state = args.data/'active.json'
        print(state.read_text() if state.exists() else 'Not initialized')
        return 0
    if args.emergency_stop:
        from protected.storage import Store
        store = Store(args.data)
        store.set('emergency_latched', True)
        print('Emergency stop latched; running supervisor polls this independent control.')
        return 0
    s = Supervisor(args.data)
    s.acquire_lock()
    try:
        if args.check:
            report = {'hardware': hardware(), 'data': str(s.root), 'checks': {}}
            for name, callback in [('sandbox', lambda: s.runner.run(s.source, {'action': 'health'})[0]),
                                   ('model', s.model.initialize)]:
                try:
                    report['checks'][name] = {'ok': True, 'result': callback()}
                except Exception as exc:
                    report['checks'][name] = {'ok': False, 'error': str(exc)}
            print(json.dumps(report, indent=2))
            return 0 if all(c['ok'] for c in report['checks'].values()) else 1
        if args.benchmark:
            print(json.dumps(s.benchmark(), indent=2))
            return 0
        if not args.headless:
            from protected.gui import launch
            return launch(s, not args.no_autostart)
        signal.signal(signal.SIGINT, lambda *_: s.stop())
        signal.signal(signal.SIGTERM, lambda *_: s.stop())
        if not args.no_autostart:
            s.start()
        latest = 0
        while not s.stopped.wait(.5):
            if s.store.get('emergency_latched', False):
                s.stop(emergency=True)
            for event in reversed(s.store.events(30)):
                if event['id'] > latest:
                    print(f'[{event["kind"]}] {event["message"]}', flush=True)
                    latest = event['id']
        return 0
    finally:
        s.close()

if __name__ == '__main__':
    sys.exit(main())
