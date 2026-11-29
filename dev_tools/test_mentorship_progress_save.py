import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tasks.Mentorship.apprentice_souls import _save


class ProgressSaveTests(unittest.TestCase):
    def test_temporary_windows_lock_retries_atomic_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.json'
            path.write_text('{"confirmed_wins": 4}', encoding='utf-8')
            real_replace = os.replace
            error = PermissionError('temporarily locked')
            error.winerror = 32
            attempts = []

            def replace(source, destination):
                attempts.append(source)
                if len(attempts) < 3:
                    self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['confirmed_wins'], 4)
                    raise error
                real_replace(source, destination)

            with patch('tasks.Mentorship.apprentice_souls.os.replace', side_effect=replace), \
                    patch('tasks.Mentorship.apprentice_souls.time.sleep'):
                _save(path, {'confirmed_wins': 5})
            self.assertEqual(len(attempts), 3)
            self.assertEqual(len(set(attempts)), 1)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {'confirmed_wins': 5})
            self.assertFalse(list(Path(directory).glob('*.tmp')))

    def test_persistent_denial_preserves_old_and_pending_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.json'
            path.write_text('{"confirmed_wins": 4}', encoding='utf-8')
            error = PermissionError('access denied')
            error.winerror = 5
            with patch('tasks.Mentorship.apprentice_souls.os.replace', side_effect=error) as replace, \
                    patch('tasks.Mentorship.apprentice_souls.time.sleep'):
                with self.assertRaises(PermissionError):
                    _save(path, {'confirmed_wins': 5})
            self.assertEqual(replace.call_count, 6)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {'confirmed_wins': 4})
            pending = list(Path(directory).glob('*.tmp'))
            self.assertEqual(len(pending), 1)
            self.assertEqual(json.loads(pending[0].read_text(encoding='utf-8')), {'confirmed_wins': 5})

    def test_non_windows_permission_error_is_not_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.json'
            with patch('tasks.Mentorship.apprentice_souls.os.replace', side_effect=PermissionError()) as replace, \
                    patch('tasks.Mentorship.apprentice_souls.time.sleep') as sleep:
                with self.assertRaises(PermissionError):
                    _save(path, {'confirmed_wins': 4})
            replace.assert_called_once()
            sleep.assert_not_called()

    def test_previous_failed_temporary_file_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'progress.json'
            previous = path.with_suffix('.tmp')
            previous.write_text('{"pending": true}', encoding='utf-8')
            _save(path, {'confirmed_wins': 4})
            self.assertEqual(json.loads(previous.read_text(encoding='utf-8')), {'pending': True})


if __name__ == '__main__':
    unittest.main()
