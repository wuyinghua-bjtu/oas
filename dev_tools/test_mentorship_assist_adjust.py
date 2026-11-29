import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from tasks.Mentorship.apprentice_souls import _open_assist_cards


class AssistAdjustTests(unittest.TestCase):
    def test_confirmed_adjust_opens_cards_at_detected_position(self):
        task, device = Mock(), Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(
            ocr_text='调整', box=np.array([[40, 140], [80, 140], [80, 160], [40, 160]]))]
        with patch('tasks.Mentorship.apprentice_souls.RuleOcr', return_value=reader):
            self.assertTrue(_open_assist_cards(task, device))
        device.click.assert_called_once_with(60, 610, control_name='mentorship_open_assist_cards')

    def test_unknown_or_ambiguous_control_does_not_click(self):
        for rows in ([], [SimpleNamespace(ocr_text='调整'), SimpleNamespace(ocr_text='调整')]):
            task, device, reader = Mock(), Mock(), Mock()
            reader.detect_and_ocr.return_value = rows
            with patch('tasks.Mentorship.apprentice_souls.RuleOcr', return_value=reader):
                self.assertFalse(_open_assist_cards(task, device))
            device.click.assert_not_called()

    def test_battle_never_opens_adjust(self):
        task, device = Mock(), Mock()
        task.I_PREPARE_HIGHLIGHT.match.return_value = False
        self.assertFalse(_open_assist_cards(task, device))
        device.click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
