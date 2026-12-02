import unittest
from unittest.mock import Mock, patch

from tasks.Component.SwitchAccount.login_account import LoginAccount


class AccountSelectorCloseTests(unittest.TestCase):
    def task(self, visibility):
        task = object.__new__(LoginAccount)
        task.device = Mock()
        task.device.active_app_display_id.return_value = 10
        task.screenshot = Mock()
        task.click = Mock()
        task.account_selector_open = Mock(side_effect=visibility)
        return task

    def test_closed_selector_does_not_click(self):
        task = self.task([False])
        self.assertTrue(task.close_account_selector())
        task.screenshot.assert_called_once_with()
        task.click.assert_not_called()
        task.device.adb_shell.assert_not_called()

    def test_close_click_refreshes_before_retry(self):
        task = self.task([True, False, False])
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            self.assertTrue(task.close_account_selector())
        task.click.assert_called_once_with(task.C_SA_LOGIN_FORM_ACCOUNT_CLOSE_BTN)
        self.assertEqual(task.screenshot.call_count, 2)
        task.device.adb_shell.assert_not_called()

    def test_back_uses_current_display_and_refreshes(self):
        task = self.task([True, True, True, True, False])
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            self.assertTrue(task.close_account_selector())
        task.device.adb_shell.assert_called_once_with(
            ['input', '-d', '10', 'keyevent', '4'])
        self.assertEqual(task.screenshot.call_count, 4)

    def test_stuck_selector_has_bounded_retries(self):
        task = self.task([True] * 7)
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            self.assertFalse(task.close_account_selector())
        self.assertEqual(task.click.call_count, 3)
        self.assertEqual(task.device.adb_shell.call_count, 2)
        task.device.app_start.assert_not_called()
        task.device.app_stop.assert_not_called()

    def test_click_without_disappearance_rule_fails_before_actions(self):
        task = self.task([])
        with self.assertRaises(ValueError):
            task.ui_click_until_disappear(task.C_SA_LOGIN_FORM_ACCOUNT_CLOSE_BTN)
        task.screenshot.assert_not_called()
        task.click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
