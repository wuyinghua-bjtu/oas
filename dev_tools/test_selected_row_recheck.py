from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo


class SelectedRowRecheckTests(unittest.TestCase):
    def test_closed_row_after_selection_is_rechecked_without_reopening_the_list(self):
        for last_check in (True, False):
            task = LoginAccount.__new__(LoginAccount)
            task.device = Mock()
            task.screenshot = Mock()
            task.click, task.swipe, task.ui_click_until_disappear = Mock(), Mock(), Mock()
            task.O_SA_ACCOUNT_ACCOUNT_LIST = Mock(roi=(460, 280, 440, 330))
            task.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
            task.O_SA_ACCOUNT_ACCOUNT_LIST.detect_and_ocr.return_value = [
                SimpleNamespace(ocr_text='target@example.test', box=((10, 45), (220, 45),
                                                                      (220, 75), (10, 75)))]
            task.appear = Mock(side_effect=lambda rule: bool(task.device.click.call_count))
            task.wait_until_appear = Mock(return_value=True)
            task.selected_account_matches = Mock(side_effect=[False, False, last_check])
            with patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader, \
                    patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
                reader.return_value.detect_and_ocr.return_value = []
                self.assertEqual(task.selectAccount(AccountInfo(account='target@example.test')), last_check)
            task.device.click.assert_called_once_with(575, 340, control_name='saved_account_row')
            task.O_SA_ACCOUNT_ACCOUNT_LIST.detect_and_ocr.assert_called_once()
            task.ui_click_until_disappear.assert_not_called()
            task.swipe.assert_not_called()
            task.click.assert_not_called()
