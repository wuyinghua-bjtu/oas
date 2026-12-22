import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import TaskEnd
from tasks.FindJade.report import current_period
from tasks.FindJade.script_task import ScriptTask


class FindJadeScheduleTests(unittest.TestCase):
    def task(self, profile='oas_leveling'):
        task = object.__new__(ScriptTask)
        task.config = SimpleNamespace(config_name=profile)
        task.device = Mock()
        task.set_next_run = Mock()
        return task

    def test_leveling_morning_completion_schedules_evening_at_1930(self):
        task = self.task()
        now = datetime(2026, 12, 21, 6, 30)
        with patch('tasks.FindJade.script_task.datetime') as clock:
            clock.now.return_value = now
            task.next_run('FindJade', success=True)
        task.set_next_run.assert_called_once_with(
            'FindJade', server=False, target=now.replace(hour=19, minute=30))

    def test_leveling_morning_time_is_unchanged(self):
        for hour in (0, 19, 23):
            with self.subTest(hour=hour):
                task = self.task()
                now = datetime(2026, 12, 21, hour, 0)
                target = now.replace(hour=5, minute=1) + timedelta(days=int(hour >= 19))
                with patch('tasks.FindJade.script_task.datetime') as clock:
                    clock.now.return_value = now
                    task.next_run('FindJade', success=True)
                task.set_next_run.assert_called_once_with('FindJade', server=False, target=target)

    def test_other_profile_keeps_original_evening_time(self):
        task = self.task('oas1')
        now = datetime(2026, 12, 21, 7, 0)
        with patch('tasks.FindJade.script_task.datetime') as clock:
            clock.now.return_value = now
            task.next_run('FindJade', success=True)
        task.set_next_run.assert_called_once_with(
            'FindJade', server=False, target=now.replace(hour=18, minute=5))

    def test_saved_due_time_after_refresh_defers_before_device_or_reporting(self):
        for hour, minute, second in ((18, 0, 0), (18, 1, 0), (18, 59, 59), (19, 0, 0), (19, 29, 59)):
            with self.subTest(hour=hour, minute=minute, second=second):
                task = self.task()
                now = datetime(2026, 12, 21, hour, minute, second)
                with patch('tasks.FindJade.script_task.datetime') as clock, \
                        patch('tasks.FindJade.script_task.importlib.reload') as reload_module:
                    clock.now.return_value = now
                    with self.assertRaises(TaskEnd):
                        task.run()
                reload_module.assert_not_called()
                self.assertEqual(task.device.mock_calls, [])
                self.assertFalse(hasattr(task, 'cooperation_report'))
                task.set_next_run.assert_called_once_with(
                    'FindJade', server=False, target=now.replace(hour=19, minute=30, second=0))

    def test_leveling_run_proceeds_at_1930(self):
        task = self.task()
        with patch('tasks.FindJade.script_task.datetime') as clock, \
                patch('tasks.FindJade.script_task.importlib.reload', side_effect=StopIteration) as reload_module:
            clock.now.return_value = datetime(2026, 12, 21, 19, 30)
            with self.assertRaises(StopIteration):
                task.run()
        reload_module.assert_called_once()
        task.set_next_run.assert_not_called()
        self.assertEqual(task.device.mock_calls, [])

    def test_evening_start_uses_existing_refresh_period(self):
        task = self.task()
        start = task._evening_start(datetime(2026, 12, 21, 6, 30))
        self.assertEqual(start, datetime(2026, 12, 21, 19, 30))
        self.assertEqual(ScriptTask.refresh_period(start), current_period(start))
        self.assertEqual(current_period(start), start.replace(hour=18, minute=0))

    def test_failure_keeps_one_minute_retry(self):
        task = self.task()
        now = datetime(2026, 12, 21, 20, 15)
        with patch('tasks.FindJade.script_task.datetime') as clock:
            clock.now.return_value = now
            task.next_run('FindJade', success=False)
        task.set_next_run.assert_called_once_with(
            'FindJade', server=False, target=now + timedelta(minutes=1))
