import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from tasks.Mentorship.apprentice_souls import (
    AssistQuotaExhausted, _ASSIST_DETAIL_CLOSE, _assist_detail_close_point,
    _assist_roster, _first_assist_state, _open_assist_cards, _skip_souls_for_assist_quota,
)
from module.exception import GameStuckError

MODULE = 'tasks.Mentorship.apprentice_souls.'


class AssistDetailTests(unittest.TestCase):
    def setUp(self):
        self.task = Mock()
        self.normal = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.detail = self.normal.copy()
        button = _ASSIST_DETAIL_CLOSE.image
        height, width = button.shape[:2]
        self.detail[65:65 + height, 1150:1150 + width] = button

    def test_locates_button_center_on_supported_frame(self):
        self.assertEqual(_assist_detail_close_point(self.detail), (1175, 84))
        self.assertIsNone(_assist_detail_close_point(self.normal))
        self.assertIsNone(_assist_detail_close_point(self.detail[:600]))

    def test_rechecks_cards_after_closing(self):
        device = Mock(image=self.detail)
        device.screenshot.side_effect = lambda: setattr(device, 'image', self.normal)
        with patch(MODULE + 'time.sleep'), patch(MODULE + '_assist_card',
                                                   return_value=('deployed', (343, 644))) as card:
            self.assertTrue(_open_assist_cards(self.task, device))
        device.click.assert_called_once_with(1175, 84, control_name='mentorship_close_assist_detail')
        self.assertIs(card.call_args.args[0], self.normal)

    def test_unclosed_detail_prevents_next_lineup_click(self):
        device = Mock(image=self.normal)
        device.screenshot.side_effect = lambda: setattr(device, 'image', self.detail)
        reader = Mock()
        reader.detect_and_ocr.return_value = [self._row('出战式神配置', 620, 420)]
        with patch(MODULE + 'time.sleep'), patch(MODULE + 'RuleOcr', return_value=reader), \
                patch(MODULE + '_assist_card') as card:
            self.assertFalse(_open_assist_cards(self.task, device))
        self.assertEqual([c.kwargs['control_name'] for c in device.click.call_args_list],
                         ['mentorship_open_lineup_center', 'mentorship_close_assist_detail'])
        card.assert_not_called()

    def test_no_detail_click_outside_preparation(self):
        self.task.I_PREPARE_HIGHLIGHT.match.return_value = False
        device = Mock(image=self.detail)
        self.assertFalse(_open_assist_cards(self.task, device))
        device.click.assert_not_called()

    @staticmethod
    def _row(text, x, y):
        return SimpleNamespace(ocr_text=text, box=np.array([[x, y - 445]]))

    def test_roster_recognition_requires_search_filter_and_footer_in_place(self):
        search = self._row('Q搜索', 310, 481)
        filter_button = self._row('全部', 68, 663)
        footer = self._row('0／85', 1050, 698)
        with patch(MODULE + 'RuleOcr') as reader:
            detect = reader.return_value.detect_and_ocr
            detect.return_value = [search, filter_button, footer]
            self.assertEqual(_assist_roster(self.normal), ((0, 85), False))
            detect.return_value = [search, filter_button, self._row('0/15', 370, 644)]
            self.assertEqual(_assist_roster(self.normal), (None, False))
            detect.return_value = [filter_button, footer]
            self.assertEqual(_assist_roster(self.normal), (None, False))

    def test_open_roster_does_not_click_on_character_again(self):
        device = Mock(image=self.normal)
        with patch(MODULE + '_assist_roster', return_value=((0, 85), False)):
            self.assertTrue(_open_assist_cards(self.task, device))
        device.click.assert_not_called()

    def test_roster_stays_recognizable_when_character_art_overlaps_search(self):
        with patch(MODULE + 'RuleOcr') as reader:
            detect = reader.return_value.detect_and_ocr
            controls = [self._row('全部', 68, 663), self._row('0/85', 1050, 698)]
            detect.return_value = controls + [self._row('999999', 319, 663),
                                               self._row('999999', 440, 663)]
            self.assertEqual(_assist_roster(self.normal), ((0, 85), True))
            detect.return_value = controls + [self._row('999999', 319, 663),
                                               self._row('999999', 332, 663)]
            self.assertEqual(_assist_roster(self.normal), (None, False))

    def test_ordinary_first_is_absent_only_on_verified_first_page(self):
        with patch(MODULE + '_assist_card', return_value=(None, None)), \
                patch(MODULE + '_assist_roster') as roster:
            roster.return_value = (None, False)
            self.assertEqual(_first_assist_state(self.normal), (None, None))
            roster.return_value = ((50, 85), False)
            self.assertEqual(_first_assist_state(self.normal), (None, None))
            roster.return_value = ((0, 85), True)
            self.assertEqual(_first_assist_state(self.normal), ('absent', (0, 85)))
            self.assertEqual(_first_assist_state(self.detail), (None, None))

    def test_counter_beside_first_card_prevents_absence_when_matching_fails(self):
        with patch(MODULE + 'RuleOcr') as reader, \
                patch(MODULE + '_assist_card', return_value=(None, None)):
            rows = [self._row('全部', 68, 663), self._row('0/85', 1050, 698),
                    self._row('999999', 320, 663), self._row('999999', 435, 663),
                    self._row('0/15', 371, 644)]
            reader.return_value.detect_and_ocr.return_value = rows
            self.assertEqual(_first_assist_state(self.normal), (None, None))

    def test_first_assist_still_requires_positive_deployment_recognition(self):
        with patch(MODULE + '_assist_roster', return_value=((0, 18), False)), \
                patch(MODULE + '_assist_card', return_value=('deployed', (371, 644))) as card:
            self.assertEqual(_first_assist_state(self.normal), ('deployed', (371, 644)))
        self.assertTrue(card.call_args.kwargs['first_slot'])

    def test_quota_skip_preserves_wins_and_requires_safe_exit(self):
        device = Mock()
        record = dict(confirmed_wins=4, preparing=True, pending=False, battle_assist_verified=True)
        with patch(MODULE + '_leave_preparation', side_effect=[False, True]), \
                patch(MODULE + '_save') as save:
            with self.assertRaises(GameStuckError):
                _skip_souls_for_assist_quota(self.task, device, record, 'progress')
            self.assertTrue(record['preparing'])
            save.assert_not_called()
            with self.assertRaises(AssistQuotaExhausted):
                _skip_souls_for_assist_quota(self.task, device, record, 'progress')
        self.assertEqual(record['confirmed_wins'], 4)
        self.assertTrue(record['assist_quota_exhausted'])
        self.assertFalse(record['pending'])
        self.assertFalse(record['preparing'])
        self.assertFalse(record['battle_assist_verified'])
        save.assert_called_once_with('progress', record)
        device.swipe.assert_not_called()
