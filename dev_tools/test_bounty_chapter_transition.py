import unittest
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.Exploration.base import Scene
from tasks.WantedQuests.explore import WQExplore


class BountyNavigationTests(unittest.TestCase):
    def setUp(self):
        self.task = WQExplore.__new__(WQExplore)
        self.task.device = Mock()
        self.task.config = Mock()
        self.task.__dict__['TEMPLATE_GIF'] = Mock()
        self.task.screenshot = Mock()
        self.task._chapter_entrance_visible = Mock(return_value=False)
        self.task.appear = Mock(return_value=False)
        self.task.appear_then_click = Mock(return_value=True)
        self.task.ui_page_appear = Mock(return_value=False)
        self.task.fire = Mock()
        self.clock = 0
        clock = patch('tasks.WantedQuests.explore.time')
        fake = clock.start()
        self.addCleanup(clock.stop)
        fake.monotonic.side_effect = lambda: self.clock
        fake.sleep.side_effect = self.advance

    def advance(self, seconds):
        self.clock += seconds

    def test_one_click_through_old_detail_and_loading(self):
        self.task._chapter_entrance_visible.side_effect = lambda: self.clock > 6
        self.assertTrue(self.task._open_bounty_chapter(Mock()))
        self.task.appear_then_click.assert_called_once()

    def test_unknown_page_has_bounded_clicks_and_time(self):
        with self.assertRaises(GameStuckError):
            self.task._open_bounty_chapter(Mock())
        self.assertEqual(self.task.appear_then_click.call_count, 3)
        self.assertLess(self.clock, 31)
        self.task.fire.assert_not_called()

    def test_three_fresh_map_frames_hand_back_for_reconciliation(self):
        self.task.ui_page_appear.return_value = True
        self.task.explore(Mock(), 1)
        self.assertEqual(self.task.ui_page_appear.call_count, 3)
        self.task.appear_then_click.assert_called_once()
        self.task.fire.assert_not_called()

    def test_world_after_chapter_returns_without_credit(self):
        self.task._chapter_entrance_visible.return_value = True
        self.task.get_current_scene = Mock(side_effect=[Scene.WORLD, Scene.WORLD])
        self.task.wait_until_stable = Mock()
        self.task.explore(Mock(), 1)
        self.task.fire.assert_not_called()
        self.task.appear_then_click.assert_not_called()
