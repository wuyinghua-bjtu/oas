import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import TaskEnd
from tasks.GuildQuickParticipation.script_task import ScriptTask, reload_account_switching


class GuildCycleResumeTests(unittest.TestCase):
    def test_repeated_sdk_blocker_keeps_completed_stages_and_notifies_once(self):
        from tasks.FindJade import script_task as find_jade
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'oas_leveling').mkdir()
            path = root / 'oas_leveling' / '2026-12-17.json'
            completed = {'点赞和友情点': '完成', '狩猎战和领奖': '已退出'}
            path.write_text(json.dumps({'date': '2026-12-17', 'accounts': {'done': completed}}), encoding='utf-8')
            task = Mock()
            task.config.config_name = 'oas_leveling'
            done, pending = [SimpleNamespace(character=name) for name in ('done', 'pending')]
            roster = [done, pending, SimpleNamespace(character='peer')]
            task.config.find_jade.sup_account_list = roster
            with patch('tasks.GuildQuickParticipation.script_task.Path', return_value=root), \
                    patch('tasks.GuildQuickParticipation.script_task.datetime') as clock, \
                    patch('tasks.GuildQuickParticipation.script_task.select_accounts', return_value=[done, pending]), \
                    patch('tasks.GuildQuickParticipation.script_task.reload_account_switching'), \
                    patch('tasks.GuildQuickParticipation.script_task.notify_result', return_value=True) as notify, \
                    patch('tasks.GuildQuickParticipation.script_task.perform_friend_actions') as friends, \
                    patch.object(find_jade.ScriptTask, 'switch_support_account',
                                 side_effect=find_jade.PendingSdkSelection(pending)) as switch:
                clock.now.return_value = datetime(2026, 12, 17, 18)
                clock.fromisoformat.side_effect = datetime.fromisoformat
                for _ in range(2):
                    with self.assertRaisesRegex(TaskEnd, '等待核实登录账号'):
                        ScriptTask.run(task)
            self.assertEqual(switch.call_count, 2)
            for call in switch.call_args_list:
                self.assertEqual(call.args, (task, pending))
                self.assertIs(call.kwargs['sdk_login_roster'], roster)
            notify.assert_called_once()
            friends.assert_not_called()
            ledger = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(ledger['status'], '等待核实登录账号')
            self.assertEqual(ledger['accounts'], {'done': completed, 'pending': {}})

    def test_reload_updates_shared_account_adapter_without_running_device_actions(self):
        from tasks.Component.SwitchAccount import switch_account
        from tasks.FindJade import script_task as find_jade_module
        from tasks.GuildQuickParticipation import script_task as guild_module

        with patch.object(guild_module, 'SwitchAccount'), \
                patch.object(find_jade_module, 'SwitchAccount'), \
                patch.object(guild_module.importlib, 'reload', side_effect=lambda module: module) as reload_module:
            reload_account_switching()
            self.assertIs(guild_module.SwitchAccount, switch_account.SwitchAccount)
            self.assertIs(find_jade_module.SwitchAccount, switch_account.SwitchAccount)
        self.assertEqual([call.args[0].__name__ for call in reload_module.call_args_list], [
            'tasks.Restart.login', 'tasks.Component.SwitchAccount.login_account',
            'tasks.Component.SwitchAccount.exit_game', 'tasks.Component.SwitchAccount.switch_account'])
