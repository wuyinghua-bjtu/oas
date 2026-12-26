"""Offline SDK-transition checks; no real device is created."""
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from module.exception import GameSessionExpiredError, GameStuckError
from tasks.Component.SwitchAccount.login_account import LoginAccount, sdk_account_login_visible
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo


class LoginEntryTests(unittest.TestCase):
    def test_unknown_disappearance_transition_has_deadline(self):
        task = self.task(lambda *args: True)
        with patch('tasks.Component.SwitchAccount.login_account.time.monotonic', side_effect=[0, 0, 31]):
            with self.assertRaisesRegex(GameStuckError, 'within 30 seconds'):
                task.ui_click_until_disappear(object(), stop=object())
        self.assertEqual(task.screenshot.call_count, 1)
        task.device.click.assert_not_called()

    def test_sdk_panel_requires_login_account_and_history_labels(self):
        image = SimpleNamespace(shape=(720, 1280, 3))
        for labels, expected in [
                (['登录', '其他账号登录', '上次登录1分钟前'], True),
                (['进入游戏', '其他账号登录', '上次登录1分钟前'], False),
                (['登录', '其他账号登录'], False),
                (['登录', '上次登录1分钟前'], False)]:
            with self.subTest(labels=labels), \
                    patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader:
                reader.return_value.detect_and_ocr.return_value = [SimpleNamespace(ocr_text=text) for text in labels]
                self.assertEqual(sdk_account_login_visible(image), expected)

    def test_saved_account_panel_uses_anchored_mailbox_and_login_button(self):
        image = SimpleNamespace(shape=(720, 1280, 3))
        def row(text, x, y):
            return SimpleNamespace(ocr_text=text, box=[(x - 360, y - 175)] * 4)
        account = row('sample123@16...', 630, 302)
        history = row('上次登录2小时前', 630, 364)
        login = row('登录', 640, 445)
        cases = [([account, history, login], True),
                 ([account, history, row('进入游戏', 640, 445)], False),
                 ([row('sample123@16...', 630, 210), history, login], False),
                 ([account, history, row('登录', 640, 550)], False),
                 ([account, row('other@16...', 630, 323), history, login], False),
                 ([account, history, login, login], False),
                 ([account, login], False)]
        with patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader:
            for rows, expected in cases:
                with self.subTest(expected=expected, rows=rows):
                    reader.return_value.detect_and_ocr.return_value = rows
                    self.assertEqual(sdk_account_login_visible(image), expected)

    def test_verified_saved_panel_does_not_close_over_matching_welcome_banner(self):
        def visible(frame, rule, task):
            return rule is task.I_CHECK_LOGIN_FORM

        task = self.task(visible)
        task.device.click_record = []
        task.close_account_selector = Mock()
        task.account_selector_open = Mock(return_value=True)
        task.login_banner_matches = Mock(return_value=True)
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single.return_value = 'sample123@16...'
        task.submit_account_login = Mock(return_value=True)
        task.switch_character = Mock(return_value=True)
        account = AccountInfo(character='测试角色', account='sample123@163.com')
        with patch('tasks.Component.SwitchAccount.login_account.sdk_account_login_visible',
                   side_effect=lambda image: task.frame <= 5), \
                patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader, \
                patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            reader.return_value.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='sample123@16..')]
            # Simulate the foreground disappearing after submission only.
            task.submit_account_login.side_effect = lambda: setattr(task, 'frame', 5) or True
            task.account_selector_open.side_effect = lambda: task.frame <= 5
            self.assertTrue(task.login(account))
        task.close_account_selector.assert_not_called()
        task.login_banner_matches.assert_not_called()
        self.assertEqual(reader.return_value.detect_and_ocr.call_count, 2)
        task.submit_account_login.assert_called_once_with()
        task.switch_character.assert_called_once_with('测试角色')

    def test_clipped_saved_panel_rejects_conflicting_read_or_roster(self):
        from tasks.Component.SwitchAccount.sdk_identity import SdkIdentity
        account = AccountInfo(account='sample123@163.com')
        peer = AccountInfo(account='sample123@16.example')
        for second, roster in (('other@16..', (account,)), ('sample123@16..', (account, peer))):
            with self.subTest(second=second, roster=roster):
                task = self.task(lambda *args: False)
                task.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
                task.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single.return_value = 'sample123@16...'
                with patch('tasks.Component.SwitchAccount.login_account.sdk_account_login_visible', return_value=True), \
                        patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader, \
                        patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
                    reader.return_value.detect_and_ocr.side_effect = [
                        [SimpleNamespace(ocr_text='sample123@16..')], [SimpleNamespace(ocr_text=second)]]
                    self.assertFalse(task.verify_saved_account_panel(SdkIdentity(account, roster)))
                task.device.click.assert_not_called()

    def test_sdk_overlay_uses_verified_login_center_not_background_entry(self):
        task = self.task(lambda frame, rule, task: rule is task.I_CHECK_LOGIN_FORM)
        task.appear_then_click = Mock()
        row = SimpleNamespace(ocr_text='登录', box=[[156, 38], [224, 38], [224, 75], [156, 75]])
        with patch('tasks.Component.SwitchAccount.login_account.sdk_account_login_visible',
                   side_effect=lambda image: task.frame < 2), \
                patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader, \
                patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            reader.return_value.detect_and_ocr.return_value = [row]
            self.assertTrue(task.submit_account_login())
        task.device.click.assert_called_once_with(640, 446, control_name='sdk_verified_account_login')
        task.appear_then_click.assert_not_called()

    def task(self, visible):
        task = object.__new__(LoginAccount)
        task.frame = 0
        task.device = Mock()
        def screenshot():
            task.frame += 1
        task.screenshot = Mock(side_effect=screenshot)
        task.appear = Mock(side_effect=lambda rule: visible(task.frame, rule, task))
        task.ocr_appear = Mock(return_value=False)
        task.click = Mock()
        return task

    def test_user_center_is_a_valid_resume_entry(self):
        task = self.task(lambda frame, rule, t: rule is t.I_SA_SWITCH_ACCOUNT_BTN)
        self.assertTrue(task.wait_for_login_entry())
        self.assertEqual(task.frame, 1)

    def test_transition_waits_for_fresh_login_frame(self):
        task = self.task(lambda frame, rule, t: frame >= 3 and rule is t.I_CHECK_LOGIN_FORM)
        with patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            self.assertTrue(task.wait_for_login_entry())
        self.assertEqual(task.frame, 3)

    def test_unknown_page_has_a_finite_deadline_and_no_clicks(self):
        task = self.task(lambda *args: False)
        with patch('tasks.Component.SwitchAccount.login_account.time.monotonic', side_effect=[0, 0, 1, 3]), \
                patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
            self.assertFalse(task.wait_for_login_entry(timeout=2))
        self.assertEqual(task.frame, 2)
        task.device.click.assert_not_called()
        task.device.app_stop.assert_not_called()
        task.device.app_start.assert_not_called()

    def test_remote_login_interrupt_is_preserved(self):
        task = self.task(lambda *args: False)
        task.screenshot.side_effect = GameSessionExpiredError('remote login')
        with self.assertRaises(GameSessionExpiredError):
            task.wait_for_login_entry()

    def test_stale_server_selector_is_closed_before_login_entry(self):
        for detected_by_ocr in (False, True):
            with self.subTest(detected_by_ocr=detected_by_ocr):
                def visible(frame, rule, task):
                    return ((frame == 1 and not detected_by_ocr
                             and rule is task.I_SA_CHECK_SELECT_SVR_2)
                            or (frame >= 2 and rule is task.I_CHECK_LOGIN_FORM))
                task = self.task(visible)
                task.ocr_appear.side_effect = lambda rule: detected_by_ocr and task.frame == 1
                with patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
                    self.assertTrue(task.wait_for_login_entry())
                task.click.assert_called_once_with(task.C_SA_LOGIN_FORM_CANCEL_SVR_SELECT,
                                                   interval=1.5)
                task.device.app_stop.assert_not_called()
                task.device.app_start.assert_not_called()

    def test_visible_sdk_login_form_submits_selected_account(self):
        def visible(frame, rule, task):
            if frame <= 2:
                return rule in (task.I_SA_NETEASE_GAME_LOGO, task.I_SA_ACCOUNT_LOGIN_BTN)
            return rule is task.I_CHECK_LOGIN_FORM

        task = self.task(visible)
        task.device.click_record = []
        task.account_selector_open = Mock(side_effect=lambda: task.frame <= 2)
        task.login_banner_matches = Mock(return_value=True)
        task.close_account_selector = Mock(return_value=True)
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single.return_value = 'test@example.com'
        task.submit_account_login = Mock(return_value=True)
        task.switch_character = Mock(return_value=True)
        task.ocr_appear = Mock(return_value=False)
        task.click = Mock()
        self.assertTrue(task.login(AccountInfo(character='测试角色', account='test@example.com')))
        task.submit_account_login.assert_called_once_with()
        task.close_account_selector.assert_not_called()
        task.switch_character.assert_called_once_with('测试角色')
        task.click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
