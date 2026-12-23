import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from module.exception import GameStuckError
from tasks.Component.SwitchAccount.connection_recovery import (
    AccountSwitchConnectionError, connection_dialog,
)
from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.Component.SwitchAccount.switch_account import SwitchAccount
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo
from tasks.FindJade.script_task import ScriptTask as FindJadeTask
from tasks.GameUi.page import page_login


MODULE = 'tasks.Component.SwitchAccount'


def ocr_row(text, x=200, y=170):
    return SimpleNamespace(ocr_text=text, box=[(x, y), (x + 44, y),
                                               (x + 44, y + 20), (x, y + 20)])


class ConnectionDialogTests(unittest.TestCase):
    def test_only_exact_modal_with_unique_in_bounds_confirmation_is_clickable(self):
        image = np.full((720, 1280, 3), 255, dtype=np.uint8)
        title = ocr_row('无法访问 服务器，请稍后再试！')
        ok = ocr_row('确定')
        cases = [([title, ok], (True, (637, 410))),
                 ([title], (True, None)),
                 ([title, ok, ok], (True, None)),
                 ([title, ocr_row('确定', y=20)], (True, None)),
                 ([ocr_row('客户端需要更新'), ok], (False, None))]
        for rows, expected in cases:
            with self.subTest(rows=rows), patch(f'{MODULE}.connection_recovery.RuleOcr') as reader:
                reader.return_value.detect_and_ocr.return_value = rows
                self.assertEqual(connection_dialog(image), expected)

    def test_cached_hint_cannot_authorize_a_click_without_fresh_text(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        with patch(f'{MODULE}.connection_recovery.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = [ocr_row('确定')]
            self.assertEqual(connection_dialog(image, hinted=True), (False, None))
            self.assertEqual(connection_dialog(image), (False, None))
            self.assertEqual(reader.call_count, 1)


class SafeReturnTests(unittest.TestCase):
    def task(self):
        task = object.__new__(LoginAccount)
        task.recover_switch_connection = True
        task.device = Mock()
        task.appear = Mock(side_effect=lambda rule: rule is task.I_CHECK_LOGIN_FORM)
        task.click = Mock()
        return task

    def test_modal_during_user_center_close_only_acknowledges_and_unwinds(self):
        task = self.task()
        frames = [object(), object(), object()]
        task.device.screenshot.side_effect = frames[1:]
        with (
            patch('tasks.base_task.BaseTask.screenshot', return_value=frames[0]),
            patch(f'{MODULE}.login_account.connection_dialog',
                  side_effect=[(True, (637, 410)), (False, None), (False, None)]) as detect,
            patch(f'{MODULE}.login_account.time.sleep'),
        ):
            with self.assertRaises(AccountSwitchConnectionError) as caught:
                task.ui_click_until_disappear(task.C_SA_LOGIN_FORM_USER_CENTER_CLOSE_BTN,
                                             stop=task.I_SA_SWITCH_ACCOUNT_BTN)
        self.assertTrue(caught.exception.returned)
        self.assertEqual([call.args[0] for call in detect.call_args_list], frames)
        task.device.click.assert_called_once_with(637, 410, control_name='switch_connection_acknowledge')
        task.click.assert_not_called()
        task.device.click_record_clear.assert_called_once()
        task.device.app_stop.assert_not_called()
        task.device.app_start.assert_not_called()

    def test_modal_reappearing_or_unknown_return_cannot_continue(self):
        for remaining in ((True, (637, 410)), (False, None)):
            with self.subTest(remaining=remaining):
                task = self.task()
                task.appear.return_value = False
                task.appear.side_effect = None
                with (
                    patch('tasks.base_task.BaseTask.screenshot'),
                    patch(f'{MODULE}.login_account.connection_dialog',
                          side_effect=[(True, (637, 410))] + [remaining] * 6),
                    patch(f'{MODULE}.login_account.time.sleep'),
                ):
                    with self.assertRaises(AccountSwitchConnectionError) as caught:
                        task.screenshot()
                self.assertFalse(caught.exception.returned)
                task.device.click.assert_called_once()
                task.device.click_record_clear.assert_not_called()

    def test_unreadable_confirmation_never_clicks(self):
        task = self.task()
        with (
            patch('tasks.base_task.BaseTask.screenshot'),
            patch(f'{MODULE}.login_account.connection_dialog', return_value=(True, None)),
        ):
            with self.assertRaises(AccountSwitchConnectionError) as caught:
                task.screenshot()
        self.assertFalse(caught.exception.returned)
        task.click.assert_not_called()
        task.device.click.assert_not_called()

    def test_other_tasks_keep_their_existing_screenshot_path(self):
        task = self.task()
        task.recover_switch_connection = False
        frame = object()
        with (
            patch('tasks.base_task.BaseTask.screenshot', return_value=frame),
            patch(f'{MODULE}.login_account.connection_dialog') as detect,
        ):
            self.assertIs(task.screenshot(), frame)
        detect.assert_not_called()

    def test_stubborn_user_center_with_no_modal_gets_one_close_click(self):
        task = self.task()
        task.appear = Mock(return_value=True)
        task.screenshot = Mock()
        with patch(f'{MODULE}.login_account.time.sleep'):
            with self.assertRaisesRegex(GameStuckError, 'User center did not close'):
                task.ui_click_until_disappear(task.C_SA_LOGIN_FORM_USER_CENTER_CLOSE_BTN,
                                             stop=task.I_SA_SWITCH_ACCOUNT_BTN)
        task.click.assert_called_once_with(task.C_SA_LOGIN_FORM_USER_CENTER_CLOSE_BTN)
        self.assertEqual(task.screenshot.call_count, 7)


class SameAccountRetryTests(unittest.TestCase):
    def test_login_switch_unwinds_to_caller_instead_of_reusing_login_state(self):
        task = object.__new__(SwitchAccount)
        task.device = Mock()
        task.screenshot = Mock()
        task.account_selector_open = Mock(return_value=False)
        task.ui_get_current_page = Mock(return_value=page_login)
        task.to_account_info = AccountInfo(account='test@example.com', character='Test01')
        task.login = Mock(side_effect=AccountSwitchConnectionError(returned=True))
        with self.assertRaises(AccountSwitchConnectionError):
            task.switchAccount(skip_harvest=True)
        task.login.assert_called_once_with(task.to_account_info)

    def test_final_login_wait_uses_the_same_connection_guard(self):
        task = object.__new__(SwitchAccount)
        task.recover_switch_connection = True
        task.device = Mock()
        task.screenshot = Mock()
        task.account_selector_open = Mock(return_value=False)
        task.ui_get_current_page = Mock(return_value=page_login)
        task.to_account_info = AccountInfo(account='test@example.com', character='Test01')
        task.login = Mock(return_value=True)

        def wait_for_login(**kwargs):
            task.screenshot.side_effect = AccountSwitchConnectionError(returned=True)
            handler.return_value.screenshot()

        with patch(f'{MODULE}.switch_account.LoginHandler') as handler:
            handler.return_value.login_with_deadline.side_effect = wait_for_login
            handler.return_value._app_handle_login.side_effect = wait_for_login
            with self.assertRaises(AccountSwitchConnectionError):
                task.switchAccount(skip_harvest=True)
            self.assertEqual(handler.return_value.login_with_deadline.call_count
                             + handler.return_value._app_handle_login.call_count, 1)

    def test_support_switch_retries_once_only_after_a_confirmed_return(self):
        player = SimpleNamespace(config=Mock(), device=Mock(), recover_switch_connection=True)
        account = AccountInfo(account='test@example.com', character='Test01')
        for recovered, second, calls in [(True, True, 2), (True, False, 2), (False, False, 1)]:
            with (
                self.subTest(recovered=recovered, second=second),
                patch('tasks.FindJade.script_task.SwitchAccount') as adapter,
                patch('tasks.FindJade.script_task.sleep') as wait,
            ):
                first, retry = Mock(), Mock()
                first.screenshot.side_effect = AccountSwitchConnectionError(returned=recovered)
                retry.appear.return_value = retry.ocr_appear.return_value = False
                retry.switchAccount.side_effect = [True] if second else [AccountSwitchConnectionError(returned=True)]
                adapter.side_effect = [first, retry]
                if second:
                    self.assertTrue(FindJadeTask.switch_support_account(player, account, sdk_login_roster=[account]))
                else:
                    with self.assertRaises(AccountSwitchConnectionError):
                        FindJadeTask.switch_support_account(player, account, sdk_login_roster=[account])
                self.assertEqual(adapter.call_count, calls)
                self.assertIs(first.recover_switch_connection, True)
                self.assertTrue(all(call.args[-1] is account for call in adapter.call_args_list))
                if recovered:
                    wait.assert_called_once_with(5)
                    retry.switchAccount.assert_called_once_with(skip_harvest=True)
                else:
                    wait.assert_not_called()
                first.click.assert_not_called()
                player.device.app_stop.assert_not_called()
                player.device.app_start.assert_not_called()


if __name__ == '__main__':
    unittest.main()
