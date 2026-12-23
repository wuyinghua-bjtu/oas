import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameSessionExpiredError, GameStuckError
from tasks.AreaBoss.script_task import NoEligibleBounty, ScriptTask


class AreaBossRecoveryTests(unittest.TestCase):
    def test_missing_bounty_completes_favorite_once_and_retries_bounty(self):
        task = Mock()
        task.config.area_boss.switch_soul = SimpleNamespace(enable=False, enable_switch_by_name=False)
        task.open_maximum_bounty.side_effect = NoEligibleBounty('no eligible bounty')
        with patch('tasks.AreaBoss.script_task.Path') as path:
            marker = path.return_value.__truediv__.return_value
            marker.exists.return_value = True
            marker.read_text.side_effect = ['', f'{datetime.now().date()}:favorite_complete']
            ScriptTask.run_daily_two_bosses(task)
            ScriptTask.run_daily_two_bosses(task)
        task.open_favorite_species.assert_called_once()
        task.fight_open_detail_preserving_debuffs.assert_called_once()
        marker.write_text.assert_called_once_with(f'{datetime.now().date()}:favorite_complete', encoding='utf-8')
        self.assertEqual(task.schedule_daily_area_boss.call_count, 2)
        task.schedule_daily_area_boss.assert_called_with(False)

    def test_expired_session_reaches_scheduler_without_delay(self):
        task = Mock()
        task.ui_get_current_page.side_effect = GameSessionExpiredError('expired')
        with patch('tasks.AreaBoss.script_task.Path') as path:
            path.return_value.__truediv__.return_value.exists.return_value = False
            with self.assertRaises(GameSessionExpiredError):
                ScriptTask.run_daily_two_bosses(task)
        task.schedule_daily_area_boss.assert_not_called()
        task.notify_daily_failure.assert_not_called()

    def make_task(self):
        task = SimpleNamespace(
            screenshot=Mock(), device=SimpleNamespace(save_screenshot=Mock()),
            I_AB_DIFFICULTY_JI='ultra', I_AB_DIFFICULTY_NORMAL='normal',
            I_AB_SELECTED_TEN='ten', _debuff_mask=Mock(return_value=(False,) * 12),
            switch_difficulty=Mock(), switch_to_floor_10=Mock())
        return task

    def test_detail_transition_waits_for_difficulty(self):
        task = self.make_task()
        frames = iter([False, False, True, True, True])
        task.appear = Mock(side_effect=lambda asset: next(frames))
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            ScriptTask.ensure_ten_stars_preserving_debuffs(task)
        task.switch_difficulty.assert_not_called()
        task.switch_to_floor_10.assert_not_called()
        self.assertEqual(task.screenshot.call_count, 3)

    def test_unknown_difficulty_does_not_click(self):
        task = self.make_task()
        task.appear = Mock(return_value=False)
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            with self.assertRaises(GameStuckError):
                ScriptTask.ensure_ten_stars_preserving_debuffs(task)
        task.switch_difficulty.assert_not_called()
        task.device.save_screenshot.assert_called_once()

    def test_preflight_failure_does_not_mark_battle_started(self):
        marker = Mock()
        task = SimpleNamespace(
            ensure_ten_stars_preserving_debuffs=Mock(side_effect=GameStuckError('unknown')),
            start_fight=Mock())
        with self.assertRaises(GameStuckError):
            ScriptTask.fight_open_detail_preserving_debuffs(task, pending_marker=marker)
        marker.write_text.assert_not_called()
        task.start_fight.assert_not_called()

    def test_plain_normal_target_is_not_eligible(self):
        task = self.make_task()
        task.appear = Mock(return_value=False)
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertFalse(ScriptTask.supports_ultra_difficulty(task))
        self.assertEqual(task.screenshot.call_count, 12)
        task.switch_difficulty.assert_not_called()

    def test_ultra_entry_is_eligible_without_switching(self):
        for available in ('ultra', 'normal'):
            task = self.make_task()
            task.appear = Mock(side_effect=lambda asset: asset == available)
            self.assertTrue(ScriptTask.supports_ultra_difficulty(task))
            task.switch_difficulty.assert_not_called()

    def test_maximum_is_selected_only_among_ultra_targets(self):
        task = self.make_task()
        for name in ('C_AB_BOSS_REWARD_PHOTO_1', 'C_AB_BOSS_REWARD_PHOTO_2',
                     'C_AB_BOSS_REWARD_PHOTO_3', 'C_AB_BOSS_REWARD_PHOTO_MINUS_3',
                     'C_AB_BOSS_REWARD_PHOTO_MINUS_2', 'C_AB_BOSS_REWARD_PHOTO_MINUS_1'):
            setattr(task, name, name)
        task.I_AB_CLOSE_RED = 'close'
        task._position_reward_list = Mock()
        task.open_filter = Mock()
        task.open_boss_detail = Mock(return_value=True)
        task._read_detail_name = Mock(side_effect=[
            'plain', 'eligible', 'plain', 'plain', 'plain', 'plain', 'plain', 'eligible'])
        task.supports_ultra_difficulty = Mock(side_effect=[
            False, True, False, False, False, False, True])
        task._read_detail_challenge_count = Mock(return_value=100)
        task.ui_click_until_disappear = Mock()
        task._open_named_bounty = lambda expected, **kwargs: ScriptTask._open_named_bounty(task, expected, **kwargs)
        self.assertEqual(ScriptTask.open_maximum_bounty(task), 'eligible')
        task._read_detail_challenge_count.assert_called_once()


if __name__ == '__main__':
    unittest.main()
