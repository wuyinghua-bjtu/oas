import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import TaskEnd, GamePageUnknownError
from tasks.KekkaiUtilize.script_task import ScriptTask as Foster
from tasks.RyouToppa.script_task import ScriptTask as Raid, area_map


class RealmRecoveryTests(unittest.TestCase):
    def test_raid_does_not_end_day_when_one_area_is_complete(self):
        task = Mock()
        task.appear.side_effect = lambda marker, **kw: marker is area_map[0]['finished_sign'][0]
        self.assertFalse(Raid.check_area(task, 0))
        self.assertTrue(task._last_area_completed)
        task.plan_tomorrow_ryoutoppa.assert_not_called()
        self.assertTrue(Raid.check_area(task, 1))
        self.assertFalse(task._last_area_completed)

    @patch('tasks.RyouToppa.script_task.datetime')
    def test_invalid_counter_never_authorizes_an_attack(self, clock):
        clock.now.return_value.hour = 15
        task = Mock()
        task._run_attack_limit = None
        task.appear.return_value = True
        task.O_NUMBER.ocr.side_effect = [(0, 0, 0), (9, -3, 6), (1, 5, 7)]
        self.assertFalse(Raid.has_ticket(task))
        self.assertIsNone(task._run_attack_limit)
        self.assertEqual(task.screenshot.call_count, 3)

    @patch('tasks.RyouToppa.script_task.datetime')
    def test_valid_counter_can_recover_from_read_failure(self, clock):
        clock.now.return_value.hour = 15
        task = Mock()
        task._run_attack_limit = None
        task.current_count = 0
        task.config.ryou_toppa.raid_config.limit_count = 3
        task.O_NUMBER.ocr.side_effect = [(0, 0, 0), (3, 3, 6)]
        self.assertTrue(Raid.has_ticket(task))
        self.assertEqual(task._run_attack_limit, 3)
        self.assertEqual(task.screenshot.call_count, 2)

    def test_guild_realm_miss_is_bounded(self):
        task = Mock()
        task.appear.return_value = task.appear_multi_scale.return_value = False
        with patch('tasks.KekkaiUtilize.script_task.time.monotonic', side_effect=[0, 1, 31]):
            with self.assertRaises(GamePageUnknownError):
                Foster.goto_realm(task)
        task.screenshot.assert_called_once()

    def test_configured_friend_never_falls_back_to_any_friend(self):
        task = Foster.__new__(Foster)
        task.config = Mock()
        task.config.kekkai_utilize.utilize_config = SimpleNamespace(target_friend_names='friend')
        task.screenshot = task.realm_goto_grown = Mock()
        task._verify_foster_timer = Mock(return_value=None)
        task.appear = Mock(return_value=True)
        task._open_named_foster_list = Mock(return_value=False)
        task.grown_goto_utilize = Mock()
        task.run_utilize = Mock()
        task.set_next_run = Mock()
        with self.assertRaises(TaskEnd):
            task.check_utilize_add()
        task._open_named_foster_list.assert_called_once()
        task.grown_goto_utilize.assert_not_called()
        task.run_utilize.assert_not_called()
        task.set_next_run.assert_called_once()
