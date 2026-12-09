import unittest
from unittest.mock import Mock

from tasks.SixRealms.moon_sea.moon_sea import MoonSea
from module.exception import GameStuckError
from tasks.SixRealms.script_task import ScriptTask
from unittest.mock import patch


class ContinueTests(unittest.TestCase):
    def test_continue_entry_skips_soul_switch_and_generic_navigation(self):
        task = Mock()
        task.in_active_battle.return_value = False
        task._defeat_retries = 0
        task.resume_island_encounter.return_value = False
        task.on_moon_map.return_value = False
        task.on_trial_selection.return_value = False
        task.appear.side_effect = lambda button: button in (task.I_MCONINUE, task.I_CHECK_MAIN)
        from module.exception import TaskEnd
        with self.assertRaises(TaskEnd):
            ScriptTask.run(task)
        task.ui_get_current_page.assert_not_called()
        task.run_switch_soul.assert_not_called()
        task.run_moon_sea.assert_called_once()

    def test_entry_navigation_uses_exploration_then_verified_label(self):
        from tasks.GameUi.page import page_exploration
        from module.exception import TaskEnd
        task = Mock()
        task.in_active_battle.return_value = False
        task._defeat_retries = 0
        task.resume_island_encounter.return_value = False
        task.on_moon_map.return_value = False
        task.on_trial_selection.return_value = False
        task._config.switch_soul_config.enable = False
        task._config.switch_soul_config.enable_switch_by_name = False
        task.appear.side_effect = lambda button: button is task.I_CHECK_MAIN
        task.ui_goto.return_value = True
        with self.assertRaises(TaskEnd):
            ScriptTask.run(task)
        task.ui_goto.assert_called_once_with(page_exploration)
        task.enter_six_gates_by_label.assert_called_once()

    def test_label_entry_includes_left_half_of_exploration_menu(self):
        from types import SimpleNamespace
        import numpy as np
        task = Mock()
        task.appear.side_effect = [False, True, True, True]
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(
            ocr_text='六道之门', box=np.array([[450, 195], [550, 195], [550, 225], [450, 225]]))]
        with patch('tasks.SixRealms.script_task.RuleOcr', return_value=reader) as factory, \
                patch('tasks.SixRealms.script_task.sleep'):
            ScriptTask.enter_six_gates_by_label(task)
        self.assertEqual(factory.call_args.kwargs['roi'], (46, 480, 1234, 240))
        task.device.click.assert_called_once_with(546, 690, control_name='six_realms_entry_label')

    def test_unconfirmed_exploration_does_not_click_entry(self):
        task = Mock()
        task.in_active_battle.return_value = False
        task._defeat_retries = 0
        task.resume_island_encounter.return_value = False
        task.on_moon_map.return_value = False
        task.on_trial_selection.return_value = False
        task._config.switch_soul_config.enable = False
        task._config.switch_soul_config.enable_switch_by_name = False
        task.appear.return_value = False
        task.ui_goto.return_value = False
        with self.assertRaises(GameStuckError):
            ScriptTask.run(task)
        task.enter_six_gates_by_label.assert_not_called()

    def test_merged_menu_text_targets_six_gates_not_adjacent_entry(self):
        from types import SimpleNamespace
        import numpy as np
        task = Mock()
        task.appear.side_effect = [False, True, True, True]
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(
            ocr_text='英杰试炼 六道之门 契灵之境',
            box=np.array([[600, 195], [1200, 195], [1200, 225], [600, 225]]))]
        with patch('tasks.SixRealms.script_task.RuleOcr', return_value=reader), \
                patch('tasks.SixRealms.script_task.sleep'):
            ScriptTask.enter_six_gates_by_label(task)
        task.device.click.assert_called_once_with(946, 690, control_name='six_realms_entry_label')

    def test_entry_label_outside_menu_does_not_click(self):
        from types import SimpleNamespace
        import numpy as np
        task = Mock()
        task.appear.side_effect = [False, True, False]
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(
            ocr_text='六道之门',
            box=np.array([[500, 20], [600, 20], [600, 40], [500, 40]]))]
        with patch('tasks.SixRealms.script_task.RuleOcr', return_value=reader):
            with self.assertRaises(GameStuckError):
                ScriptTask.enter_six_gates_by_label(task)
        task.device.click.assert_not_called()

    def test_entry_waits_through_loading_then_accepts_title(self):
        from types import SimpleNamespace
        import numpy as np
        task = Mock()
        task.appear.side_effect = [False, True, False, False, False]
        reader = Mock()
        reader.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text='六道之门',
                             box=np.array([[450, 195], [550, 195], [550, 225], [450, 225]]))],
            [], [SimpleNamespace(ocr_text='六道之门')]]
        with patch('tasks.SixRealms.script_task.RuleOcr', return_value=reader), \
                patch('tasks.SixRealms.script_task.sleep'):
            ScriptTask.enter_six_gates_by_label(task)
        self.assertEqual(task.screenshot.call_count, 3)
        task.device.click.assert_called_once_with(546, 690, control_name='six_realms_entry_label')

    def test_entry_loading_timeout_does_not_repeat_click(self):
        from types import SimpleNamespace
        import numpy as np
        task = Mock()
        task.appear.side_effect = [False, True, False, False, False, False, False]
        reader = Mock()
        reader.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text='六道之门',
                             box=np.array([[450, 195], [550, 195], [550, 225], [450, 225]]))],
            [SimpleNamespace(ocr_text='觉醒之塔')]]
        with patch('tasks.SixRealms.script_task.RuleOcr', return_value=reader), \
                patch('tasks.SixRealms.script_task.clock.monotonic', side_effect=[0, 1, 31]), \
                patch('tasks.SixRealms.script_task.sleep'):
            with self.assertRaises(GameStuckError):
                ScriptTask.enter_six_gates_by_label(task)
        task.device.click.assert_called_once()

    def test_unknown_island_attempts_center_instead_of_first_two_loop(self):
        from tasks.SixRealms.common import MoonSeaType
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        task.in_main.side_effect = [True, True, True, True, False]
        task.in_active_battle.return_value = False
        task.appear.return_value = True
        task.appear_then_click.return_value = False
        task.click.return_value = True
        task.click_visible_island_label.return_value = False
        with patch('tasks.SixRealms.moon_sea.map.time.sleep'):
            MoonSeaMap.enter_island(task, MoonSeaType.island100, (0, 0, 0, 0))
        self.assertEqual([call.args[0] for call in task.click.call_args_list],
                         [task.C_ISLAND_ENTER_1, task.C_ISLAND_ENTER_2,
                          task.C_ISLAND_ENTER_3, task.C_ISLAND_ENTER_4])

    def test_unknown_island_retry_is_bounded(self):
        from tasks.SixRealms.common import MoonSeaType
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        task.in_main.return_value = True
        task.in_active_battle.return_value = False
        task.appear_then_click.return_value = False
        task.click_visible_island_label.return_value = False
        with patch('tasks.SixRealms.moon_sea.map.time.monotonic', side_effect=[0, 1, 36]), \
                patch('tasks.SixRealms.moon_sea.map.time.sleep'):
            with self.assertRaises(GameStuckError):
                MoonSeaMap.enter_island(task, MoonSeaType.island100, (0, 0, 0, 0))
        task.click.assert_called_once_with(task.C_ISLAND_ENTER_1, interval=2)

    def test_unknown_island_stops_clicking_after_battle_starts(self):
        from tasks.SixRealms.common import MoonSeaType
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        task.in_active_battle.return_value = True
        MoonSeaMap.enter_island(task, MoonSeaType.island100, (0, 0, 0, 0))
        task.resume_active_battle.assert_called_once()
        task.click.assert_not_called()
        task.click_visible_island_label.assert_not_called()

    def test_observed_aozhan_labels_are_recognized_without_random_fallback(self):
        import numpy as np
        from types import SimpleNamespace
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        for text in ('鏖战', '嫩鏖战', '嫩塵战'):
            with self.subTest(text=text):
                task = Mock()
                reader = Mock()
                reader.detect_and_ocr.return_value = [SimpleNamespace(
                    ocr_text=text, box=np.array([[495, 265], [521, 265], [521, 291], [495, 291]]))]
                with patch('tasks.SixRealms.moon_sea.map.RuleOcr', return_value=reader), \
                        patch('tasks.SixRealms.moon_sea.map.VerticalText') as vertical:
                    self.assertTrue(MoonSeaMap.click_visible_island_label(task))
                task.device.click.assert_called_once_with(658, 498, control_name='six_realms_visible_island_entry')
                vertical.assert_not_called()

    def test_visible_center_island_label_uses_crop_offset(self):
        import numpy as np
        from types import SimpleNamespace
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='战', box=np.array([[495, 265], [521, 265], [521, 291], [495, 291]])),
            SimpleNamespace(ocr_text='13回合后', box=np.array([[923, 82], [1003, 82]]))]
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr', return_value=reader):
            self.assertTrue(MoonSeaMap.click_visible_island_label(task))
        task.device.click.assert_called_once_with(658, 498, control_name='six_realms_visible_island_entry')

    def test_vertical_island_label_is_clicked_without_summon_button(self):
        import numpy as np
        from types import SimpleNamespace
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        horizontal = Mock()
        horizontal.detect_and_ocr.return_value = []
        vertical = Mock()
        vertical.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='鏖战之屿', box=np.array([[840, 150], [880, 150], [880, 330], [840, 330]])),
            SimpleNamespace(ocr_text='召唤宁息', box=np.array([[930, 420], [990, 420], [990, 450], [930, 450]]))]
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr', return_value=horizontal), \
                patch('tasks.SixRealms.moon_sea.map.VerticalText', return_value=vertical):
            self.assertTrue(MoonSeaMap.click_visible_island_label(task))
        task.device.click.assert_called_once_with(1010, 390, control_name='six_realms_visible_island_entry')

    def test_summon_prompt_is_cancelled_before_vertical_island_lookup(self):
        import numpy as np
        from types import SimpleNamespace
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='是否消耗300万相铃召唤宁息之屿'),
            SimpleNamespace(ocr_text='取消', box=np.array([[350, 270], [400, 270], [400, 310], [350, 310]]))]
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr', return_value=reader), \
                patch('tasks.SixRealms.moon_sea.map.VerticalText') as vertical:
            self.assertTrue(MoonSeaMap.click_visible_island_label(task))
        vertical.assert_not_called()
        task.device.click.assert_called_once_with(525, 440, control_name='six_realms_cancel_unexpected_summon')

    def test_full_horizontal_island_name_does_not_require_another_ocr(self):
        import numpy as np
        from types import SimpleNamespace
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='星之屿', box=np.array([[495, 265], [560, 265], [560, 290], [495, 290]]))]
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr', return_value=reader), \
                patch('tasks.SixRealms.moon_sea.map.VerticalText') as vertical:
            self.assertTrue(MoonSeaMap.click_visible_island_label(task))
        vertical.assert_not_called()
        task.device.click.assert_called_once_with(677, 497, control_name='six_realms_visible_island_entry')

    def test_vertical_unknown_label_does_not_trigger_purchase_or_click(self):
        import numpy as np
        from types import SimpleNamespace
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = []
        vertical = Mock()
        vertical.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='召唤宁息', box=np.array([[850, 280], [900, 280], [900, 350], [850, 350]]))]
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr', return_value=reader), \
                patch('tasks.SixRealms.moon_sea.map.VerticalText', return_value=vertical):
            self.assertFalse(MoonSeaMap.click_visible_island_label(task))
        task.device.click.assert_not_called()

    def test_recognized_island_entry_has_local_deadline(self):
        from tasks.SixRealms.common import MoonSeaType
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        task.in_active_battle.return_value = False
        task.island_encounter_visible.return_value = False
        task.in_main.return_value = True
        task.click.return_value = True
        with patch('tasks.SixRealms.moon_sea.map.time.monotonic', side_effect=[0, 1, 36]):
            with self.assertRaises(GameStuckError):
                MoonSeaMap.enter_island(task, MoonSeaType.island104, (400, 300, 40, 100))
        task.click.assert_called_once_with(task.C_ISLAND_ENTER, interval=2.5)
        self.assertEqual(task.C_ISLAND_ENTER.roi_front, [408, 338, 24, 24])

    def test_full_frame_fallback_recovers_observed_ningxi_alias(self):
        import numpy as np
        from types import SimpleNamespace
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        cropped = Mock()
        cropped.detect_and_ocr.return_value = []
        vertical = Mock()
        vertical.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='4')]
        full = Mock()
        full.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='月之海', box=np.array([[104, 21], [198, 21], [198, 60], [104, 60]])),
            SimpleNamespace(ocr_text='远宁息', box=np.array([[645, 413], [676, 413], [676, 504], [645, 504]])),
            SimpleNamespace(ocr_text='召唤宁息', box=np.array([[1125, 667], [1185, 667], [1185, 705], [1125, 705]]))]
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr', side_effect=[cropped, full]), \
                patch('tasks.SixRealms.moon_sea.map.VerticalText', return_value=vertical):
            self.assertTrue(MoonSeaMap.click_visible_island_label(task))
        task.device.click.assert_called_once_with(660, 458, control_name='six_realms_visible_island_entry')

    def test_recognized_horizontal_island_click_uses_single_offset(self):
        from tasks.SixRealms.common import MoonSeaType
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        task.in_active_battle.return_value = False
        task.island_encounter_visible.return_value = True
        MoonSeaMap.enter_island(task, MoonSeaType.island104, (646, 405, 27, 42))
        self.assertEqual(task.C_ISLAND_ENTER.roi_front, [647, 484, 24, 24])

    def test_full_frame_fallback_cannot_click_map_title_or_summon_control(self):
        import numpy as np
        from types import SimpleNamespace
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        cropped = Mock()
        cropped.detect_and_ocr.return_value = []
        vertical = Mock()
        vertical.detect_and_ocr.return_value = []
        full = Mock()
        full.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='月之海', box=np.array([[104, 21], [198, 21], [198, 60], [104, 60]])),
            SimpleNamespace(ocr_text='宁息', box=np.array([[1125, 667], [1185, 667], [1185, 705], [1125, 705]]))]
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr', side_effect=[cropped, full]), \
                patch('tasks.SixRealms.moon_sea.map.VerticalText', return_value=vertical):
            self.assertFalse(MoonSeaMap.click_visible_island_label(task))
        task.device.click.assert_not_called()

    def test_recognized_island_entry_stops_when_encounter_is_visible(self):
        from tasks.SixRealms.common import MoonSeaType
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        task.in_active_battle.return_value = False
        task.island_encounter_visible.return_value = True
        MoonSeaMap.enter_island(task, MoonSeaType.island104, (400, 300, 40, 100))
        task.click.assert_not_called()

    def test_store_activation_cannot_loop_without_a_response(self):
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        task.appear.return_value = False
        task.appear_then_click.return_value = False
        with patch('tasks.SixRealms.moon_sea.map.time.monotonic', side_effect=[0, 1, 31]):
            with self.assertRaises(GameStuckError):
                MoonSeaMap.activate_store(task)
        task.appear_then_click.assert_called_once_with(task.I_M_STORE_ACTIVITY, interval=1.5)

    def test_last_island_random_entry_uses_bounded_shared_route(self):
        from tasks.SixRealms.common import MoonSeaType
        from tasks.SixRealms.moon_sea.map import MoonSeaMap
        task = Mock()
        MoonSeaMap.entry_island_random(task)
        task.enter_island.assert_called_once_with(MoonSeaType.island100, (0, 0, 0, 0))
        task.click.assert_not_called()

    def test_main_loop_resumes_stranded_encounter_before_deciding(self):
        from tasks.SixRealms.common import MoonSeaType
        task = Mock()
        task._start.return_value = False
        task.is_l103_box.return_value = False
        task.in_main.side_effect = [False, True]
        task.in_active_battle.return_value = False
        task.ui_reward_appear_click.return_value = False
        task.resume_island_encounter.return_value = True
        task.decide.return_value = (MoonSeaType.island106, 0, (0, 0, 0, 0))
        task.boss_battle.return_value = True
        MoonSea._one(task)
        task.resume_island_encounter.assert_called_once()
        task.decide.assert_called_once()
        task.boss_battle.assert_called_once()

    def test_main_loop_resumes_active_battle_without_island_clicks(self):
        from tasks.SixRealms.common import MoonSeaType
        task = Mock()
        task._start.return_value = False
        task.is_l103_box.return_value = False
        task.in_main.side_effect = [False, True]
        task.in_active_battle.return_value = True
        task.decide.return_value = (MoonSeaType.island106, 0, (0, 0, 0, 0))
        task.boss_battle.return_value = True
        MoonSea._one(task)
        task.resume_active_battle.assert_called_once()
        task.resume_island_encounter.assert_not_called()

    def test_island_name_returns_to_map_without_waiting_forever(self):
        from tasks.SixRealms.common import MoonSeaType
        task = Mock()
        task.in_main.return_value = False
        task.O_ISLAND_NAME.ocr.return_value = '月心海'
        self.assertEqual(MoonSea.island_name(task), MoonSeaType.island100)
        self.assertEqual(task.screenshot.call_count, 1)

    def test_island_name_keeps_recognized_island(self):
        from tasks.SixRealms.common import MoonSeaType
        task = Mock()
        task.in_main.return_value = True
        task.O_ISLAND_NAME.ocr.return_value = '神秘之屿'
        self.assertEqual(MoonSea.island_name(task), MoonSeaType.island102)
        task.on_moon_map.assert_not_called()

    def test_unknown_island_name_is_bounded(self):
        task = Mock()
        task.in_main.return_value = False
        task.on_moon_map.return_value = False
        task.O_ISLAND_NAME.ocr.return_value = ''
        with patch('tasks.SixRealms.moon_sea.moon_sea.time.monotonic', side_effect=[0, 16]):
            with self.assertRaises(GameStuckError):
                MoonSea.island_name(task)

    def test_trial_selection_is_resumed_without_generic_navigation(self):
        task = Mock()
        task.in_active_battle.return_value = False
        task._defeat_retries = 0
        task.resume_island_encounter.return_value = False
        task.on_moon_map.return_value = False
        task.on_trial_selection.return_value = True
        task.appear.side_effect = lambda button: button is task.I_CHECK_MAIN
        from module.exception import TaskEnd
        with self.assertRaises(TaskEnd):
            ScriptTask.run(task)
        task.ui_get_current_page.assert_not_called()
        task.run_switch_soul.assert_not_called()
        task.run_moon_sea.assert_called_once()

    def test_pending_rewards_are_cleared_before_navigation(self):
        task = Mock()
        task.cancel_leave_prompt.return_value = False
        task.cancel_store_purchase_prompt.return_value = False
        task.ui_reward_appear_click.side_effect = [True, False]
        with patch('tasks.SixRealms.script_task.sleep'):
            ScriptTask.dismiss_pending_rewards(task)
        self.assertEqual(task.screenshot.call_count, 2)
        task.ui_goto.assert_not_called()

    def test_reward_cleanup_is_bounded(self):
        task = Mock()
        task.cancel_leave_prompt.return_value = False
        task.cancel_store_purchase_prompt.return_value = False
        task.ui_reward_appear_click.return_value = True
        with patch('tasks.SixRealms.script_task.sleep'):
            with self.assertRaises(GameStuckError):
                ScriptTask.dismiss_pending_rewards(task)
        self.assertEqual(task.screenshot.call_count, 10)

    def test_reward_is_dismissed_before_result_is_checked(self):
        task = Mock()
        task.ui_reward_appear_click.side_effect = [True, False]
        task.appear.side_effect = lambda button: button is task.I_BOSS_SHARE
        task.wait_until_appear.return_value = True
        self.assertTrue(MoonSea._continue(task))
        self.assertEqual(task.screenshot.call_count, 2)
        task.in_main.assert_not_called()
        task.return_from_settlement.assert_called_once_with()

    def test_map_resume_does_not_count_completed_run(self):
        task = Mock()
        task.ui_reward_appear_click.return_value = False
        task.appear.return_value = False
        task.in_main.return_value = True
        self.assertFalse(MoonSea._continue(task))
        task.ui_click.assert_not_called()

    def test_missing_result_exit_is_not_counted(self):
        task = Mock()
        task.ui_reward_appear_click.return_value = False
        task.appear.return_value = True
        task.return_from_settlement.side_effect = GameStuckError('return not verified')
        with self.assertRaises(GameStuckError):
            MoonSea._continue(task)
        task.ui_click.assert_not_called()

    def test_finished_resume_does_not_enter_another_island(self):
        task = Mock()
        task._start.return_value = True
        MoonSea._one(task)
        task.enter_island.assert_not_called()
        task.screenshot.assert_not_called()


if __name__ == '__main__':
    unittest.main()
