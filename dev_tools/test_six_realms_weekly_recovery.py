import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from module.exception import GameStuckError
from tasks.SixRealms.moon_sea.map import MoonSeaMap
from tasks.SixRealms.moon_sea.moon_sea import MoonSea


class SixRealmsWeeklyRecoveryTests(unittest.TestCase):
    def test_center_label_uses_crop_coordinates_and_vertical_fallback(self):
        task = MoonSeaMap.__new__(MoonSeaMap)
        task.device = Mock()
        task._moon_map_title_visible = Mock(return_value=True)
        row = SimpleNamespace(ocr_text='神秘', score=0.75, box=np.array([
            [49, 38], [102, 39], [100, 115], [48, 115],
        ]))
        with patch('tasks.SixRealms.moon_sea.map.StoneOcr') as stone, \
                patch('tasks.SixRealms.moon_sea.map.VerticalText') as vertical:
            stone.return_value.detect_and_ocr.return_value = []
            vertical.return_value.detect_and_ocr.return_value = [row]
            self.assertTrue(task.click_center_island_label())
        self.assertEqual(vertical.call_args.kwargs['roi'], (580, 350, 145, 155))
        task.device.click.assert_called_once_with(
            654, 426, control_name='six_realms_verified_center_island')

    def test_center_label_does_not_act_outside_verified_map(self):
        task = MoonSeaMap.__new__(MoonSeaMap)
        task.device = Mock()
        task._moon_map_title_visible = Mock(return_value=False)
        with patch('tasks.SixRealms.moon_sea.map.StoneOcr') as stone:
            self.assertFalse(task.click_center_island_label())
        stone.assert_not_called()
        task.device.click.assert_not_called()

    def test_center_label_rejects_partial_and_ambiguous_reads(self):
        task = MoonSeaMap.__new__(MoonSeaMap)
        task.device = Mock()
        task._moon_map_title_visible = Mock(return_value=True)
        points = np.array([[59, 63], [99, 63], [99, 133], [59, 133]])
        with patch('tasks.SixRealms.moon_sea.map.StoneOcr') as stone, \
                patch('tasks.SixRealms.moon_sea.map.VerticalText') as vertical:
            stone.return_value.detect_and_ocr.return_value = [
                SimpleNamespace(ocr_text=name, score=0.99, box=points)
                for name in ('混沌', '神秘')
            ]
            vertical.return_value.detect_and_ocr.return_value = [
                SimpleNamespace(ocr_text='沌', score=0.99, box=points)
            ]
            self.assertFalse(task.click_center_island_label())
        task.device.click.assert_not_called()

    def test_encounter_title_uses_full_banner_and_rejects_chat_text(self):
        task = MoonSeaMap.__new__(MoonSeaMap)
        task.device = Mock()
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr') as reader:
            ocr = reader.return_value.detect_and_ocr
            ocr.return_value = [SimpleNamespace(ocr_text='前往星之屿参加战斗')]
            self.assertFalse(task.island_encounter_visible())
            ocr.return_value = [SimpleNamespace(ocr_text='星之屿')]
            self.assertTrue(task.island_encounter_visible())
        self.assertEqual(reader.call_args.kwargs['roi'], (0, 0, 450, 125))

    def test_resume_routes_only_an_exact_encounter_title(self):
        task = Mock()
        task.appear.return_value = False
        with patch('tasks.SixRealms.moon_sea.moon_sea.RuleOcr') as reader:
            ocr = reader.return_value.detect_and_ocr
            ocr.return_value = [SimpleNamespace(ocr_text='前往星之屿参加战斗')]
            self.assertFalse(MoonSea.resume_island_encounter(task))
            ocr.return_value = [SimpleNamespace(ocr_text='星之屿')]
            self.assertTrue(MoonSea.resume_island_encounter(task))
        self.assertEqual(reader.call_args.kwargs['roi'], (0, 0, 450, 125))
        task.run_l105.assert_called_once_with()

    def test_overlapping_challenge_template_requires_boss_controls(self):
        task = MoonSea.__new__(MoonSea)
        visible = [task.I_BOSS_FIRE, task.I_NPC_FIRE, task.I_BATTLE_TEAM_LOCK]
        task.appear = Mock(side_effect=lambda button: any(button is item for item in visible))
        task._moon_map_title_visible = Mock(return_value=False)
        self.assertFalse(task.boss_challenge_visible())
        self.assertFalse(task.in_main())
        for boss_lock in (task.I_BOSS_TEAM_LOCK, task.I_BOSS_TEAM_UNLOCK):
            with self.subTest(boss_lock=boss_lock):
                visible[:] = [task.I_BOSS_FIRE, boss_lock]
                self.assertTrue(task.boss_challenge_visible())

    def test_observed_aozhan_alias_routes_as_normal_island(self):
        task = Mock()
        task.appear.return_value = False
        row = SimpleNamespace(ocr_text='塵战之屿')
        with patch('tasks.SixRealms.moon_sea.map.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = [row]
            self.assertTrue(MoonSeaMap.island_encounter_visible(task))
        with patch('tasks.SixRealms.moon_sea.moon_sea.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = [row]
            self.assertTrue(MoonSea.resume_island_encounter(task))
        task.run_l104.assert_called_once_with()
        task.boss_team_lock.assert_not_called()

    def test_lock_wait_is_bounded_when_controls_disappear(self):
        task = MoonSea.__new__(MoonSea)
        task.ui_click = Mock(return_value=False)
        with self.assertRaises(GameStuckError):
            task.boss_team_lock()
        task.ui_click.assert_called_once_with(task.I_BOSS_TEAM_UNLOCK, task.I_BOSS_TEAM_LOCK,
                                              interval=2, timeout=12)
        task.ui_click.reset_mock()
        with self.assertRaises(GameStuckError):
            task.battle_lock_team()
        task.ui_click.assert_called_once_with(task.I_BATTLE_TEAM_UNLOCK, task.I_BATTLE_TEAM_LOCK,
                                              timeout=12)
