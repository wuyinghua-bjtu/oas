from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo
from tasks.Mentorship.guard import GuardAction, decide_guard_invite


class IdentityBoundaryTests(TestCase):
    def test_blank_account_or_alias_never_matches_an_unrelated_row(self):
        for account in ('', '  ', '@example.test', 'user@example.test'):
            info = AccountInfo(account=account, account_alias='#  ##alias##')
            for seen in (None, '', 'other', 'username@example.test', 'user@other.test',
                         'user@example.test2', 'alias123'):
                with self.subTest(account=account, seen=seen):
                    self.assertFalse(info.is_account_alias(seen))

    def test_explicit_alias_and_known_sdk_ocr_forms(self):
        info = AccountInfo(account='user@example.test', account_alias='alias#13812340000#')
        for text in ('alias', 'user', 'user＠example.test', 'userexample.test',
                     'user@example.test 上次登录3分钟前', '138****0000，欢迎进入游戏。',
                     '账号：138＊＊＊0000'):
            self.assertTrue(info.is_account_alias(text), text)
        for text in ('138****0001', '0138****0000', '138****00000', '138****0000/138****1111'):
            self.assertFalse(info.is_account_alias(text), text)

    def test_duplicate_visible_matches_never_click(self):
        task = object.__new__(LoginAccount)
        task.device = Mock()
        task.screenshot = Mock()
        task.appear = Mock(return_value=False)
        task.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
        task.O_SA_ACCOUNT_ACCOUNT_LIST = Mock()
        task.O_SA_ACCOUNT_ACCOUNT_LIST.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='138****0000'), SimpleNamespace(ocr_text='138****0000')]
        with patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = []
            self.assertFalse(task.selectAccount(AccountInfo(account='13812340000')))
        task.device.click.assert_not_called()

    def test_truncated_domain_still_requires_full_name_and_matching_provider(self):
        info = AccountInfo(account='user@example.com')
        self.assertTrue(info.is_account_alias('user@EXAMPLE.co...'))
        self.assertFalse(info.is_account_alias('user@other.co...'))
        self.assertFalse(info.is_account_alias('user2@example.co...'))
        self.assertFalse(info.is_account_alias('user@example.co'))

    def test_empty_names_are_not_an_apprentice_match(self):
        with patch('tasks.Mentorship.guard.detect', side_effect=lambda image, kind: kind == 'guard_invite_title'):
            for name in (None, '', '   '):
                self.assertEqual(decide_guard_invite(None, None, '', name, candidate_selected=True),
                                 GuardAction.WAIT)

    def test_selected_163_suffix_requires_matching_crops_and_both_frames(self):
        for domain, second, expected in (
                ('163.com', ['longuser@16..'], True),
                ('163.com', ['longuser2@16..'], False),
                ('163.com', ['longuser@16..', 'other@16..'], False),
                ('163.com', [], False),
                ('example.com', ['longuser@16..'], False)):
            task = Mock()
            task.appear.return_value = True
            task.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single.return_value = 'longuser@16...'
            account = AccountInfo(account='longuser@' + domain)
            self.assertFalse(account.is_account_alias('longuser@16...'))
            with patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader, \
                    patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
                reader.return_value.detect_and_ocr.side_effect = [
                    [SimpleNamespace(ocr_text='longuser@16..')],
                    [SimpleNamespace(ocr_text=s) for s in second]]
                self.assertEqual(LoginAccount.selected_account_matches(task, account), expected)
                if expected:
                    self.assertEqual(task.screenshot.call_count, 2)
                    self.assertEqual(reader.return_value.detect_and_ocr.call_count, 2)
            task.device.click.assert_not_called()
