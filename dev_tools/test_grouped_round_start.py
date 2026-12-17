"""Offline tests around the non-repeatable challenge and accounting boundary."""
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from adbutils.errors import AdbTimeout
from module.exception import GameStuckError
from tasks.GroupedAwakening.errors import BattleRecoveryUnsafe
from tasks.GroupedAwakening.ledger import finalize_settled_round
from tasks.GroupedAwakening.round_start import start_round


class GroupedRoundStartTests(unittest.TestCase):
    def setUp(self):
        self.leader = Mock()
        self.leader.device.active_app_display_id.return_value = 21
        self.leader.device.adb_shell.return_value = ''
        self.leader.I_FIRE.coord.return_value = (1220, 641)
        self.leader.appear.side_effect = lambda asset, **_: asset is self.leader.I_FIRE
        self.leader.is_in_room.return_value = True
        self.leader.is_in_real_battle.return_value = False
        self.leader.battle_result_visible.return_value = False
        self.players = [self.leader, Mock(), Mock()]
        self.entry = {'completed': 4, 'target': 15, 'rounds': []}
        self.saved = []
        self.save = Mock(side_effect=lambda: self.saved.append(deepcopy(self.entry)))
        sleep = patch('tasks.GroupedAwakening.round_start.time.sleep')
        sleep.start()
        self.addCleanup(sleep.stop)

    def start_round(self, timeout=35):
        start_round(self.players, self.entry, self.save, 'now', timeout)

    def test_delayed_transition_checks_positive_marker_after_single_tap(self):
        self.leader.is_in_room.side_effect = [True, True, False, False]
        self.leader.is_in_real_battle.side_effect = [False, True]

        def dispatch(*args, **kwargs):
            self.assertEqual(self.saved[0]['battle_phase'], 'starting')
            self.assertEqual(self.saved[0]['active_round'], 5)
            return ''

        self.leader.device.adb_shell.side_effect = dispatch
        self.start_round()
        self.leader.device.adb_shell.assert_called_once_with(
            ['input', '-d', '21', 'tap', 1220, 641], timeout=5)
        self.leader.click.assert_not_called()
        self.leader.handle_soul_mismatch_dialog.assert_called_once()
        self.assertEqual([item['battle_phase'] for item in self.saved], ['starting', 'fighting'])

    def test_lost_transport_acknowledgement_can_be_confirmed_from_game(self):
        self.leader.is_in_room.side_effect = [True, False]
        self.leader.device.adb_shell.side_effect = AdbTimeout('acknowledgement lost')
        self.leader.battle_result_visible.return_value = True
        self.start_round()
        self.leader.device.adb_shell.assert_called_once()
        self.assertEqual(self.entry['battle_phase'], 'fighting')

    def test_unchanged_room_or_loading_without_evidence_stays_pending(self):
        for in_room in (True, False):
            with self.subTest(in_room=in_room):
                self.entry = {'completed': 4, 'target': 15, 'rounds': []}
                self.leader.device.adb_shell.reset_mock()
                self.leader.is_in_room.side_effect = [True, in_room, in_room]
                with patch('tasks.GroupedAwakening.round_start.time.monotonic',
                           side_effect=[0, 1, 2, 3]):
                    with self.assertRaises(BattleRecoveryUnsafe):
                        self.start_round(timeout=3)
                self.assertEqual(self.entry['completed'], 4)
                self.assertEqual(self.entry['battle_phase'], 'starting')
                with self.assertRaises(BattleRecoveryUnsafe):
                    self.start_round()
                self.leader.device.adb_shell.assert_called_once()

    def test_unavailable_button_or_member_never_creates_pending_round(self):
        self.leader.appear.side_effect = None
        self.leader.appear.return_value = False
        with self.assertRaisesRegex(GameStuckError, '挑战按钮'):
            self.start_round()
        self.leader.appear.side_effect = lambda asset, **_: asset is self.leader.I_ADD_2
        with self.assertRaisesRegex(GameStuckError, '人数'):
            self.start_round()
        self.leader.device.adb_shell.assert_not_called()
        self.save.assert_not_called()

    def test_failed_initial_save_prevents_dispatch(self):
        self.save.side_effect = OSError('disk unavailable')
        with self.assertRaises(OSError):
            self.start_round()
        self.leader.device.adb_shell.assert_not_called()

    def test_screenshot_failure_after_tap_does_not_replay(self):
        self.leader.screenshot.side_effect = [None, GameStuckError('画面不可读')]
        with self.assertRaises(BattleRecoveryUnsafe):
            self.start_round()
        self.assertEqual(self.entry['battle_phase'], 'starting')
        self.leader.device.adb_shell.assert_called_once()

    def test_accounting_requires_every_participant_and_credits_once(self):
        self.leader.is_in_room.side_effect = [True, False]
        self.leader.is_in_real_battle.return_value = True
        self.start_round()
        windows = ['one', 'two', 'three']
        self.entry['pending_round'] = dict(round=5, won=dict.fromkeys(windows, True),
                                           settled=dict(one=True, two=True, three=False))
        self.assertFalse(finalize_settled_round(self.entry, windows, 'done', recovered=False))
        self.assertEqual(self.entry['completed'], 4)
        self.entry['pending_round']['settled']['three'] = True
        self.assertTrue(finalize_settled_round(self.entry, windows, 'done', recovered=False))
        self.assertFalse(finalize_settled_round(self.entry, windows, 'done', recovered=False))
        self.assertEqual(self.entry['completed'], 5)
        self.assertFalse(self.entry['rounds'][0]['recovered'])
        self.assertNotIn('pending_round', self.entry)


if __name__ == '__main__':
    unittest.main()
