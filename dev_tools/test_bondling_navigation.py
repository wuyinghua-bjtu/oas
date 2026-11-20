import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

from module.exception import GameStuckError
from tasks.GameUi.assets import GameUiAssets
from tasks.BondlingFairyland.script_task import ScriptTask
from tasks.BondlingFairyland.general_invite import bondling_capacity_confirm, bondling_partner_selected
from tasks.BondlingFairyland.battle import BondlingBattle
from tasks.BondlingFairyland.config import BondlingMode


class BondlingNavigationTests(unittest.TestCase):
    def test_stale_capture_cleanup_requires_capture_and_help_controls(self):
        for on_page, help_visible in ((False, True), (True, False), (True, True)):
            task = ScriptTask.__new__(ScriptTask)
            task.screenshot = Mock()
            task.in_catch_ui = Mock(return_value=on_page)
            task.appear = Mock(return_value=help_visible)
            task.ui_click = Mock(return_value=True)
            self.assertEqual(task.leave_stale_capture_page(), on_page and help_visible)
            self.assertEqual(task.ui_click.call_count, int(on_page and help_visible))

    def test_tomb_guard_entry_uses_current_visible_icon(self):
        self.assertEqual(tuple(ScriptTask.C_STONE_1.roi_front), (229,470,30,40))

    def test_selection_must_belong_to_target_row_and_column(self):
        from tasks.Component.GeneralInvite.assets import GeneralInviteAssets
        marker = GeneralInviteAssets.I_SELECTED.image
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.assertFalse(bondling_partner_selected(image, (478,210)))
        image[182:214, 602:635] = marker
        self.assertTrue(bondling_partner_selected(image, (478,210)))
        self.assertFalse(bondling_partner_selected(image, (800,210)))
        self.assertFalse(bondling_partner_selected(image, (478,310)))

    def test_fast_member_takeover_uses_bondling_battle_even_on_capture_failure(self):
        for captured in (False, True):
            with self.subTest(captured=captured):
                task = ScriptTask.__new__(ScriptTask)
                battle_config = object()
                task.config = SimpleNamespace(bondling_fairyland=SimpleNamespace(
                    battle_config=battle_config))
                task.limit_count = 40
                task.is_in_battle = Mock(return_value=True)
                task.run_battle = Mock(return_value=captured)
                task.run_general_battle = Mock()
                self.assertTrue(task.take_over_member_battle())
                task.run_battle.assert_called_once_with(battle_config, limit_count=40)
                task.run_general_battle.assert_not_called()

    def test_fast_member_takeover_does_not_start_from_nonbattle_page(self):
        task = ScriptTask.__new__(ScriptTask)
        task.is_in_battle = Mock(return_value=False)
        task.run_battle = Mock()
        self.assertFalse(task.take_over_member_battle())
        task.run_battle.assert_not_called()

    @patch('tasks.BondlingFairyland.battle.bondling_continue_dialog', return_value=False)
    def test_battle_returns_on_two_fresh_area_frames(self, dialog):
        task = BondlingBattle.__new__(BondlingBattle)
        task.config = SimpleNamespace(bondling_fairyland=SimpleNamespace(
            bondling_config=SimpleNamespace(bondling_mode=BondlingMode.MODE2)))
        task.device = Mock()
        task.screenshot = Mock()
        task.appear_then_click = Mock(return_value=False)
        task.appear = Mock(side_effect=lambda rule, **kw: rule is task.I_BALL_AREA)
        task.random_click_swipt = Mock()
        self.assertFalse(task.catch_battle_wait(True))
        self.assertEqual(task.screenshot.call_count, 2)
        task.random_click_swipt.assert_not_called()

    @patch('tasks.BondlingFairyland.battle.bondling_continue_dialog', return_value=True)
    def test_battle_returns_to_leader_on_continue_prompt(self, dialog):
        for captured in (False, True):
            with self.subTest(captured=captured):
                task = BondlingBattle.__new__(BondlingBattle)
                task.config = SimpleNamespace(bondling_fairyland=SimpleNamespace(
                    bondling_config=SimpleNamespace(bondling_mode=BondlingMode.MODE3)))
                task.device = Mock()
                task.screenshot = Mock()
                task.appear = Mock(return_value=False)
                task.appear_then_click = Mock(side_effect=lambda rule, **kw:
                    captured and rule is task.I_CAP_SUCCESS)
                task.random_click_swipt = Mock()
                self.assertEqual(task.catch_battle_wait(True), captured)
                task.screenshot.assert_called_once()
                task.random_click_swipt.assert_not_called()

    @patch('tasks.BondlingFairyland.general_invite.RuleOcr')
    def test_capacity_confirm_requires_warning_and_unique_buttons(self, reader):
        title = SimpleNamespace(ocr_text='无法再次获取，是否继续？')
        confirm = SimpleNamespace(ocr_text='确定', box=np.array([[270,20],[310,20],[310,50],[270,50]]))
        cancel = SimpleNamespace(ocr_text='取消')
        reader.return_value.detect_and_ocr.side_effect = [[title], [cancel, confirm]]
        self.assertEqual(bondling_capacity_confirm(None), (715, 435))
        reader.return_value.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text='大人尚未选择共鸣的阴阳师，是否继续？')], [cancel, confirm]]
        self.assertEqual(bondling_capacity_confirm(None), (715, 435))
        for rows in ([confirm], [cancel, confirm, confirm]):
            reader.return_value.detect_and_ocr.side_effect = [[title], rows]
            self.assertIsNone(bondling_capacity_confirm(None))
        reader.return_value.detect_and_ocr.side_effect = [[SimpleNamespace(ocr_text='邀请队友继续战斗')]]
        self.assertIsNone(bondling_capacity_confirm(None))

    def test_exploration_anchor_matches_both_bottom_bar_positions(self):
        rule = GameUiAssets.I_CHECK_EXPLORATION
        source = cv2.imread(rule.file)
        self.assertIsNotNone(source)
        source = cv2.cvtColor(source, cv2.COLOR_BGR2RGB)
        x, y, width, height = rule.roi_front
        anchor = (source if source.shape[:2] == (height, width)
                  else source[y:y + height, x:x + width])
        for left in (233, 820):
            with self.subTest(left=left):
                image = np.zeros((720, 1280, 3), dtype=np.uint8)
                image[691:691 + height, left:left + width] = anchor
                self.assertTrue(rule.match(image))
        self.assertFalse(rule.match(np.zeros((720, 1280, 3), dtype=np.uint8)))

    def test_failed_navigation_stops_before_battle_preparation(self):
        task = ScriptTask.__new__(ScriptTask)
        task.config = SimpleNamespace(bondling_fairyland=SimpleNamespace(
            bondling_config=SimpleNamespace(check_enable=False)))
        task.switch_soul = Mock()
        task.screenshot = Mock()
        task.appear = Mock(return_value=False)
        task.is_in_battle = Mock(return_value=False)
        task.ui_get_current_page = Mock()
        task.leave_stale_capture_page = Mock(return_value=False)
        task.ui_goto = Mock(return_value=False)
        task.goto_ball_area = Mock()
        with self.assertRaisesRegex(GameStuckError, 'before battle preparation'):
            task.run()
        task.goto_ball_area.assert_not_called()


if __name__ == '__main__':
    unittest.main()
