import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from module.exception import GameStuckError
from script import Script
from tasks.SixRealms.moon_sea.moon_sea import MoonSeaProgressGuard, MoonSea
from tasks.SixRealms.moon_sea.map import MoonSeaMap
from tasks.SixRealms.common import MoonSeaType


class ProgressGuardTests(unittest.TestCase):
    def test_entered_island_stops_coordinate_retries(self):
        task = Mock()
        task.in_active_battle.return_value = False
        task.island_encounter_visible.return_value = True
        MoonSeaMap.enter_island(task, MoonSeaType.island100, (0, 0, 0, 0))
        task.click.assert_not_called()
        task.click_visible_island_label.assert_not_called()

    def test_static_nonbattle_times_out_despite_clicks(self):
        guard = MoonSeaProgressGuard(0)
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        guard.observe(image, 0)
        with self.assertRaises(GameStuckError):
            guard.observe(image, 121)

    def test_battle_has_longer_budget(self):
        guard = MoonSeaProgressGuard(0)
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        guard.observe(image, 0)
        guard.observe(image, 121, battle=True)
        with self.assertRaises(GameStuckError):
            guard.observe(image, 301, battle=True)

    def test_real_change_resets_budget(self):
        guard = MoonSeaProgressGuard(0)
        guard.observe(np.zeros((720, 1280, 3), dtype=np.uint8), 0)
        guard.observe(np.full((720, 1280, 3), 20, dtype=np.uint8), 119)
        guard.observe(np.full((720, 1280, 3), 20, dtype=np.uint8), 121)
        self.assertEqual(guard.changed_at, 119)

    def test_round_deadline_cleanup_on_failure(self):
        task = Mock()
        task._one.side_effect = GameStuckError('stalled')
        with self.assertRaises(GameStuckError):
            MoonSea.one(task)
        self.assertNotIn('_round_deadline', task.__dict__)


class SixRealmsRecoveryTests(unittest.TestCase):
    @patch('tasks.Restart.login.LoginHandler')
    def test_recovery_login_timeout_is_bounded_and_restores_capture(self, handler_class):
        runner = self.runner()
        runner.device.package = 'com.netease.onmyoji'
        runner.device.last_screenshot_black = False
        original_capture = handler_class.return_value.screenshot
        handler_class.return_value._app_handle_login.side_effect = lambda: handler_class.return_value.screenshot()
        with patch('script.time.monotonic', side_effect=[0, 181]):
            self.assertFalse(Script._restart_game_after_failure(runner, 'SixRealms', 0))
        self.assertIs(handler_class.return_value.screenshot, original_capture)
        original_capture.assert_not_called()
        runner.device.app_stop.assert_called_once()
        runner.device.app_start.assert_called_once()

    def runner(self):
        runner = object.__new__(Script)
        runner.config_name = 'oas1'
        runner.config = Mock()
        runner.config.script.error.handle_error = True
        runner.device = Mock()
        runner.device.image = np.zeros((8, 8, 3), dtype=np.uint8)
        runner.failure_record = {}
        runner.exception_handler = Mock()
        runner._restart_game_after_failure = Mock(return_value=True)
        runner._report_final_failure = Mock()
        return runner

    def test_exhaustion_defers_without_stopping_scheduler_or_losing_checkpoint(self):
        runner = self.runner()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'oas1.json'
            path.write_text(json.dumps({'run_key': 'original', 'completed': 4}), encoding='utf-8')
            with patch('script.Path', return_value=Path(directory)):
                self.assertFalse(runner._handle_recoverable_failure('SixRealms', GameStuckError('stuck'), 0))
                self.assertEqual(runner._recovered_task_retry, 'SixRealms')
                self.assertFalse(runner._handle_recoverable_failure('SixRealms', GameStuckError('stuck'), 0))
                self.assertTrue(runner._handle_recoverable_failure('SixRealms', GameStuckError('stuck'), 0))
            progress = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(progress['completed'], 4)
            self.assertEqual(progress['run_key'], 'original')
            self.assertEqual(progress['retry_at'], str(runner.config.task_delay.call_args.kwargs['target']))
        self.assertEqual(runner._restart_game_after_failure.call_count, 2)
        self.assertNotIn('_script_end_requested', runner.__dict__)
        self.assertNotIn('_recovered_task_retry', runner.__dict__)
        self.assertNotIn('SixRealms', runner._task_failures)
        self.assertEqual(runner.failure_record['SixRealms'], 0)
        runner.device.app_stop.assert_not_called()


if __name__ == '__main__':
    unittest.main()
