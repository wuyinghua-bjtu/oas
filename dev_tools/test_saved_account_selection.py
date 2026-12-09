import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo


class SavedAccountSelectionTests(unittest.TestCase):
    def task(self):
        task = object.__new__(LoginAccount)
        task.device = Mock()
        task.screenshot = Mock()
        task.appear = Mock(return_value=False)
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
        task.O_SA_ACCOUNT_ACCOUNT_LIST = Mock(roi=(460, 280, 440, 330))
        task.click = Mock()
        task.swipe = Mock()
        return task

    def test_two_fresh_selected_account_reads_required(self):
        task = self.task()
        task.appear.return_value = True
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single.side_effect = ['target@example.com', 'other@example.com']
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            self.assertFalse(task.selected_account_matches(AccountInfo(account='target@example.com')))
        self.assertEqual(task.screenshot.call_count, 2)

    def test_closed_dropdown_does_not_prove_correct_selection(self):
        task = self.task()
        task.O_SA_ACCOUNT_ACCOUNT_LIST.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='target@example.com', box=((20, 60), (220, 60),
                                                             (220, 90), (20, 90)))]
        task.wait_until_appear = Mock(return_value=True)
        task.selected_account_matches = Mock(return_value=False)
        with patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as banner, \
                patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            banner.return_value.detect_and_ocr.return_value = []
            self.assertFalse(task.selectAccount(AccountInfo(account='target@example.com')))
        self.assertEqual(task.device.click.call_count, 3)
        task.device.click.assert_called_with(580, 355, control_name='saved_account_row')
        task.click.assert_not_called()

    def test_verified_selection_succeeds(self):
        task = self.task()
        task.appear.return_value = True
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single.return_value = 'target@example.com'
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            self.assertTrue(task.selected_account_matches(AccountInfo(account='target@example.com')))
        self.assertEqual(task.screenshot.call_count, 2)


if __name__ == '__main__':
    unittest.main()
