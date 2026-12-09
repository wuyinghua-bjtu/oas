import json
import tempfile
import unittest
from datetime import datetime, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.SixRealms.moon_sea.moon_sea import MoonSea


class ProgressTests(unittest.TestCase):
    def test_cooldown_retry_preserves_completed_rounds(self):
        with tempfile.TemporaryDirectory() as directory:
            progress_path = Path(directory) / 'oas1.json'
            progress_path.write_text(json.dumps({'run_key': 'original', 'retry_at': 'current', 'completed': 9}), encoding='utf-8')
            task = Mock()
            task.config.config_name = 'oas1'
            task.config.model.six_realms.scheduler.next_run = 'current'
            task._conf = SimpleNamespace(limit_time=time(8), limit_count=10)
            task.start_time = datetime.now()
            with patch('tasks.SixRealms.moon_sea.moon_sea.Path', return_value=Path(directory)):
                MoonSea._run_moon_sea(task)
            task.one.assert_called_once()
            self.assertEqual(json.loads(progress_path.read_text(encoding='utf-8'))['run_key'], 'original')

    def test_recovery_runs_only_remaining_successful_rounds(self):
        with tempfile.TemporaryDirectory() as directory:
            progress_path = Path(directory) / 'oas1.json'
            progress_path.write_text(json.dumps({'run_key': 'current', 'completed': 5}), encoding='utf-8')
            task = Mock()
            task.config.config_name = 'oas1'
            task.config.model.six_realms.scheduler.next_run = 'current'
            task._conf = SimpleNamespace(limit_time=time(8), limit_count=10)
            task.start_time = datetime.now()
            with patch('tasks.SixRealms.moon_sea.moon_sea.Path', return_value=Path(directory)):
                MoonSea._run_moon_sea(task)
            self.assertEqual(task.one.call_count, 5)
            self.assertEqual(json.loads(progress_path.read_text(encoding='utf-8'))['completed'], 10)

    def test_failed_round_does_not_update_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            progress_path = Path(directory) / 'oas1.json'
            progress_path.write_text(json.dumps({'run_key': 'current', 'completed': 5}), encoding='utf-8')
            task = Mock()
            task.config.config_name = 'oas1'
            task.config.model.six_realms.scheduler.next_run = 'current'
            task._conf = SimpleNamespace(limit_time=time(8), limit_count=10)
            task.start_time = datetime.now()
            task.one.side_effect = RuntimeError('unfinished')
            with patch('tasks.SixRealms.moon_sea.moon_sea.Path', return_value=Path(directory)):
                with self.assertRaises(RuntimeError):
                    MoonSea._run_moon_sea(task)
            self.assertEqual(json.loads(progress_path.read_text(encoding='utf-8'))['completed'], 5)
