import json
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from module.exception import TaskEnd
from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.Component.SwitchAccount.sdk_identity import SdkIdentity
from tasks.Component.SwitchAccount.switch_account import SwitchAccount
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo
from tasks.FindJade.config import FindJade
from tasks.FindJade.report import CooperationReport
from tasks.FindJade.script_task import PendingSdkSelection, ScriptTask
from tasks.GameUi.page import page_login


def rows(*texts):
    return [NS(ocr_text=text, box=((10, 45), (220, 45), (220, 75), (10, 75))) for text in texts]


class SdkIdentityTests(unittest.TestCase):
    def test_domain_ocr_confusion_is_candidate_only(self):
        target = AccountInfo(account='login@163.com')
        seen = 'login@163.c0m'
        identity = SdkIdentity(target, [target])
        self.assertTrue(identity.candidate(seen))
        self.assertFalse(identity.direct(seen))
        self.assertFalse(identity.selected(seen, rows(seen)))
        self.assertFalse(identity.selected(seen, rows(target.account)))
        self.assertFalse(identity.candidate('l0gin@163.com'))
        self.assertFalse(identity.candidate('login@160.c0m'))
        self.assertFalse(SdkIdentity(target).candidate(seen))
        peer = AccountInfo(account=seen)
        for account in (target, peer):
            self.assertFalse(SdkIdentity(account, [target, peer]).candidate(seen))

    def test_different_clip_lengths_and_punctuation_across_both_crops(self):
        target = AccountInfo(account='login@example.org')
        identity = SdkIdentity(target, [target, AccountInfo(account='login2@example.org')])
        variants = ['login＠' + 'EXAMPLE.ORG'[:length] + dots
                    for length in range(2, len('EXAMPLE.ORG') + 1)
                    for dots in ('.', '..', '...', '....', '…', '⋯', '。', '．')]
        for crop in variants:
            self.assertFalse(identity.direct(crop))
            self.assertTrue(identity.candidate(crop))
            for wide in variants:
                self.assertTrue(identity.selected(crop, rows(wide)), (crop, wide))

    def test_distinct_logins_must_not_collide_even_through_aliases(self):
        target = AccountInfo(account='login@163.com', character='one')
        repeated = AccountInfo(account='login@163.COM', character='two')
        text = 'login@163....'
        self.assertTrue(SdkIdentity(target, [target, repeated]).selected(text, rows(text)))
        for peer in (AccountInfo(account='login@163.net'),
                     AccountInfo(account='other@example.org', account_alias='alias#login@163.net')):
            identity = SdkIdentity(target, [target, repeated, peer])
            self.assertFalse(identity.candidate(text))
            self.assertFalse(identity.selected(text, rows(text)))
            self.assertTrue(identity.direct(target.account))
        a, b = AccountInfo(account='13812340000'), AccountInfo(account='13856780000')
        self.assertFalse(SdkIdentity(a, [a, b]).candidate('138****0000'))

    def test_incomplete_contradictory_or_multiple_readings_fail_closed(self):
        target = AccountInfo(account='login@163.com')
        identity = SdkIdentity(target, [target])
        text = 'login@163....'
        for wrong in ('', 'other@163....', 'login2@163....', 'login@16x...', 'login@1…',
                      'login@163.co', 'login@163.net', 'login@@163...', 'login@163..c...'):
            self.assertFalse(identity.selected(wrong, rows(text)), wrong)
            self.assertFalse(identity.selected(text, rows(wrong)), wrong)
            self.assertFalse(identity.selected(wrong, rows(target.account)), wrong)
        self.assertFalse(identity.selected(text, rows()))
        self.assertFalse(identity.selected(text, rows(text, text)))

    def test_list_click_alone_never_authorizes_login(self):
        target = AccountInfo(account='login@163.com')
        for final, expected in [('login@163....', True), ('other@163....', False)]:
            task = object.__new__(LoginAccount)
            task.device = Mock()
            task.sdk_login_roster = [target]
            task.screenshot = Mock()
            task.appear = Mock(side_effect=lambda rule: bool(task.device.click.call_count))
            task.wait_until_appear = Mock(return_value=True)
            task.O_SA_ACCOUNT_ACCOUNT_LIST = Mock(roi=(460, 280, 440, 330))
            task.O_SA_ACCOUNT_ACCOUNT_LIST.detect_and_ocr.return_value = rows('login@163…')
            task.O_SA_ACCOUNT_ACCOUNT_SELECTED = Mock()
            task.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single.return_value = 'login@163....'
            with patch('tasks.Component.SwitchAccount.login_account.RuleOcr') as reader, \
                    patch('tasks.Component.SwitchAccount.login_account.time.sleep'):
                reader.return_value.detect_and_ocr.side_effect = [
                    [], rows('login@163....'), rows(final), rows(final), rows(final)]
                self.assertEqual(task.selectAccount(target), expected)
                self.assertEqual(task._sdk_selection_unverified, not expected)
                self.assertEqual(reader.return_value.detect_and_ocr.call_count, 3 if expected else 5)
            task.device.click.assert_called_once_with(575, 340, control_name='saved_account_row')


