"""Local, per-run pause control shared by the tower worker and desktop panel."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
from uuid import uuid4

from filelock import FileLock, Timeout


class StaleObservation(Exception):
    """No input was sent. Discard the observation and take a fresh screenshot."""


class PauseControl:
    def __init__(self, profile, root=Path('log') / 'tower300-pause'):
        if not re.fullmatch(r'[\w-]+', profile):
            raise ValueError('Invalid profile name')
        self.profile = profile
        self.root = root
        self.path = root / (profile + '.json')
        self.owner = FileLock(str(self.path.with_suffix('.owner')), timeout=0)
        self.gate = FileLock(str(self.path.with_suffix('.gate')), timeout=3)

    def _read(self):
        return json.loads(self.path.read_text(encoding='utf-8'))

    def _write(self, data):
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(data), encoding='utf-8')
        temporary.replace(self.path)

    def _owner_active(self):
        # A process exit releases the Windows file lock, even if the JSON remains.
        probe = FileLock(self.owner.lock_file, timeout=0)
        try:
            with probe:
                return False
        except Timeout:
            return True

    @contextmanager
    def run(self):
        self.root.mkdir(parents=True, exist_ok=True)
        # Acquire the gate first so a client can never see an old run's JSON
        # under a new run's owner lock.
        with self.gate:
            self.owner.acquire()
            try:
                self._write({'profile': self.profile, 'run': uuid4().hex,
                             'generation': 0, 'paused': False, 'blocked': False})
            except BaseException:
                self.owner.release()
                raise
        try:
            yield self
        finally:
            self.owner.release()

    def state(self):
        with self.gate:
            return self._read() if self._owner_active() else None

    def set_paused(self, run, paused):
        with self.gate:
            data = self._read() if self._owner_active() else None
            if data is None or data['run'] != run:
                raise ValueError('This run has ended. Refresh and select the active run.')
            if data['paused'] != paused:
                data.update(paused=paused, generation=data['generation'] + 1)
                self._write(data)
            return data

    def set_blocked(self, generation, blocked):
        with self.action(generation) as data:
            if data['blocked'] != blocked:
                data['blocked'] = blocked
                self._write(data)

    @contextmanager
    def action(self, generation):
        # Hold only until dispatch, never until a battle or an ADB reply ends.
        with self.gate:
            data = self._read()
            if data['paused'] or data['generation'] != generation:
                raise StaleObservation()
            yield data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('list', 'pause', 'resume'))
    parser.add_argument('profile', nargs='?')
    parser.add_argument('run', nargs='?')
    args = parser.parse_args()
    try:
        if args.command == 'list':
            root = Path('log') / 'tower300-pause'
            items = []
            for path in sorted(root.glob('*.json')):
                item = PauseControl(path.stem, root).state()
                if item is not None:
                    items.append(item)
            value = {'items': items}
        else:
            if not args.profile or not args.run:
                parser.error('profile and run are required')
            value = PauseControl(args.profile).set_paused(args.run, args.command == 'pause')
    except (OSError, ValueError, Timeout) as error:
        value = {'error': str(error)}
    # ASCII JSON round-trips profile names through Windows PowerShell pipes.
    print(json.dumps(value))


if __name__ == '__main__':
    main()
