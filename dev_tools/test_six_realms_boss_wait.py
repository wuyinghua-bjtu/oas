import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.SixRealms.moon_sea.moon_sea import MoonSea
from tasks.SixRealms.moon_sea.map import MoonSeaMap


class BossWaitTests(unittest.TestCase):
    def test_island_battle_preserves_wait_guard_and_releases_it(self):
        from tasks.SixRealms.moon_sea.skills import MoonSeaSkills
        for failure in (False, True):
            task = Mock()
            task._boss_wait_active = False
            task.device.detect_record = {'BATTLE_STATUS_S'}
            if failure:
                task._island_battle.side_effect = RuntimeError('failure')
                with self.assertRaises(RuntimeError):
                    MoonSeaSkills.island_battle(task)
            else:
                task._island_battle.side_effect = lambda: self.assertTrue(task._boss_wait_active)
                MoonSeaSkills.island_battle(task)
            self.assertFalse(task._boss_wait_active)
            self.assertNotIn('BATTLE_STATUS_S', task.device.detect_record)

    def test_abandoned_round_restarts_without_returning_success(self):
        from tasks.SixRealms.moon_sea import moon_sea
        task = Mock()
        task._one.side_effect = [moon_sea.MoonSeaRoundAbandoned(), None]
        MoonSea.one(task)
        self.assertEqual(task._one.call_count, 2)
        task.return_after_abandon.assert_called_once_with()

    def test_failure_chooses_abandon_instead_of_retry(self):
        from tasks.SixRealms.moon_sea import moon_sea
        task = MoonSea.__new__(MoonSea)
        task.device = SimpleNamespace(image=Mock(), click=Mock())
        reader = Mock()
        reader.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='战斗失败，是否退出当前战斗？'),
            SimpleNamespace(ocr_text='重新挑战', box=[(177, 208)] * 4),
            SimpleNamespace(ocr_text='放弃前行', box=[(400, 208)] * 4)]
        with patch.object(moon_sea, 'RuleOcr', return_value=reader):
            with self.assertRaises(moon_sea.MoonSeaRoundAbandoned):
                task.retry_defeated_battle()
        task.device.click.assert_called_once_with(750, 438, control_name='six_realms_defeat_abandon')

    def test_abandon_return_wait_is_bounded(self):
        from module.exception import GameStuckError
        task = Mock()
        task.appear.return_value = False
        task.ui_reward_appear_click.return_value = False
        task.appear_then_click.return_value = False
        with patch('tasks.SixRealms.moon_sea.moon_sea.time.monotonic', side_effect=[0, 1, 31]):
            with self.assertRaises(GameStuckError):
                MoonSea.return_after_abandon(task)
        self.assertFalse(task._abandoning_round)

    def test_boss_challenge_resume_finishes_existing_round(self):
        task = Mock()
        task.boss_challenge_visible.return_value = True
        task.settlement_visible.return_value = False
        task.in_active_battle.return_value = False
        task.boss_battle.return_value = True
        self.assertTrue(MoonSea._start(task))
        task.boss_team_lock.assert_called_once_with()
        task.boss_battle.assert_called_once_with()
        task.resume_island_encounter.assert_not_called()

    def test_settlement_resume_returns_before_starting_another_round(self):
        task = Mock()
        task.appear.return_value = True
        self.assertTrue(MoonSea._start(task))
        task.return_from_settlement.assert_called_once_with()
        task.boss_battle.assert_not_called()

    def test_defeated_boss_challenge_is_reentered_before_counting(self):
        task = Mock()
        task._retry_needs_encounter = True
        task.settlement_visible.side_effect = [False, True]
        task.boss_challenge_visible.return_value = True
        with patch('tasks.SixRealms.moon_sea.moon_sea.time.monotonic', side_effect=[0, 1, 2, 3]):
            self.assertTrue(MoonSea._boss_battle(task))
        task.boss_team_lock.assert_called_once_with()
        self.assertEqual(task.ui_click_until_disappear.call_count, 2)
        self.assertFalse(task._retry_needs_encounter)
        self.assertEqual(task.device.stuck_record_add.call_count, 2)
        task.return_from_settlement.assert_called_once_with()

    def test_screenshot_restores_only_battle_marker_without_resetting_timer(self):
        task = MoonSea.__new__(MoonSea)
        task.device = SimpleNamespace(detect_record=set(), stuck_record_clear=Mock())
        task._boss_wait_active = True
        with patch.object(MoonSeaMap, 'screenshot', return_value='frame'):
            self.assertEqual(task.screenshot(), 'frame')
        self.assertEqual(task.device.detect_record, {'BATTLE_STATUS_S'})
        task.device.stuck_record_clear.assert_not_called()

    def test_non_boss_screenshot_does_not_extend_wait(self):
        task = MoonSea.__new__(MoonSea)
        task.device = SimpleNamespace(detect_record=set())
        with patch.object(MoonSeaMap, 'screenshot'):
            task.screenshot()
        self.assertEqual(task.device.detect_record, set())

    def test_success_and_failure_release_battle_guard(self):
        for failure in (False, True):
            task = Mock()
            task.device.detect_record = {'BATTLE_STATUS_S', 'LOGIN_CHECK'}
            if failure:
                task._boss_battle.side_effect = RuntimeError('unknown')
                with self.assertRaises(RuntimeError):
                    MoonSea.boss_battle(task)
            else:
                task._boss_battle.return_value = True
                self.assertTrue(MoonSea.boss_battle(task))
            self.assertFalse(task._boss_wait_active)
            self.assertEqual(task.device.detect_record, {'LOGIN_CHECK'})


if __name__ == '__main__':
    unittest.main()
