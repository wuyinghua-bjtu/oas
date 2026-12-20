import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from tasks.KekkaiUtilize import foster_entry
from tasks.KekkaiUtilize.script_task import ScriptTask


class FosterEntryTests(unittest.TestCase):
    def setUp(self):
        self.task = Mock()
        self.task.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.task.I_U_ENTER_REALM.front_center.return_value = (878, 564)
        self.task.appear.side_effect = lambda a: a is self.task.I_U_ENTER_REALM
        pause = patch.object(foster_entry.time, 'sleep')
        pause.start()
        self.addCleanup(pause.stop)

    def test_stuck_panel_never_allows_selection(self):
        self.assertFalse(foster_entry.enter(self.task))
        self.assertEqual(self.task.device.tap_active_app_display.call_count, 2)

    def test_changed_selection_not_reentered(self):
        self.task.screenshot.side_effect = lambda: self.task.device.image.fill(128)
        self.assertFalse(foster_entry.enter(self.task))
        self.task.device.tap_active_app_display.assert_called_once()

    def test_one_missing_frame_is_not_entry(self):
        with patch.object(foster_entry, 'panel_visible', side_effect=[False, True, False, False]):
            self.assertTrue(foster_entry.enter(self.task))
        self.assertEqual(self.task.screenshot.call_count, 4)
        self.task.device.tap_active_app_display.assert_called_once_with(878, 564)

    def test_navigation_can_retry_after_unchanged_panel(self):
        with patch.object(foster_entry, 'panel_visible', side_effect=[True]*4 + [False, False]):
            self.assertTrue(foster_entry.enter(self.task))
        self.assertEqual(self.task.device.tap_active_app_display.call_count, 2)

    def test_missing_control_has_no_coordinate_fallback(self):
        self.task.appear.side_effect = None
        self.task.appear.return_value = False
        self.assertFalse(foster_entry.enter(self.task))
        self.task.device.tap_active_app_display.assert_not_called()

    def submit_search(self, feedback):
        task = self.task
        task._friend_search_text.return_value = 'target'
        button = SimpleNamespace(ocr_text='搜索', box=[(30, 12), (65, 12), (65, 34), (30, 34)])
        buttons, results = Mock(), Mock()
        buttons.detect_and_ocr.return_value = [button]
        results.detect_and_ocr.side_effect = [
            [SimpleNamespace(ocr_text=text) for text in frame] for frame in feedback]
        with patch('tasks.KekkaiUtilize.script_task.RuleOcr', side_effect=[buttons, results]):
            return ScriptTask._submit_friend_search(task, 'target')

    def test_recent_row_can_remain_after_two_real_search_taps(self):
        recent = ('最近奇养', 'target', '极乐砂城', '立剑')
        filtered = ('最近奇乔', 'target', '极乐砂城', 'target007', 'target', '网易-风雨同行')
        self.assertTrue(self.submit_search([recent] * 4 + [filtered] * 2))
        self.assertEqual(self.task.device.tap_active_app_display.call_count, 2)

    def test_recent_row_and_prefix_match_do_not_confirm_search(self):
        recent = ('最近奇养', 'target', '极乐砂城')
        ocr_changed = ('最近奇乔', 'target', '极乐砂城', 'target007')
        self.assertIsNone(self.submit_search([recent] + [ocr_changed] * 6))
        self.task.device.save_screenshot.assert_called_once()

    def test_single_frame_with_extra_exact_name_does_not_confirm_search(self):
        recent = ('最近寄养', 'target')
        extra = ('最近寄养', 'target', 'target')
        self.assertIsNone(self.submit_search([recent, extra, recent, extra, recent, extra, recent]))

    def test_search_can_keep_single_pinned_exact_row(self):
        recent = ('最近奇养', 'target', '极乐砂城', '立剑', '狐之宴')
        filtered = ('最近奇乔', 'target', '极乐砂城', '9999', 'target002', 'target19')
        self.assertTrue(self.submit_search([recent] * 4 + [filtered] * 2))
        self.assertEqual(self.task.device.tap_active_app_display.call_count, 2)

    def test_search_without_exact_row_rejects_even_stable_variants(self):
        recent = ('最近寄养', 'target', '立剑')
        filtered = ('target002', 'target19')
        self.assertIsNone(self.submit_search([recent] + [filtered] * 6))

    def test_preexisting_variants_do_not_verify_a_search(self):
        frame = ('最近寄养', 'target', 'target002', 'target19')
        self.assertIsNone(self.submit_search([frame] * 7))

    def test_one_unstable_variant_frame_does_not_verify_search(self):
        recent = ('最近寄养', 'target', '立剑')
        filtered = ('target', 'target002', 'target19')
        self.assertIsNone(self.submit_search([recent, filtered, recent, filtered, recent, filtered, recent]))
