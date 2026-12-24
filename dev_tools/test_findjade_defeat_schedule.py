import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import TaskEnd
from tasks.FindJade.script_task import ScriptTask


class FindJadeDefeatScheduleTests(unittest.TestCase):
    def run_cycle(self, now, reasons, *, skipped=False):
        task = ScriptTask.__new__(ScriptTask)
        accounts = [SimpleNamespace(character='Test sender', svr='Test server', is_valid=lambda: True)]
        if skipped:
            accounts.append(SimpleNamespace(character='Unscanned', svr='Test server', is_valid=lambda: True))
        task.config = SimpleNamespace(config_name='oas_leveling')
        task.fade_conf = SimpleNamespace(sup_account_list=accounts, invite_info_list=[])
        events = [dict(sender_deferred=True, sender_deferred_reason=reason, sender_completed=False)
                  for reason in reasons]
        task.cooperation_report = SimpleNamespace(
            config_name='oas_leveling',
            scan_workflow={'scanned': ['Test sender'], 'skipped': {'Unscanned': {'reason': 'fixture'}} if skipped else {}},
            accounts={account.character: {'status': 'scanned'} for account in accounts}, records={},
            account_key=lambda account: account.character,
            account_status=Mock(), restore_assist_deferred=Mock(),
            sender_pending=lambda account: events if account is accounts[0] else [],
        )
        task.scan_before_inviting = Mock()
        task.switch_support_account = Mock()
        task.set_next_run = Mock()
        with patch('tasks.FindJade.script_task.datetime') as clock:
            clock.now.return_value = now
            with self.assertRaises(TaskEnd):
                task.run_find_jade()
        task.switch_support_account.assert_not_called()
        self.assertFalse(task.report_completed)
        self.assertTrue(all(event['sender_deferred'] and not event['sender_completed'] for event in events))
        return task

    def test_only_confirmed_defeat_schedules_evening_without_marking_complete(self):
        now = datetime(2026, 12, 24, 10, 55)
        task = self.run_cycle(now, ['协作探索战斗失败，已停止避免重复消耗体力'])
        task.set_next_run.assert_called_once_with('FindJade', server=False, target=now.replace(hour=19, minute=30))
        self.assertIn('已安排下个周期', task.report_status)

    def test_evening_defeat_schedules_next_morning(self):
        now = datetime(2026, 12, 24, 22, 55)
        task = self.run_cycle(now, ['Sender soul battle did not succeed'])
        task.set_next_run.assert_called_once_with('FindJade', server=False,
                                                 target=(now + timedelta(days=1)).replace(hour=5, minute=1))

    def test_other_deferred_reason_does_not_delay_recovery(self):
        now = datetime(2026, 12, 24, 10, 55)
        task = self.run_cycle(now, ['协作探索战斗失败，已停止避免重复消耗体力', '身份待确认'])
        task.set_next_run.assert_called_once_with('FindJade', server=False, target=now + timedelta(minutes=1))

    def test_incomplete_scan_still_retries(self):
        now = datetime(2026, 12, 24, 10, 55)
        task = self.run_cycle(now, ['协作探索战斗失败，已停止避免重复消耗体力'], skipped=True)
        task.set_next_run.assert_called_once_with('FindJade', server=False, target=now + timedelta(minutes=1))
        self.assertEqual(task.report_status, '部分失败，已安排重试')


if __name__ == '__main__':
    unittest.main()
