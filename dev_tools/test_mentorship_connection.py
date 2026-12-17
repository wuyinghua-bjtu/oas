import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.Mentorship.script_task import ScriptTask, wait_for_connection
from tasks.GameUi.login_page import current_login_page_visible


class ConnectionTests(unittest.TestCase):
    def test_current_login_sidebar_requires_verified_sdk_labels(self):
        for labels, expected in [(['扫码', '用户中心', '反馈'], True),
                                 (['用户中心', '反馈'], False),
                                 (['扫码', '反馈'], False),
                                 (['账号', '用户中心'], True)]:
            with self.subTest(labels=labels), \
                    patch('tasks.GameUi.login_page.RuleOcr') as reader:
                reader.return_value.detect_and_ocr.side_effect = [
                    [SimpleNamespace(ocr_text='进入游戏')],
                    [SimpleNamespace(ocr_text=text) for text in labels]]
                self.assertEqual(current_login_page_visible(Mock()), expected)

    def test_connection_overlay_waits_without_input(self):
        device = Mock()
        reader = Mock()
        reader.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text='正在 连接......')], []]
        with patch('tasks.Mentorship.script_task.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.script_task.time.sleep'):
            self.assertTrue(wait_for_connection(device))
        self.assertEqual(device.screenshot.call_count, 2)
        device.click.assert_not_called()
        device.adb_shell.assert_not_called()

    def test_connection_timeout_preserves_unknown(self):
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='正在连接')]
        with patch('tasks.Mentorship.script_task.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.script_task.time.monotonic', side_effect=[0, 46]):
            self.assertFalse(wait_for_connection(Mock(), wait=45))

    def test_only_one_game_restart_after_connection_timeout(self):
        device = Mock()
        device.app_is_running.return_value = True
        player = Mock()
        with patch('tasks.Mentorship.script_task.wait_for_connection', return_value=False), \
                patch('tasks.Mentorship.script_task.AppControl.app_start') as start, \
                patch('tasks.Mentorship.script_task.AppControl.app_stop') as stop, \
                patch('tasks.Mentorship.script_task.LoginHandler') as login:
            self.assertIsNone(ScriptTask.read_identity(Mock(), player, device))
        start.assert_called_once_with(device)
        stop.assert_called_once_with(device)
        login.return_value.login_with_deadline.assert_called_once_with(timeout=120, label='mentorship')
        device.emulator_stop.assert_not_called()
        device.emulator_start.assert_not_called()
        player.nickname.assert_not_called()

    def test_disabled_recovery_never_restarts_game(self):
        device = Mock()
        device.app_is_running.return_value = True
        with patch('tasks.Mentorship.script_task.wait_for_connection', return_value=False), \
                patch('tasks.Mentorship.script_task.AppControl.app_start') as start, \
                patch('tasks.Mentorship.script_task.AppControl.app_stop') as stop:
            self.assertIsNone(ScriptTask.read_identity(Mock(), Mock(), device, recover_game=False))
        start.assert_not_called()
        stop.assert_not_called()

    def test_transient_error_defers_instead_of_stopping_scheduler(self):
        with tempfile.TemporaryDirectory() as directory:
            task = Mock()
            task.config.config_name = 'oas1'
            task.config.model.mentorship.mentorship_config = SimpleNamespace(
                apprentice_name='apprentice', apprentice_server='server')
            with patch('tasks.Mentorship.script_task.Path',
                       side_effect=lambda value: Path(directory) / value), \
                    patch('tasks.Mentorship.script_task.acquire_apprentice',
                          side_effect=GameStuckError('connection timeout')):
                ScriptTask.run(task)
            task.set_next_run.assert_called_once()
            self.assertFalse(task.set_next_run.call_args.kwargs['server'])


if __name__ == '__main__':
    unittest.main()
