import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError, TaskEnd
from tasks.WantedQuests.script_task import ScriptTask


class WantedRecoveryTests(unittest.TestCase):
    def test_preset_confirmation_uses_shared_stacked_toast_detector(self):
        task = Mock()
        with patch('tasks.WantedQuests.script_task.SwitchSoul.preset_already_equipped',
                   return_value=True) as confirmation:
            self.assertTrue(ScriptTask.preset_already_equipped(task))
        confirmation.assert_called_once_with(task)

    def make_task(self):
        task = Mock()
        task.config.model.wanted_quests = SimpleNamespace(
            wanted_quests_config=SimpleNamespace(unwanted_boss_names=''),
            switch_soul_config=SimpleNamespace(enable=False, enable_switch_by_name=False))
        task.get_config.return_value.cooperation_only = False
        task.complete_traced_quests.return_value = True
        return task

    def test_prework_failure_returns_safely_before_retry(self):
        task = self.make_task()
        task.pre_work.side_effect = [GameStuckError('unrecognized board'), True]
        with patch('tasks.GotoMain.script_task.ScriptTask') as navigation:
            navigation.return_value.run.side_effect = TaskEnd('unconfirmed return')
            with self.assertRaises(TaskEnd):
                ScriptTask.run(task)
        self.assertEqual(task.pre_work.call_count, 2)
        navigation.return_value.run.assert_called_once()
        task.complete_traced_quests.assert_called_once()
        task.next_run.assert_called_once()

    def test_retries_are_bounded_and_never_mark_success(self):
        task = self.make_task()
        task.pre_work.return_value = False
        with patch('tasks.GotoMain.script_task.ScriptTask') as navigation:
            navigation.return_value.run.side_effect = TaskEnd('return checked')
            with self.assertRaises(TaskEnd):
                ScriptTask.run(task)
        self.assertEqual(task.pre_work.call_count, 3)
        self.assertEqual(navigation.return_value.run.call_count, 2)
        task.complete_traced_quests.assert_not_called()
        task.next_run.assert_not_called()
        task.set_next_run.assert_called_once()
        self.assertNotIn('success', task.set_next_run.call_args.kwargs)

    def test_soul_entry_failure_uses_same_bounded_recovery(self):
        task = self.make_task()
        task.config.model.wanted_quests.switch_soul_config.enable = True
        task.ui_goto.return_value = False
        with patch('tasks.GotoMain.script_task.ScriptTask') as navigation:
            navigation.return_value.run.side_effect = TaskEnd('return checked')
            with self.assertRaises(TaskEnd):
                ScriptTask.run(task)
        self.assertEqual(task.ui_goto.call_count, 3)
        task.run_switch_soul.assert_not_called()
        task.pre_work.assert_not_called()
        task.next_run.assert_not_called()

    def test_unknown_board_has_absolute_deadline(self):
        task = Mock()
        task.appear.return_value = True
        with patch('tasks.WantedQuests.script_task.Timer') as timer:
            timer.return_value.start.return_value.reached.return_value = True
            self.assertFalse(ScriptTask.pre_work(task))
        task.device.save_screenshot.assert_called_once_with(
            genre='wanted_quests_board_timeout', interval=0)
        task.ui_reward_appear_click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
