import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError, TaskEnd
from tasks.SixRealms import script_task


class AbandonHandoffTests(unittest.TestCase):
    def task(self):
        task = Mock(config=SimpleNamespace(config_name='oas1'))
        task._defeat_retries = 0
        task.in_active_battle.return_value = False
        task.resume_island_encounter.return_value = False
        task.on_moon_map.return_value = False
        task.on_trial_selection.return_value = False
        task.appear.side_effect = lambda button: button is task.I_CHECK_MAIN
        task._config.switch_soul_config.enable = False
        task._config.switch_soul_config.enable_switch_by_name = False
        task._lucky_box_pending = True
        return task

    def test_abandon_during_initial_navigation_recovers_before_running_batch(self):
        task = self.task()
        task.ui_get_current_page.side_effect = script_task.moon_sea.MoonSeaRoundAbandoned

        def start_batch():
            task.return_after_abandon.assert_called_once_with()
            self.assertNotIn('_lucky_box_pending', vars(task))
            self.assertNotIn('_startup_deadline', vars(task))

        task.run_moon_sea.side_effect = start_batch
        with patch.object(script_task.importlib, 'reload') as reload_module, self.assertRaises(TaskEnd):
            script_task.ScriptTask.run(task)
        self.assertEqual(reload_module.call_args.args[0].__name__, 'tasks.GameUi.six_reward')
        task.run_moon_sea.assert_called_once_with()
        task.enter_six_gates_by_label.assert_not_called()
        task.set_next_run.assert_called_once_with('SixRealms', success=True, finish=True)

    def test_unconfirmed_abandon_return_does_not_enter_batch_or_set_success(self):
        task = self.task()
        task.dismiss_pending_rewards.side_effect = script_task.moon_sea.MoonSeaRoundAbandoned
        task.return_after_abandon.side_effect = GameStuckError('Unconfirmed return')
        with patch.object(script_task.importlib, 'reload'), self.assertRaises(GameStuckError):
            script_task.ScriptTask.run(task)
        task.run_moon_sea.assert_not_called()
        task.set_next_run.assert_not_called()

    def test_abandon_return_dismisses_overlay_before_fallback_buttons(self):
        task = self.task()
        task.appear.side_effect = [False, True]
        with patch('tasks.GameUi.six_reward.dismiss_six_reward', return_value=True) as dismiss, \
                patch.object(script_task.moon_sea.time, 'sleep'):
            script_task.moon_sea.MoonSea.return_after_abandon(task)
        dismiss.assert_called_once()
        task.ui_reward_appear_click.assert_not_called()
        task.appear_then_click.assert_not_called()
        self.assertFalse(task._abandoning_round)
