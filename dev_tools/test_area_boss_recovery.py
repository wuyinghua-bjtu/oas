import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.AreaBoss.script_task import ScriptTask


class AreaBossRecoveryTests(unittest.TestCase):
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
        ScriptTask.open_maximum_bounty(task)
        task._read_detail_challenge_count.assert_called_once()


if __name__ == '__main__':
    unittest.main()
