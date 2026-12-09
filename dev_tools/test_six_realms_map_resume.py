import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.SixRealms.moon_sea.moon_sea import MoonSea
from tasks.SixRealms.moon_sea.skills import MoonSeaSkills


class MoonMapRecognitionTests(unittest.TestCase):
    def make_task(self, text='月之海'):
        task = MoonSeaSkills.__new__(MoonSeaSkills)
        task.device = SimpleNamespace(image=Mock())
        task.appear = Mock(return_value=False)
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text=text)]
        return task, reader

    def test_map_title_counts_as_main(self):
        task, reader = self.make_task()
        with patch('tasks.SixRealms.moon_sea.skills.RuleOcr', return_value=reader):
            self.assertTrue(MoonSeaSkills.in_main(task))

    def test_other_titles_do_not_count_as_main(self):
        task, reader = self.make_task('六道之门')
        with patch('tasks.SixRealms.moon_sea.skills.RuleOcr', return_value=reader):
            self.assertFalse(MoonSeaSkills.in_main(task))

    def test_same_frame_is_not_ocr_repeated(self):
        task, reader = self.make_task()
        with patch('tasks.SixRealms.moon_sea.skills.RuleOcr', return_value=reader):
            self.assertTrue(MoonSeaSkills.in_main(task))
            self.assertTrue(MoonSeaSkills.in_main(task))
        self.assertEqual(reader.detect_and_ocr.call_count, 1)

    def test_entry_buttons_do_not_count_as_map(self):
        for button_name in ('I_MSTART', 'I_MCONINUE'):
            with self.subTest(button=button_name):
                task, reader = self.make_task()
                entry_button = getattr(task, button_name)
                task.appear.side_effect = lambda button: button is entry_button
                with patch('tasks.SixRealms.moon_sea.skills.RuleOcr', return_value=reader):
                    self.assertFalse(task.in_main())
                    self.assertFalse(task._moon_map_title_visible())
                reader.detect_and_ocr.assert_not_called()

    def test_continue_entry_takes_priority_over_map_title(self):
        task = Mock()
        task.in_active_battle.return_value = False
        task.cancel_leave_prompt.return_value = False
        task.cancel_store_purchase_prompt.return_value = False
        task.on_trial_selection.return_value = False
        task.appear.side_effect = lambda button: button is task.I_MCONINUE
        task._continue.return_value = False
        self.assertFalse(MoonSea._start(task))
        task._continue.assert_called_once()
        task.on_moon_map.assert_not_called()

    def test_on_moon_map_does_not_require_in_main(self):
        task = MoonSea.__new__(MoonSea)
        task.in_main = Mock(return_value=False)
        task._moon_map_title_visible = Mock(return_value=True)
        self.assertTrue(MoonSea.on_moon_map(task))
        task.in_main.assert_not_called()

    def test_select_skill_times_out_without_progress(self):
        task = Mock()
        task.in_main.return_value = False
        task.appear.return_value = False
        task.appear_then_click.return_value = False
        clock = [0.0]

        def tick():
            clock[0] += 10
            return clock[0]

        with patch('tasks.SixRealms.moon_sea.skills.time.monotonic', side_effect=tick):
            with self.assertRaises(GameStuckError):
                MoonSeaSkills.select_skill(task)
        self.assertLess(clock[0], 200)

    def test_select_skill_returns_when_map_visible(self):
        task = Mock()
        task.in_main.side_effect = [False, True]
        task.appear.return_value = False
        task.appear_then_click.return_value = False
        MoonSeaSkills.select_skill(task)
        self.assertEqual(task.screenshot.call_count, 2)


if __name__ == '__main__':
    unittest.main()
