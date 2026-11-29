import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from tasks.Mentorship.apprentice_souls import _open_assist_cards, _assist_win_eligible


class AssistAdjustTests(unittest.TestCase):
    def test_assist_required_win_needs_positive_confirmation(self):
        for value in (None, False, 1, 'true'):
            self.assertFalse(_assist_win_eligible({'require_assist': True,
                                                   'battle_assist_verified': value}))
        self.assertTrue(_assist_win_eligible({'require_assist': True,
                                              'battle_assist_verified': True}))

    def test_existing_optional_assist_record_keeps_its_policy(self):
        self.assertTrue(_assist_win_eligible({}))

    def test_confirmed_adjust_opens_cards_at_detected_position(self):
        task, device = Mock(), Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(
            ocr_text='调整', box=np.array([[40, 520], [80, 520], [80, 540], [40, 540]]))]
        with patch('tasks.Mentorship.apprentice_souls.RuleOcr', return_value=reader):
            self.assertTrue(_open_assist_cards(task, device))
        device.click.assert_called_once_with(60, 610, control_name='mentorship_open_assist_cards')

    def test_current_formation_configuration_prompt_is_supported(self):
        task, device, reader = Mock(), Mock(), Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(
            ocr_text='出战式神配置', box=np.array([[500, 130], [700, 130], [700, 170], [500, 170]]))]
        with patch('tasks.Mentorship.apprentice_souls.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.apprentice_souls._assist_card', return_value=(None, None)), \
                patch('tasks.Mentorship.apprentice_souls.time.sleep'):
            self.assertTrue(_open_assist_cards(task, device))
        self.assertEqual(device.click.call_count, 2)
        self.assertEqual(device.click.call_args_list[0].args, (640, 430))
        self.assertEqual(device.click.call_args_list[1].args, (590, 350))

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
