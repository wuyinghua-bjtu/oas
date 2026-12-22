from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from module.exception import GamePageUnknownError
from tasks.GameUi.six_reward import dismiss_six_chat, dismiss_six_reward, six_chat_visible
from tasks.GlobalGame.assets import GlobalGameAssets
from tasks.SixRealms.moon_sea.moon_sea import MoonSea
from tasks.SixRealms.moon_sea.map import MoonSeaMap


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

    def test_oas1_summary_taps_clear_of_the_chat_strip(self):
        self.task.config = SimpleNamespace(config_name='oas1')
        self.task.device.image.fill(0)
        self.task.device.image[245:275, 450:830] = 175
        right = ('触发神秘事件5次', '进入宁息之屿1次')
        left = ('击败普通妖怪9只', '击败大妖3只')
        self.reader.return_value.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=text) for text in labels]
            for labels in [('获得奖励',), right, left] * 2]
        self.assertTrue(dismiss_six_reward(self.task, self.reader))
        self.task.device.click.assert_called_once_with(960, 650, control_name='six_reward_dismiss_summary_v3')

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


class ReadOnlyChatTests(unittest.TestCase):
    def setUp(self):
        self.clear = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.open_chat = self.clear.copy()
        button = GlobalGameAssets.I_CHAT_CLOSE_BUTTON
        x, y, w, h = button.roi_back
        self.open_chat[y:y + h, x:x + w] = button.image
        self.task = SimpleNamespace(config=SimpleNamespace(config_name='oas1'),
                                    device=Mock(image=self.open_chat))

    def test_read_only_chat_closes_using_arrow_without_send_text(self):
        reader = Mock(side_effect=AssertionError('chat recognition should not use OCR'))
        self.assertTrue(dismiss_six_reward(self.task, reader))
        self.task.device.click.assert_called_once_with(657, 406, control_name='six_chat_verified_collapse_arrow')
        self.task.device.adb_shell.assert_not_called()
        self.task.device.image = self.clear
        self.assertFalse(dismiss_six_chat(self.task))
        self.assertEqual(self.task._six_chat_taps, 0)

    def test_other_workers_keep_existing_behavior(self):
        self.task.config.config_name = 'oas_leveling'
        self.assertFalse(dismiss_six_reward(self.task))
        self.task.device.click.assert_not_called()

    def test_dimmed_arrow_behind_another_dialog_and_plain_frames_do_not_click(self):
        for image in (self.clear, self.open_chat // 2, self.clear[:540]):
            self.task.device.image = image
            self.assertFalse(six_chat_visible(image))
            self.assertFalse(dismiss_six_chat(self.task))
        self.task.device.click.assert_not_called()

    def test_popup_is_dismissed_before_chat_when_both_are_visible(self):
        self.open_chat[190:220, 410:870] = 175
        self.task.screenshot = Mock()
        reader = Mock()
        reader.return_value.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=label)] for label in
            ('获得奖励', '触发神秘事件5次13回合击败月读') * 2]
        self.assertTrue(dismiss_six_reward(self.task, reader))
        self.task.device.click.assert_called_once_with(960, 650, control_name='six_reward_dismiss')

    def test_chat_retry_limit_requires_no_android_back(self):
        for _ in range(3):
            self.assertTrue(dismiss_six_chat(self.task))
        with self.assertRaises(GamePageUnknownError):
            dismiss_six_chat(self.task)
        self.assertEqual(self.task.device.click.call_count, 3)
        self.task.device.adb_shell.assert_not_called()

    def test_moon_sea_reward_ocr_taps_right_of_chat(self):
        task = MoonSea.__new__(MoonSea)
        task.config = self.task.config
        task.device = self.task.device
        reader = Mock()
        reader.return_value.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='获得奖励')]
        with patch.object(MoonSeaMap, 'ui_reward_appear_click', return_value=False), \
                patch('tasks.SixRealms.moon_sea.moon_sea.RuleOcr', reader):
            self.assertTrue(task.ui_reward_appear_click())
        task.device.click.assert_called_once_with(960, 680, control_name='six_realms_verified_reward_continue')

    def test_moon_sea_recaptures_before_returning_frame_to_battle_logic(self):
        task = MoonSea.__new__(MoonSea)
        task.config = self.task.config
        task.device = self.task.device
        task.device.app_is_running.return_value = True
        task._abandoning_round = True
        frames = iter((self.open_chat, self.clear))

        def screenshot():
            task.device.image = next(frames)
            return task.device.image

        with patch.object(MoonSeaMap, 'screenshot', side_effect=screenshot) as capture, \
                patch('tasks.SixRealms.moon_sea.moon_sea.time.sleep'):
            self.assertIs(task.screenshot(), self.clear)
        self.assertEqual(capture.call_count, 2)
        task.device.click.assert_called_once_with(657, 406, control_name='six_chat_verified_collapse_arrow')
