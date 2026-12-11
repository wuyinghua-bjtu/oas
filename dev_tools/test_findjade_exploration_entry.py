import unittest
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.FindJade.WantedQuestsEx import enter_sender_exploration
from tasks.GameUi.page import page_exploration


class SenderExplorationEntryTests(unittest.TestCase):
    def task(self):
        task = Mock()
        task.clear_sender_settlement.return_value = False
        task.ui_page_appear.return_value = True
        task.appear_then_click.return_value = False
        task.ocr_appear_click.return_value = False
        task.black_gold_skin = False
        return task

    def test_verified_label_requires_two_map_frames(self):
        task = self.task()
        task.sender_exploration_visible.side_effect = [False, True, True]
        task._click_exploration_label.return_value = True
        with patch('tasks.FindJade.WantedQuestsEx.monotonic', side_effect=[0, 1, 2, 3, 4]):
            enter_sender_exploration(task)
        task._click_exploration_label.assert_called_once()
        task.run_additional.assert_called_once()
        task.ocr_appear_click.assert_not_called()
        self.assertIs(task.ui_current, page_exploration)

    def test_unknown_page_does_not_click_courtyard_label(self):
        task = self.task()
        task.sender_exploration_visible.return_value = False
        task.ui_page_appear.return_value = False
        with patch('tasks.FindJade.WantedQuestsEx.monotonic', side_effect=[0, 1, 26]):
            with self.assertRaises(GameStuckError):
                enter_sender_exploration(task)
        task._click_exploration_label.assert_not_called()
        task.run_additional.assert_not_called()

    def test_missing_label_does_not_credit_navigation(self):
        task = self.task()
        task.sender_exploration_visible.return_value = False
        task._click_exploration_label.return_value = False
        with patch('tasks.FindJade.WantedQuestsEx.monotonic', side_effect=[0, 1, 26]):
            with self.assertRaises(GameStuckError):
                enter_sender_exploration(task)
        task.ocr_appear_click.assert_called_once()

    def test_verified_board_closes_before_courtyard_click(self):
        task = self.task()
        task.black_gold_skin = True
        task.sender_exploration_visible.side_effect = [False, True, True]
        with patch('tasks.FindJade.black_gold.board_visible', return_value=True), \
                patch('tasks.FindJade.WantedQuestsEx.monotonic', side_effect=[0, 1, 2, 3]):
            enter_sender_exploration(task)
        task.click.assert_called_once_with(task.I_UI_BACK_RED, interval=2)
        task._click_exploration_label.assert_not_called()
        task.run_additional.assert_not_called()


if __name__ == '__main__':
    unittest.main()