class RetryBudgetTests(unittest.TestCase):
    def test_grouped_caller_can_pass_roster_and_defer_unverified_saved_row(self):
        target = AccountInfo(account='sample12345@163.com', account_alias='msample12345')
        roster = [target, AccountInfo(account='another12@163.com')]
        participant = NS(config=Mock(), device=Mock())
        with patch('tasks.FindJade.script_task.SwitchAccount') as adapter:
            switch = adapter.return_value
            switch.appear.return_value = switch.ocr_appear.return_value = False
            switch.switchAccount.return_value = False
            switch._sdk_selection_unverified = True
            with self.assertRaises(PendingSdkSelection) as pending:
                ScriptTask.switch_support_account(participant, target, sdk_login_roster=roster)
            self.assertIs(pending.exception.account, target)
            self.assertIs(switch.sdk_login_roster, roster)
            self.assertIs(switch.defer_unverified_sdk, True)
            switch.switchAccount.assert_called_once_with(skip_harvest=True)

    def test_selection_failure_does_not_spend_network_retries(self):
        for deferred, calls in [(True, 1), (False, 3)]:
            switch = object.__new__(SwitchAccount)
            switch.device, switch.screenshot = Mock(), Mock()
            switch.to_account_info = AccountInfo(account='login@example.org')
            switch.account_selector_open = Mock(return_value=False)
            switch.ui_get_current_page = Mock(return_value=page_login)
            switch.defer_unverified_sdk = deferred

            def reject(account):
                switch._sdk_selection_unverified = True
                return False

            switch.login = Mock(side_effect=reject)
            with patch('tasks.Component.SwitchAccount.switch_account.time.sleep'):
                self.assertFalse(switch.switchAccount(skip_harvest=True))
            self.assertEqual(switch.login.call_count, calls)

    def test_scan_stays_on_first_pending_character_and_preserves_checkpoint(self):
        with tempfile.TemporaryDirectory() as root:
            task = object.__new__(ScriptTask)
            task.config, task.device = Mock(), Mock()
            accounts = [AccountInfo(account='login@example.org', character=str(i), svr='test')
                        for i in range(81)]
            task.fade_conf = NS(sup_account_list=accounts)
            report = task.cooperation_report = CooperationReport('test', root=root)
            roster = [report.account_key(a) for a in accounts]
            report.scan_workflow.update(roster=roster, scanned=roster[:28], notified=False)
            task.recover_account_switch = Mock()
            task.create_wanted_quests = Mock()
            with patch('tasks.FindJade.script_task.SwitchAccount') as adapter:
                switch = adapter.return_value
                switch.appear.return_value = switch.ocr_appear.return_value = False
                switch.switchAccount.return_value = False
                switch._sdk_selection_unverified = True
                with self.assertRaises(PendingSdkSelection) as pending:
                    task.scan_before_inviting(accounts)
                self.assertIs(pending.exception.account, accounts[28])
                self.assertIs(switch.sdk_login_roster, accounts)
                switch.switchAccount.assert_called_once_with(skip_harvest=True)
            task.recover_account_switch.assert_not_called()
            task.create_wanted_quests.assert_not_called()
            self.assertEqual(report.scan_workflow['scanned'], roster[:28])

    def test_ambiguity_during_recovery_does_not_restart_client(self):
        task = object.__new__(ScriptTask)
        task.device, task.ui_get_current_page, task.ui_goto = Mock(), Mock(), Mock()
        account = AccountInfo(character='pending')
        task.switch_support_account = Mock(side_effect=PendingSdkSelection(account))
        with self.assertRaises(PendingSdkSelection):
            task.recover_account_switch(account)
        task.switch_support_account.assert_called_once_with(account)
        task.device.app_stop.assert_not_called()
        task.device.app_start.assert_not_called()

    def test_scheduler_receives_one_deferred_retry_and_report(self):
        task = object.__new__(ScriptTask)
        task.config = NS(config_name='test', model=NS(), find_jade=FindJade())
        account = AccountInfo(character='pending')
        task.run_find_jade = Mock(side_effect=PendingSdkSelection(account))
        task.set_next_run = Mock()
        task.push_cooperation_report = Mock()
        raw = json.dumps({'find_jade': FindJade().model_dump()}, default=str)
        now = datetime(2026, 12, 17, 10, 15)
        with patch('pathlib.Path.read_text', return_value=raw), \
                patch('tasks.FindJade.report.CooperationReport') as report, \
                patch('tasks.FindJade.script_task.CooperationReport', report), \
                patch('tasks.FindJade.script_task.datetime') as clock, \
                patch('tasks.FindJade.script_task.importlib.reload', side_effect=lambda m: m):
            clock.now.return_value = now
            with self.assertRaises(TaskEnd):
                task.run()
        task.set_next_run.assert_called_once_with('FindJade', server=False, target=now + timedelta(minutes=1))
        report.return_value.account_status.assert_called_once_with(account, task.report_status)
        report.return_value.finish.assert_called_once_with(task.report_status)
        task.push_cooperation_report.assert_not_called()

    def test_only_completed_run_pushes_final_summary(self):
        raw = json.dumps({'find_jade': FindJade().model_dump()}, default=str)
        for error, completed in ((TaskEnd('FindJade'), False), (RuntimeError('retry'), False),
                                 (TaskEnd('FindJade'), True)):
            with self.subTest(error=error, completed=completed):
                task = object.__new__(ScriptTask)
                task.config = NS(config_name='test', model=NS(), find_jade=FindJade())
                task.push_cooperation_report = Mock()

                def run_find_jade():
                    task.report_completed = completed
                    raise error

                task.run_find_jade = run_find_jade
                with patch('pathlib.Path.read_text', return_value=raw), \
                        patch('tasks.FindJade.report.CooperationReport') as report, \
                        patch('tasks.FindJade.script_task.CooperationReport', report), \
                        patch('tasks.FindJade.script_task.importlib.reload', side_effect=lambda m: m):
                    report.return_value.notification = '尚未推送'
                    with self.assertRaises(type(error)):
                        task.run()
                    report.return_value.finish.assert_called_once_with(task.report_status)
                    if completed:
                        task.push_cooperation_report.assert_called_once_with()
                    else:
                        task.push_cooperation_report.assert_not_called()
                        self.assertEqual(report.return_value.notification, '本轮仅保存本地进度，未推送汇总')

    def test_notification_retry_skips_accepted_parts_from_previous_run(self):
        with tempfile.TemporaryDirectory() as root, patch('tasks.FindJade.script_task.sleep'):
            notifier = Mock()
            push = notifier.push
            parts = ['first', 'second']

            def submit(phase='completed', content=parts):
                report = CooperationReport('test', root=root)
                return ScriptTask.push_report_parts(report, notifier, content, phase)

            push.side_effect = [True, False]
            self.assertFalse(submit())
            self.assertEqual([call.kwargs['content'] for call in push.call_args_list], ['first', 'second'])

            push.reset_mock(side_effect=True)
            push.return_value = True
            self.assertTrue(submit())
            push.assert_called_once_with(title='协作任务汇总（2/2）', content='second')

            push.reset_mock()
            self.assertTrue(submit())
            push.assert_not_called()

            self.assertTrue(submit('before_inviting'))
            self.assertEqual([call.kwargs['content'] for call in push.call_args_list], ['first', 'second'])

            push.reset_mock()
            self.assertTrue(submit(content=['first', 'updated second']))
            push.assert_called_once_with(title='协作任务汇总（2/2）', content='updated second')
