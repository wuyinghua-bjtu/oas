import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.GuildQuickParticipation.courtyard import return_from_courtyard_affairs, claimed_rewards_visible


class CourtyardReturnTests(unittest.TestCase):
    def test_single_reward_with_close_prompt_is_recognized(self):
        reader = Mock()
        reader.detect_and_ocr.side_effect = [
            [], [SimpleNamespace(ocr_text='点击空白处关闭')],
            [SimpleNamespace(ocr_text='赠送好友红心心')]]
        with patch('tasks.GuildQuickParticipation.courtyard.RuleOcr', return_value=reader):
            self.assertTrue(claimed_rewards_visible(Mock()))

    def test_single_reward_without_close_prompt_is_not_recognized(self):
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='赠送好友红心')]
        with patch('tasks.GuildQuickParticipation.courtyard.RuleOcr', return_value=reader):
            self.assertFalse(claimed_rewards_visible(Mock()))

    def test_bottom_menu_requires_two_fresh_frames(self):
        task = Mock()
        task.appear.return_value = False
        reader = Mock()
        reader.detect_and_ocr.return_value = []
        with patch('tasks.GuildQuickParticipation.courtyard.RuleOcr', return_value=reader), \
                patch('tasks.GuildQuickParticipation.courtyard.claimed_rewards_visible', return_value=False), \
                patch('tasks.GuildQuickParticipation.courtyard.affairs_page_visible', return_value=False), \
                patch('tasks.GotoMain.script_task.ScriptTask._main_menu_visible', return_value=True), \
                patch('tasks.GuildQuickParticipation.courtyard.sleep'):
            self.assertTrue(return_from_courtyard_affairs(task))
        self.assertEqual(task.screenshot.call_count, 2)
        task.device.click.assert_not_called()

    def test_affairs_overlay_does_not_count_as_courtyard(self):
        task = Mock()
        task.appear.return_value = False
        reader = Mock()
        reader.detect_and_ocr.return_value = []
        with patch('tasks.GuildQuickParticipation.courtyard.RuleOcr', return_value=reader), \
                patch('tasks.GuildQuickParticipation.courtyard.claimed_rewards_visible', return_value=False), \
                patch('tasks.GuildQuickParticipation.courtyard.affairs_page_visible', side_effect=[True, False, False]), \
                patch('tasks.GotoMain.script_task.ScriptTask._main_menu_visible', return_value=True), \
                patch('tasks.GuildQuickParticipation.courtyard.sleep'):
            self.assertTrue(return_from_courtyard_affairs(task))
        self.assertEqual(task.screenshot.call_count, 3)
        task.device.click.assert_called_once_with(43, 37, control_name='guild_courtyard_back')


if __name__ == '__main__':
    unittest.main()
