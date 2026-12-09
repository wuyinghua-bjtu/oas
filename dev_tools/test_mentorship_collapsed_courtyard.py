import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.Mentorship.script_task import mentorship_courtyard_visible


def row(text, left, top):
    return SimpleNamespace(ocr_text=text, box=((left, top), (left + 30, top),
                                              (left + 30, top + 20), (left, top + 20)))


class CollapsedCourtyardTests(unittest.TestCase):
    def check(self, profile, lanterns):
        image = SimpleNamespace(shape=(720, 1280, 3))
        navigation = Mock()
        navigation._main_menu_visible.return_value = False
        with patch('tasks.Mentorship.script_task.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.side_effect = [profile, lanterns]
            return mentorship_courtyard_visible(image, navigation)

    def test_profile_and_both_lanterns_recognize_collapsed_courtyard(self):
        self.assertTrue(self.check([row('42', 5, 22), row('测试徒弟', 130, 31)],
                                   [row('探索', 10, 27), row('召唤', 399, 65)]))

    def test_profile_alone_is_not_a_courtyard(self):
        self.assertFalse(self.check([row('42', 5, 22), row('测试徒弟', 130, 31)],
                                    [row('探索', 10, 27)]))

    def test_wrong_profile_geometry_is_rejected(self):
        self.assertFalse(self.check([row('42', 5, 22), row('测试徒弟', 260, 31)], []))

    def test_unknown_frame_does_not_read_profile(self):
        with patch('tasks.Mentorship.script_task.RuleOcr') as reader:
            navigation = Mock()
            navigation._main_menu_visible.return_value = False
            self.assertFalse(mentorship_courtyard_visible(None, navigation))
        reader.assert_not_called()


if __name__ == '__main__':
    unittest.main()
