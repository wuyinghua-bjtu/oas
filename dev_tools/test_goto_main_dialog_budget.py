"""Offline replay of return-to-courtyard dialog transitions."""
import unittest
from contextlib import ExitStack
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import TaskEnd
from tasks.GameUi.page import page_exploration, page_main
from tasks.GotoMain import script_task


class DialogBudgetTests(unittest.TestCase):
    def navigation(self, frames):
        task = script_task.ScriptTask.__new__(script_task.ScriptTask)
        task.device = Mock()
        task.device.app_is_running.return_value = True
        task.screenshot = Mock(side_effect=lambda: setattr(task.device, 'image', next(frames)))
        task._main_menu_visible = lambda: task.device.image == 'courtyard'
        task.appear = lambda asset: asset is task.I_CHECK_EXPLORATION and task.device.image == 'exploration'
        task.appear_then_click = Mock(side_effect=lambda asset, **options:
                                      asset is page_exploration.links[page_main]
                                      and task.device.image == 'exploration')
        dependencies = {
            'tasks.GameUi.six_reward.dismiss_six_reward': False,
            'tasks.GameUi.login_page.current_login_page_visible': False,
            'tasks.GameUi.courtyard_templates.CourtyardTemplateAssets.collapsed_menu_button': None,
            'tasks.GroupedAwakening.post_guild.dismiss_received_fragment': False,
            'tasks.GroupedAwakening.post_guild.collective_missions_visible': False,
        }
        if find_spec('tasks.GameUi.verified_reward'):
            dependencies['tasks.GameUi.verified_reward.dismiss_verified_six_realms_summary'] = False
        stack = self.enter_patches(dependencies)
        reader = stack.enter_context(patch.object(script_task, 'RuleOcr'))
        stack.enter_context(patch.object(script_task.time, 'sleep'))

        def read(image):
            labels = {'game_exit': ('确定要退出游戏?', '取消', '确认'),
                      'trial_exit': ('暂时离开', '放弃试炼')}.get(image, ())
            return [SimpleNamespace(ocr_text=label, box=((0, 0), (20, 0), (20, 20), (0, 20)))
                    for label in labels]

        reader.return_value.detect_and_ocr.side_effect = read
        return task

    def enter_patches(self, dependencies):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for target, value in dependencies.items():
            stack.enter_context(patch(target, return_value=value))
        return stack

    def test_three_clicks_across_different_dialogs_do_not_abort_on_exploration(self):
        task = self.navigation(iter(('trial_exit', 'trial_exit', 'game_exit',
                                     'exploration', 'courtyard', 'courtyard')))
        with self.assertRaisesRegex(TaskEnd, 'Goto main verified'):
            task.run()
        task.appear_then_click.assert_called_once_with(page_exploration.links[page_main], interval=2)
        self.assertEqual([call.kwargs['control_name'] for call in task.device.click.call_args_list],
                         ['GOTO_MAIN_TEMPORARILY_LEAVE_TRIAL'] * 2 + ['GOTO_MAIN_CANCEL_EXIT'])
        task.device.adb_shell.assert_not_called()

    def test_courtyard_after_third_cancel_can_still_be_verified(self):
        task = self.navigation(iter(('game_exit',) * 3 + ('courtyard', 'courtyard')))
        with self.assertRaisesRegex(TaskEnd, 'Goto main verified'):
            task.run()
        self.assertEqual(task.device.click.call_count, 3)
        task.device.adb_shell.assert_not_called()

    def test_same_dialog_on_fourth_frame_stops_before_another_click(self):
        task = self.navigation(iter(('game_exit',) * 4))
        with self.assertRaisesRegex(TaskEnd, 'repeated exit dialog'):
            task.run()
        self.assertEqual(task.device.click.call_count, 3)
        task.device.adb_shell.assert_not_called()
