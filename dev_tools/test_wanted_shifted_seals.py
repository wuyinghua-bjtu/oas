import unittest
from unittest.mock import patch

import numpy as np

from tasks.WantedQuests.board_state import four_sealed_cards_visible


class ShiftedSealTests(unittest.TestCase):
    def test_shifted_four_cards_are_recognized(self):
        scores = np.zeros((40, 1060), dtype=np.float32)
        for position in (175, 443, 711, 979):
            scores[20, position] = .95
        with patch('tasks.WantedQuests.board_state._score', return_value=1), \
                patch('tasks.WantedQuests.board_state._template', return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
                patch('tasks.WantedQuests.board_state.cv2.matchTemplate', return_value=scores):
            self.assertTrue(four_sealed_cards_visible(np.zeros((720, 1280, 3), dtype=np.uint8)))

    def test_three_seals_do_not_prove_page_complete(self):
        scores = np.zeros((40, 1060), dtype=np.float32)
        for position in (175, 443, 711):
            scores[20, position] = .95
        with patch('tasks.WantedQuests.board_state._score', return_value=1), \
                patch('tasks.WantedQuests.board_state._template', return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
                patch('tasks.WantedQuests.board_state.cv2.matchTemplate', return_value=scores):
            self.assertFalse(four_sealed_cards_visible(np.zeros((720, 1280, 3), dtype=np.uint8)))


if __name__ == '__main__':
    unittest.main()
