import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tasks.BondlingFairyland.battle import BondlingBattle
from module.exception import GameStuckError


class BondlingPreparationTests(unittest.TestCase):
    def make_task(self):
        return SimpleNamespace(
            is_in_real_battle=Mock(return_value=False),
            battle_result_visible=Mock(return_value=False),
            handle_soul_mismatch_dialog=Mock(return_value=False),
            is_in_prepare=Mock(return_value=True),
            appear_then_click=Mock(return_value=True),
            I_PREPARE_HIGHLIGHT='prepare')

    def test_ready_page_clicks_prepare(self):
        task = self.make_task()
        self.assertTrue(BondlingBattle.recover_preparation(task))
        task.appear_then_click.assert_called_once_with('prepare', interval=1.5)

    def test_real_battle_does_not_click_prepare(self):
        task = self.make_task()
        task.is_in_real_battle.return_value = True
        self.assertFalse(BondlingBattle.recover_preparation(task))
        task.appear_then_click.assert_not_called()

    def test_settlement_does_not_click_prepare(self):
        task = self.make_task()
        task.battle_result_visible.return_value = True
        self.assertFalse(BondlingBattle.recover_preparation(task))
        task.appear_then_click.assert_not_called()

    def test_timeout_keeps_click_guard(self):
        task = self.make_task()
        task._bondling_prepare_timer = Mock(reached=Mock(return_value=True))
        with self.assertRaises(GameStuckError):
            BondlingBattle.recover_preparation(task)
        task.appear_then_click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
