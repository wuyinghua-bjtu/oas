import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from tasks.WantedQuests import board_state
from tasks.WantedQuests.script_task import ScriptTask


class WantedRewardTests(unittest.TestCase):
    def recognize(self, texts):
        reader = Mock()
        reader.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=text)] for text in texts]
        with patch.object(board_state, 'RuleOcr', return_value=reader):
            return board_state.wanted_reward_visible(np.zeros((720, 1280, 3), dtype=np.uint8))

    def test_requires_reward_title_bounty_header_and_numeric_item(self):
        for title in ('悬赏封印', '悬賞封印'):
            with self.subTest(title=title):
                self.assertTrue(self.recognize(['获 得 奖 励', title, '20000']))

    def test_other_overlays_and_non_numeric_items_are_rejected(self):
        for texts in (['悬赏封印'], ['获得奖励', '庭院'],
                      ['获得奖励', '悬赏封印', '感谢好友'],
                      ['获得奖励', '悬赏封印', '20/30'],
                      ['获得奖励', '悬赏封印', '20000000']):
            with self.subTest(texts=texts):
                self.assertFalse(self.recognize(texts))
        self.assertFalse(board_state.wanted_reward_visible(None))

    def test_original_reward_handler_keeps_priority(self):
        task = Mock()
        with patch('tasks.WantedQuests.script_task.BaseTask.ui_reward_appear_click', return_value=True), \
                patch.object(board_state, 'wanted_reward_visible') as detector:
            self.assertTrue(ScriptTask.ui_reward_appear_click(task, screenshot=True))
        detector.assert_not_called()
        task.device.click.assert_not_called()

    def test_two_item_reward_keeps_top_border_and_retries_empty_crop_only(self):
        reader = Mock()
        reader.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text='获得奖励')], [SimpleNamespace(ocr_text='悬賞封印')],
            [], [SimpleNamespace(ocr_text='30')]]
        with patch.object(board_state, 'RuleOcr', return_value=reader) as factory:
            self.assertTrue(board_state.wanted_reward_visible(np.zeros((720, 1280, 3), dtype=np.uint8)))
        self.assertEqual([c.kwargs['roi'] for c in factory.call_args_list[-2:]],
                         [(485, 295, 320, 145), (500, 330, 280, 120)])

    def test_fallback_requires_two_fresh_confirmed_frames(self):
        for frames, expected in (([False], False), ([True, False], False), ([True, True], True)):
            with self.subTest(frames=frames):
                task = Mock()
                with patch('tasks.WantedQuests.script_task.BaseTask.ui_reward_appear_click', return_value=False), \
                        patch.object(board_state, 'wanted_reward_visible', side_effect=frames):
                    self.assertEqual(ScriptTask.ui_reward_appear_click(task), expected)
                self.assertEqual(task.screenshot.call_count, int(frames[0]))
                if expected:
                    task.device.click.assert_called_once_with(
                        950, 350, control_name='wanted_verified_reward_close')
                else:
                    task.device.click.assert_not_called()

    def test_current_board_banner_requires_dimmed_board_on_each_frame(self):
        for headers, expected in ((['dim', 'dim'], True), (['dim', 'board'], False), ([None], False)):
            with self.subTest(headers=headers):
                task = Mock()
                with patch('tasks.WantedQuests.script_task.BaseTask.ui_reward_appear_click', return_value=False), \
                        patch('tasks.WantedQuests.script_task.board_guard.board_header', side_effect=headers), \
                        patch.object(board_state, 'current_reward_banner_visible', return_value=True), \
                        patch.object(board_state, 'wanted_reward_visible', return_value=False):
                    self.assertEqual(ScriptTask.ui_reward_appear_click(task), expected)
                self.assertEqual(task.device.click.call_count, int(expected))


if __name__ == '__main__':
    unittest.main()
