import unittest
import itertools
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.SixRealms.moon_sea.l102 import MoonSeaL102
from module.exception import GameStuckError


class ImitationTests(unittest.TestCase):
    def test_selected_card_does_not_starve_submit(self):
        task = Mock()
        task.cnt_skill101 = 1
        task.appear.return_value = False
        task.in_main.side_effect = [False, False, False, True]
        task.confirm_imitation_prompt.return_value = False
        task.appear_then_click.side_effect = lambda button, **kwargs: button in (task.I_IMITATE_1, task.I_IMITATE)
        with patch('tasks.SixRealms.moon_sea.l102.time.monotonic', side_effect=itertools.count()):
            MoonSeaL102.imitate(task)
        clicks = [entry.args[0] for entry in task.appear_then_click.call_args_list]
        self.assertEqual(clicks.count(task.I_IMITATE_1), 1)
        self.assertEqual(clicks.count(task.I_IMITATE), 1)
        self.assertEqual(task.cnt_skill101, 1)

    def test_unresponsive_imitation_times_out(self):
        task = Mock()
        task.cnt_skill101 = 1
        with patch('tasks.SixRealms.moon_sea.l102.time.monotonic', side_effect=[0, 61]):
            with self.assertRaises(GameStuckError):
                MoonSeaL102.imitate(task)
        task.screenshot.assert_not_called()

    def test_unrecognized_island_times_out(self):
        task = Mock()
        with patch('tasks.SixRealms.moon_sea.l102.time.monotonic', side_effect=[0, 31]):
            with self.assertRaises(GameStuckError):
                MoonSeaL102.run_l102(task)

    def test_imitation_credit_requires_success_and_is_capped(self):
        for succeeded, level, expected in ((False, 2, 2), (True, 2, 3), (True, 5, 5)):
            task = Mock()
            task.cnt_skill101 = level
            task.appear.return_value = succeeded
            task.in_main.return_value = True
            MoonSeaL102.imitate(task)
            self.assertEqual(task.cnt_skill101, expected)

    def confirm(self, labels):
        task = Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text=text, box=[(center_x - 350, center_y - 230)] * 4)
            for text, center_x, center_y in labels]
        with patch('tasks.SixRealms.moon_sea.l102.RuleOcr', return_value=reader):
            result = MoonSeaL102.confirm_imitation_prompt(task)
        return task, result

    def test_verified_prompt_clicks_only_confirm(self):
        task, result = self.confirm([('是否将技能柔风抱暖仿造？', 640, 300), ('确定', 760, 425)])
        self.assertTrue(result)
        task.device.click.assert_called_once_with(760, 425, control_name='six_realms_imitation_confirm')

    def test_unrelated_or_ambiguous_prompt_is_not_clicked(self):
        for labels in ([('是否购买', 640, 300), ('确定', 760, 425)],
                       [('是否将技能柔风仿造？', 640, 300)],
                       [('是否将技能柔风仿造？', 640, 300), ('确定', 450, 425)],
                       [('是否将技能柔风仿造？', 640, 300), ('确定', 760, 425), ('确认', 740, 425)]):
            task, result = self.confirm(labels)
            self.assertFalse(result)
            task.device.click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
