import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul


class SoulPanelTests(unittest.TestCase):
    def test_roster_labels_cannot_confirm_preset_panel(self):
        for words, expected in ((['喜欢中', '展示'], False),
                                (['队伍预设'], True), (['全队预设'], True), (['全队御魂预设'], True),
                                (['预设'], False), ([], False)):
            reader = Mock()
            reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text=word) for word in words]
            with patch('tasks.Component.SwitchSoul.switch_soul.RuleOcr', return_value=reader):
                self.assertEqual(SwitchSoul.soul_preset_panel_visible(Mock()), expected)

    def test_false_image_match_keeps_opening_panel(self):
        task = Mock()
        task.dismiss_optional_audio_download.return_value = False
        task.soul_preset_panel_visible.side_effect = [False, True]
        task.appear.return_value = True
        timer = Mock()
        timer.start.return_value = timer
        timer.reached.return_value = False
        with patch('tasks.Component.SwitchSoul.switch_soul.Timer', return_value=timer):
            SwitchSoul.click_preset(task)
        task.click.assert_called_once_with(task.I_SOUL_PRESET, interval=3)

    def test_unconfirmed_panel_times_out_without_group_click(self):
        task = Mock()
        task.dismiss_optional_audio_download.return_value = False
        task.soul_preset_panel_visible.return_value = False
        timer = Mock()
        timer.start.return_value = timer
        timer.reached.return_value = True
        with patch('tasks.Component.SwitchSoul.switch_soul.Timer', return_value=timer):
            with self.assertRaises(GameStuckError):
                SwitchSoul.click_preset(task)
        task.click.assert_not_called()

    def test_panel_visibility_retries_on_fresh_frames(self):
        task = Mock()
        task.soul_preset_panel_visible.side_effect = [False, False, True]
        with patch('tasks.Component.SwitchSoul.switch_soul.sleep'):
            self.assertTrue(SwitchSoul.wait_soul_preset_panel(task))
        self.assertEqual(task.screenshot.call_count, 3)

    def test_panel_visibility_gives_up_after_bounded_attempts(self):
        task = Mock()
        task.soul_preset_panel_visible.return_value = False
        with patch('tasks.Component.SwitchSoul.switch_soul.sleep'):
            self.assertFalse(SwitchSoul.wait_soul_preset_panel(task))
        self.assertEqual(task.screenshot.call_count, 3)

    def test_scroll_stops_and_reopens_when_panel_closes(self):
        task = Mock()
        task.soul_preset_panel_visible.return_value = False
        task.wait_soul_preset_panel.return_value = False
        with patch('tasks.Component.SwitchSoul.switch_soul.sleep'):
            SwitchSoul.switch_soul_one(task, 1, 1)
        task.swipe.assert_not_called()
        self.assertEqual(task.click_preset.call_count, 2)

    def test_scroll_is_bounded_when_group_names_keep_changing(self):
        task = Mock()
        task.soul_preset_panel_visible.return_value = True
        task.wait_soul_preset_panel.return_value = True
        rows = [SimpleNamespace(ocr_text=word) for word in ('A', 'B', 'C')]
        task.O_SS_GROUP_NAME.detect_and_ocr.side_effect = [rows[:1], rows[1:2], rows[2:3]]
        with patch('tasks.Component.SwitchSoul.switch_soul.sleep'):
            SwitchSoul.switch_soul_one(task, 1, 1)
        self.assertEqual(task.swipe.call_count, 3)


if __name__ == '__main__':
    unittest.main()
