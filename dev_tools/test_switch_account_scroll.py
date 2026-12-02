import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo


class AccountScrollTests(unittest.TestCase):
    def task(self, pages, at_bottom=False):
        task = object.__new__(LoginAccount)
        task.device = Mock()
        task.screenshot = Mock()
        task.appear = Mock(side_effect=lambda rule: at_bottom and
                           rule is task.I_SA_ACCOUNT_DROP_DOWN_ADD_ACCOUNT)
        task.O_SA_ACCOUNT_ACCOUNT_LIST = Mock(roi=(460, 280, 440, 330))
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
        task.O_SA_ACCOUNT_ACCOUNT_LIST.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=text, box=((10, 80), (180, 80), (180, 100)))
             for text in page] for page in pages]
        task.swipe = Mock()
        task.click = Mock()
        task.wait_until_appear = Mock(return_value=True)
        task.close_account_selector = Mock(return_value=True)
        return task

    def test_bottom_start_searches_backwards(self):
        task = self.task([['other'], ['target']], at_bottom=True)
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'), \
                patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = []
            self.assertTrue(task.selectAccount(AccountInfo(account='target')))
        swipe = task.swipe.call_args_list[0].args[0]
        self.assertLess(swipe.roi_front[1], swipe.roi_back[1])

    def test_stalled_forward_scan_reverses(self):
        task = self.task([['other'], ['other'], ['other'], ['target']])
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'), \
                patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = []
            self.assertTrue(task.selectAccount(AccountInfo(account='target')))
        swipes = [call.args[0] for call in task.swipe.call_args_list]
        self.assertGreater(swipes[0].roi_front[1], swipes[0].roi_back[1])
        self.assertLess(swipes[-1].roi_front[1], swipes[-1].roi_back[1])
        for swipe in swipes:
            self.assertGreaterEqual(min(swipe.roi_front[1], swipe.roi_back[1]), 350)
            self.assertLessEqual(max(swipe.roi_front[1], swipe.roi_back[1]) + 10, 530)

    def test_missing_account_stops_after_both_boundaries(self):
        task = self.task([['other']] * 6)
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'), \
                patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = []
            self.assertFalse(task.selectAccount(AccountInfo(account='target')))
        task.click.assert_not_called()
        task.device.app_start.assert_not_called()
        task.device.app_stop.assert_not_called()


if __name__ == '__main__':
    unittest.main()
