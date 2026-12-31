import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

from module.exception import TaskEnd
from tasks.Hunt.script_task import ScriptTask


class HuntDamageGateTests(unittest.TestCase):
    def test_hud_requires_a_live_countdown_and_an_explicit_score(self):
        task = Mock()
        task.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        cases = (
            ('00:30', '当前成绩', '40000000', (30, 40_000_000)),
            ('00.09', '当 前 成 绩', '10482916', (9, 10_482_916)),
            ('00:01', '当前成绩', '0', (1, 0)),
            ('00:31', '当前成绩', '10000000', None),
            ('00:00', '当前成绩', '10000000', None),
            ('0030', '当前成绩', '10000000', None),
            ('00:30', '本次伤害', '10000000', None),
            ('00:30', '当前成绩', '', None),
            ('00:30', '当前成绩', '10000000/40000000', None),
        )
        for clock, label, score, expected in cases:
            with self.subTest(clock=clock, label=label, score=score):
                task.O_KIRIN_CLOCK.ocr_single_line.return_value = clock
                task.O_KIRIN_SCORE_LABEL.ocr_single_line.return_value = label
                task.O_KIRIN_SCORE.ocr_single_line.return_value = score
                self.assertEqual(ScriptTask.kirin_final_damage(task), expected)

    def test_two_consistent_low_readings_stop_the_game_once_and_fail(self):
        task = self.battle_task([(30, 38_000_000), (29, 40_000_000)])
        task.device.app_is_running.return_value = False
        self.assertFalse(self.wait_for_battle(task))
        task.device.app_stop.assert_called_once_with()
        task.device.app_is_running.assert_called_once_with()
        task.ui_click_until_disappear.assert_not_called()

    def test_unconfirmed_readings_keep_the_existing_settlement(self):
        cases = (
            [(30, 40_000_001), (29, 10_000_000)],
            [(30, 38_000_000), (30, 38_000_000)],
            [(30, 38_000_000), (29, 12_000_000)],
            [(30, 38_000_000), (21, 38_000_000)],
            [(30, 38_000_000), None],
        )
        for readings in cases:
            with self.subTest(readings=readings):
                task = self.battle_task(readings, win_on_frame=3)
                self.assertTrue(self.wait_for_battle(task))
                task.device.app_stop.assert_not_called()
                task.ui_click_until_disappear.assert_called_once_with(task.I_WIN)

    def test_failed_stop_is_not_repeated_or_overrides_settlement(self):
        task = self.battle_task([(30, 10_000_000), (29, 11_000_000)], win_on_frame=4)
        task.device.app_is_running.return_value = True
        self.assertTrue(self.wait_for_battle(task))
        task.device.app_stop.assert_called_once_with()

    def test_netherworld_does_not_read_the_damage_hud(self):
        task = self.battle_task([], win_on_frame=2)
        task.kirin_day = False
        self.assertTrue(self.wait_for_battle(task))
        task.kirin_final_damage.assert_not_called()
        task.device.app_stop.assert_not_called()

    def test_kirin_battle_failure_uses_failure_schedule(self):
        task = Mock()
        task.kirin_day = True
        task.kirin.return_value = False
        task.config.hunt.hunt_config = SimpleNamespace(kirin_group_team='-1,-1', netherworld_group_team='-1,-1')
        with patch('tasks.Hunt.script_task.open_guild'), patch('tasks.Hunt.script_task.wait_step'):
            with self.assertRaisesRegex(TaskEnd, 'Hunt failed'):
                ScriptTask.run(task)
        self.assertEqual(task.set_next_run.call_args_list, [call('Hunt', finish=True, success=False, server=False)])
        task.plan_tomorrow_hunt.assert_not_called()

    @staticmethod
    def battle_task(readings, win_on_frame=None):
        task = Mock()
        task.kirin_day = True
        task.kirin_final_damage.side_effect = readings
        task.appear.side_effect = lambda asset, **kwargs: (
            asset is task.I_WIN and task.screenshot.call_count == win_on_frame
        )
        task.appear_then_click.return_value = False
        return task

    @staticmethod
    def wait_for_battle(task):
        with patch('tasks.Hunt.script_task.monotonic', side_effect=range(0, 20, 2)):
            return ScriptTask.battle_wait(task, False)
