import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError, RequestHumanTakeover
from tasks.GroupedAwakening.session_guard import wait_after_session_loss


class GroupSessionRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.participant = Mock()
        self.frame = SimpleNamespace(shape=(720, 1280, 3))

    def test_waits_for_two_consecutive_login_frames_without_input(self):
        device = self.participant.device
        device.screenshot.side_effect = [self.frame, self.frame, RequestHumanTakeover(), self.frame, self.frame]
        with patch('tasks.GroupedAwakening.session_guard.time.sleep'), patch(
                'tasks.GroupedAwakening.session_guard.current_login_page_visible',
                side_effect=[False, True, True, True]):
            wait_after_session_loss(self.participant)
        self.assertEqual(device.screenshot.call_count, 5)
        self.participant.screenshot.assert_not_called()
        device.click.assert_not_called()
        device.click_record_clear.assert_called_once()
        self.assertEqual(self.participant._remote_login_ocr_text, '')

    def test_unrecognized_page_times_out_without_input(self):
        self.participant.device.screenshot.return_value = self.frame
        with patch('tasks.GroupedAwakening.session_guard.time.sleep'), patch(
                'tasks.GroupedAwakening.session_guard.time.monotonic', side_effect=[0, .1, 1.1]), patch(
                'tasks.GroupedAwakening.session_guard.current_login_page_visible', return_value=False):
            with self.assertRaisesRegex(GameStuckError, '未能核实登录页'):
                wait_after_session_loss(self.participant, timeout=1)
        self.participant.device.click.assert_not_called()

    def test_explicit_sdk_error_is_not_swallowed(self):
        self.participant.device.screenshot.side_effect = RequestHumanTakeover('SDK login expired')
        with self.assertRaisesRegex(RequestHumanTakeover, 'SDK login expired'):
            wait_after_session_loss(self.participant)
        self.participant.device.screenshot.assert_called_once()
        self.participant.device.click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
