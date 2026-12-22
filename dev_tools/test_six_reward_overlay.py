from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

from module.exception import GamePageUnknownError
from tasks.GameUi.six_reward import dismiss_six_reward


class RewardOverlayTests(unittest.TestCase):
    def setUp(self):
        image = np.full((720, 1280, 3), 175, dtype=np.uint8)
        self.task = SimpleNamespace(device=Mock(image=image), screenshot=Mock())
        self.reader = Mock()
        self.summary = '获取式神0位触发神秘事件5次13回合击败月读'

    def dismiss(self, labels):
        self.reader.return_value.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=label)] for label in labels]
        return dismiss_six_reward(self.task, self.reader)

    def test_dismiss_only_after_two_matches(self):
        self.assertTrue(self.dismiss(['获得奖励', self.summary] * 2))
        self.task.device.click.assert_called_once_with(960, 650, control_name='six_reward_dismiss')
        self.assertFalse(hasattr(self.task, 'completed'))

    def test_changed_screen_consumes_the_frame_without_clicking(self):
        self.assertTrue(self.dismiss(['获得奖励', self.summary, '庭院']))
        self.task.device.click.assert_not_called()

    def test_other_rewards_or_unconfirmed_actions_are_untouched(self):
        for label in ['获得奖励', '回合击败月读', '触发神秘事件', '确认购买' + self.summary]:
            self.assertFalse(self.dismiss(['获得奖励', label]))
        self.task.device.click.assert_not_called()

    def test_overlay_with_summary_on_both_sides_uses_confirmed_blank_area(self):
        self.task.device.image.fill(0)
        self.task.device.image[245:275, 450:830] = 175
        right = ('触发神秘事件5次', '进入宁息之屿1次')
        left = ('击败普通妖怪9只', '击败大妖3只')
        self.reader.return_value.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=text) for text in labels]
            for labels in [('获得奖励',), right, left] * 2]
        self.assertTrue(dismiss_six_reward(self.task, self.reader))
        self.task.screenshot.assert_called_once_with()
        self.task.device.click.assert_called_once_with(640, 650, control_name='six_reward_dismiss_summary_v2')
        self.assertFalse(hasattr(self.task, 'completed'))

    def test_exact_title_and_numbers_are_insufficient_without_both_sides(self):
        right = ('触发神秘事件5次', '进入宁息之屿1次')
        for left in (('击败普通妖怪9只',), ('击败普通妖怪9只', '击败大妖3只', '确认购买')):
            self.reader.return_value.detect_and_ocr.side_effect = [
                [SimpleNamespace(ocr_text=text) for text in labels]
                for labels in [('获得奖励',), right, left]]
            self.assertFalse(dismiss_six_reward(self.task, self.reader))
        self.task.screenshot.assert_not_called()
        self.task.device.click.assert_not_called()

    def test_changed_layout_does_not_click(self):
        right = ('触发神秘事件5次', '进入宁息之屿1次')
        left = ('击败普通妖怪9只', '击败大妖3只')
        self.reader.return_value.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=text) for text in labels]
            for labels in [('获得奖励',), right, left, ('获得奖励',), (self.summary,)]]
        self.assertTrue(dismiss_six_reward(self.task, self.reader))
        self.task.device.click.assert_not_called()

    def test_persistent_overlay_stops_before_fourth_click(self):
        self.task._six_reward_taps = 3
        with self.assertRaises(GamePageUnknownError):
            self.dismiss(['获得奖励', self.summary] * 2)
        self.task.device.click.assert_not_called()
