import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import TaskEnd, GameNotRunningError
from tasks.Mentorship.script_task import ScriptTask


class CourtyardIdentityTests(unittest.TestCase):
    def test_expired_session_can_relaunch_game_on_second_attempt(self):
        device = Mock()
        device.config.script.device.handle = 'test-device'
        device.app_is_running.side_effect = [True, False, True]
        device.screenshot.side_effect = [GameNotRunningError('session expired'), None, None]
        player = Mock()
        player.ui_page_appear.return_value = True
        reader = Mock()
        reader.detect_and_ocr.return_value = []
        with patch('tasks.Mentorship.script_task.AppControl.app_start') as start, \
                patch('tasks.Mentorship.script_task.wait_for_connection', return_value=True), \
                patch('tasks.Mentorship.script_task.dismiss_souls_reward', return_value=False), \
                patch('tasks.Mentorship.script_task.dismiss_assistant_privacy', return_value=False), \
                patch('tasks.Mentorship.script_task.dismiss_phone_binding', return_value=False), \
                patch('tasks.Mentorship.script_task.dismiss_soul_fortune', return_value=False), \
                patch('tasks.Mentorship.script_task.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.script_task.time.sleep'):
            result = ScriptTask.read_identity(Mock(), player, device)
        self.assertIsNone(result)
        start.assert_called_once_with(device)
        player.nickname.assert_not_called()

    def read(self, visible, names):
        device = Mock()
        device.config.script.device.handle = 'test-device'
        device.app_is_running.return_value = True
        player = Mock()
        player.ui_page_appear.return_value = False
        navigation = Mock()
        navigation.run.side_effect = TaskEnd('return checked')
        navigation._main_menu_visible.side_effect = visible
        reader = Mock()
        reader.detect_and_ocr.side_effect = [[], *[
            [SimpleNamespace(ocr_text=name)] for name in names]]
        with patch('tasks.Mentorship.script_task.GotoMain', return_value=navigation), \
                patch('tasks.Mentorship.script_task.wait_for_connection', return_value=True), \
                patch('tasks.Mentorship.script_task.dismiss_souls_reward', return_value=False), \
                patch('tasks.Mentorship.script_task.dismiss_assistant_privacy', return_value=False), \
                patch('tasks.Mentorship.script_task.dismiss_phone_binding', return_value=False), \
                patch('tasks.Mentorship.script_task.dismiss_soul_fortune', return_value=False), \
                patch('tasks.Mentorship.script_task.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.script_task.time.sleep'), \
                patch('tasks.Mentorship.script_task.time.monotonic', side_effect=[0, 1, 2, 31]):
            result = ScriptTask.read_identity(Mock(), player, device, wait=30)
        player.nickname.assert_not_called()
        return result, reader

    def test_unknown_page_does_not_read_nickname(self):
        result, reader = self.read([False], [])
        self.assertIsNone(result)
        self.assertEqual(reader.detect_and_ocr.call_count, 1)

    def test_two_verified_courtyard_frames_accept_exact_name(self):
        result, _ = self.read([True, True, True], ['TestMentor', 'TestMentor'])
        self.assertEqual(result, 'TestMentor')

    def test_activity_title_is_never_identity(self):
        result, _ = self.read([True, True, True], ['活动总览', '活动总览'])
        self.assertIsNone(result)

    def test_one_name_frame_is_not_confirmation(self):
        result, _ = self.read([True, True, False], ['TestMentor'])
        self.assertIsNone(result)


if __name__ == '__main__':
    unittest.main()
