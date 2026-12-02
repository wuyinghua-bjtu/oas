"""Bounty map marker and chapter entrance detection without a live device."""
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from tasks.FindJade.WantedQuestsEx import sender_highlight_button
from tasks.FindJade.script_task import recovery_requires_rescan
from tasks.WantedQuests.explore import WQExplore


class BountyMarkerTests(unittest.TestCase):
    def test_recovered_unscanned_account_requires_retry(self):
        self.assertTrue(recovery_requires_rescan(False, False))
        self.assertTrue(recovery_requires_rescan(True, True))
        self.assertFalse(recovery_requires_rescan(True, False))

    def test_plain_sword_without_highlight_is_not_clicked(self):
        template = cv2.cvtColor(cv2.imread(WQExplore.I_WQ_EXPLORE_SWORDS.file), cv2.COLOR_BGR2RGB)
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        height, width = template.shape[:2]
        image[240:240 + height, 300:300 + width] = template
        button = sender_highlight_button(image)
        self.assertIsNone(button)

    def test_chapter_entrance_accepts_ocr_title_when_template_missing(self):
        task = WQExplore.__new__(WQExplore)
        task.device = Mock()
        task.appear = Mock(return_value=False)
        with patch('tasks.WantedQuests.explore.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = [Mock(ocr_text='第十一章')]
            self.assertTrue(task._chapter_entrance_visible())

    def test_chapter_entrance_rejects_unrelated_text(self):
        task = WQExplore.__new__(WQExplore)
        task.device = Mock()
        task.appear = Mock(return_value=False)
        with patch('tasks.WantedQuests.explore.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = [Mock(ocr_text='悬赏封印')]
            self.assertFalse(task._chapter_entrance_visible())

    def test_saved_map_uses_glow_when_no_ring_is_visible(self):
        from pathlib import Path
        from PIL import Image
        path = Path('C:/Users/wyh/Documents/ChatGPT/oas/work/guild-monitor-1119/map-live.png')
        if not path.exists():
            self.skipTest('Local runtime evidence is unavailable')
        image = np.array(Image.open(path).convert('RGB'))
        button = sender_highlight_button(image)
        self.assertIsNotNone(button)
        self.assertEqual(button.front_center(), (1184, 303))


if __name__ == '__main__':
    unittest.main()
