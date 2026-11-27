import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from tasks.Mentorship.apprentice_souls import OrochiTask


class SoulsFloorTests(unittest.TestCase):
    def test_visible_later_floor_scrolls_inside_list_towards_first(self):
        task = SimpleNamespace(screenshot=Mock(), device=Mock(), I_OROCHI_FIRE=Mock())
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='伍层')]
        with patch('tasks.Mentorship.apprentice_souls.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.apprentice_souls.detect', side_effect=[None, True]), \
                patch('tasks.Mentorship.apprentice_souls.time.sleep'):
            self.assertTrue(OrochiTask.check_layer(task, '壹层'))
        task.device.swipe.assert_called_once_with(p1=(165, 240), p2=(165, 570),
                                                 control_name='mentorship_souls_scroll_to_first')

    def test_first_floor_click_requires_selected_confirmation(self):
        task = SimpleNamespace(screenshot=Mock(), device=Mock(), I_OROCHI_FIRE=Mock())
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='壹层',
            box=np.array([[0, 0], [40, 0], [40, 20], [0, 20]]))]
        with patch('tasks.Mentorship.apprentice_souls.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.apprentice_souls.detect', return_value=None), \
                patch('tasks.Mentorship.apprentice_souls.time.sleep'):
            self.assertFalse(OrochiTask.check_layer(task, '壹层'))
        task.device.swipe.assert_not_called()
        task.device.click.assert_called_once()

    def test_unknown_page_never_swipes(self):
        task = SimpleNamespace(screenshot=Mock(), device=Mock(), I_OROCHI_FIRE=Mock())
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='活动总览')]
        with patch('tasks.Mentorship.apprentice_souls.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.apprentice_souls.detect', return_value=None):
            self.assertFalse(OrochiTask.check_layer(task, '壹层'))
        task.device.swipe.assert_not_called()


if __name__ == '__main__':
    unittest.main()
