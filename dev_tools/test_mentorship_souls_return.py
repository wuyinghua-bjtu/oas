import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace

import cv2
import numpy as np

from tasks.Mentorship.vision import detect
from tasks.Mentorship.apprentice_souls import _return_to_souls_one


class SoulsReturnTests(unittest.TestCase):
    def setUp(self):
        fortune = patch('tasks.Mentorship.apprentice_souls.dismiss_soul_fortune', return_value=False)
        fortune.start()
        self.addCleanup(fortune.stop)
        reward = patch('tasks.Mentorship.apprentice_souls.dismiss_souls_reward', return_value=False)
        reward.start()
        self.addCleanup(reward.stop)

    def test_current_courtyard_menu_recovers_when_legacy_page_match_fails(self):
        device = SimpleNamespace(screenshot=Mock(), image=None)
        task = SimpleNamespace(config=Mock(), I_OROCHI_FIRE=Mock(), I_FORM_TEAM=Mock(),
                               ui_page_appear=Mock(return_value=False),
                               ui_goto_page=Mock(return_value=True), orochi_enter=Mock(return_value=True),
                               check_layer=Mock(return_value=True))
        navigation = Mock()
        task.I_FORM_TEAM.match.return_value = False
        navigation._main_menu_visible.return_value = True
        with patch('tasks.Mentorship.apprentice_souls.detect', return_value=None), \
                patch('tasks.Mentorship.apprentice_souls.GotoMain', return_value=navigation):
            self.assertTrue(_return_to_souls_one(task, device))
        task.check_layer.assert_called_once_with('壹层')

    def test_courtyard_return_reopens_floor_without_starting_battle(self):
        device = SimpleNamespace(screenshot=Mock(), image=None)
        task = SimpleNamespace(I_OROCHI_FIRE=Mock(), I_FORM_TEAM=Mock(), ui_page_appear=Mock(return_value=True),
                               ui_goto_page=Mock(return_value=True), orochi_enter=Mock(return_value=True),
                               check_layer=Mock(return_value=True))
        task.I_FORM_TEAM.match.return_value = False
        with patch('tasks.Mentorship.apprentice_souls.detect', return_value=None):
            self.assertTrue(_return_to_souls_one(task, device))
        task.check_layer.assert_called_once_with('壹层')

    def test_failed_navigation_keeps_result_pending(self):
        device = SimpleNamespace(screenshot=Mock(), image=None)
        task = SimpleNamespace(I_OROCHI_FIRE=Mock(), I_FORM_TEAM=Mock(), ui_page_appear=Mock(return_value=True),
                               ui_goto_page=Mock(return_value=False), orochi_enter=Mock(), check_layer=Mock())
        task.I_FORM_TEAM.match.return_value = False
        with patch('tasks.Mentorship.apprentice_souls.detect', return_value=None):
            self.assertFalse(_return_to_souls_one(task, device))
        task.orochi_enter.assert_not_called()

    def test_floor_page_reselects_one_without_starting_battle(self):
        device = SimpleNamespace(screenshot=Mock(), image=None)
        task = SimpleNamespace(I_OROCHI_FIRE=Mock(), I_FORM_TEAM=Mock(),
                               check_layer=Mock(return_value=True))
        with patch('tasks.Mentorship.apprentice_souls.detect', return_value=None):
            self.assertTrue(_return_to_souls_one(task, device))
        task.check_layer.assert_called_once_with('壹层')

    def test_selected_layer_matches_when_color_changes(self):
        generator = np.random.default_rng(42)
        gray = generator.integers(40, 180, (30, 100), dtype=np.uint8)
        template = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        tinted = template.copy()
        tinted[:, :, 2] += 60
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[105:135, 100:200] = cv2.cvtColor(tinted, cv2.COLOR_BGR2RGB)
        with patch('tasks.Mentorship.vision.np.fromfile', return_value=np.array([1])), \
             patch('tasks.Mentorship.vision.cv2.imdecode', return_value=template):
            self.assertIsNotNone(detect(image, 'orochi_selected_one'))

    def test_grayscale_match_without_red_selection_is_not_floor_one(self):
        generator = np.random.default_rng(77)
        gray = generator.integers(40, 160, (47, 143), dtype=np.uint8)
        template = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        template[:, :, 2] += 80
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[103:150, 92:235] = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
        with patch('tasks.Mentorship.vision.np.fromfile', return_value=np.array([1])), \
                patch('tasks.Mentorship.vision.cv2.imdecode', return_value=template):
            self.assertIsNone(detect(image, 'orochi_selected_one'))
            image[103:150, 92:235] = cv2.cvtColor(template, cv2.COLOR_BGR2RGB)
            self.assertIsNotNone(detect(image, 'orochi_selected_one'))
            # Same ribbon, gate and suffix, but the numeral is different.
            image[112:140, 131:157] = image[112:140, 131:157][::-1].copy()
            self.assertIsNone(detect(image, 'orochi_selected_one'))

    def test_unknown_screen_is_not_selected_layer(self):
        generator = np.random.default_rng(42)
        template = generator.integers(0, 255, (30, 100, 3), dtype=np.uint8)
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        with patch('tasks.Mentorship.vision.np.fromfile', return_value=np.array([1])), \
             patch('tasks.Mentorship.vision.cv2.imdecode', return_value=template):
            self.assertIsNone(detect(image, 'orochi_selected_one'))


if __name__ == '__main__':
    unittest.main()
