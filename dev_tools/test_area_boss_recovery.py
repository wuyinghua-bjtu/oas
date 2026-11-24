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


if __name__ == '__main__':
    unittest.main()
