import unittest
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.Mentorship.daily_device import run_verified_daily
from tasks.Mentorship.guardian_device import GuardianDevices


class GuardRecoveryTests(unittest.TestCase):
    def run_daily(self, invitations):
        apprentice_config = Mock(config_name='oas_leveling')
        with patch('tasks.Mentorship.daily_device.apply_mentor_soul_preset'), \
                patch('tasks.Mentorship.daily_device.GameUi'), \
                patch('tasks.Mentorship.daily_device.GeneralRoom'), \
                patch('tasks.Mentorship.daily_device.NormalDevices'), \
                patch('tasks.Mentorship.daily_device.MasterBuffs'), \
                patch('tasks.Mentorship.daily_device.go_activity_menu', return_value=True) as menu, \
                patch('tasks.Mentorship.daily_device.read_remaining', side_effect=[5, 4]), \
                patch('tasks.Mentorship.daily_device.GuardianDevices') as guardian, \
                patch('tasks.Mentorship.daily_device.PairBattle') as battle:
            guardian.return_value.invite_and_lock.side_effect = invitations
            guardian.return_value.start.return_value = True
            battle.return_value.run.side_effect = GameStuckError('verified invitation')
            with self.assertRaises(GameStuckError) as raised:
                run_verified_daily(Mock(), Mock(), Mock(), 'apprentice',
                                   apprentice_config=apprentice_config, activities=('guardian',))
            return str(raised.exception), guardian.return_value, battle.return_value, menu

    def test_failed_invitation_retries_only_after_verified_cleanup(self):
        error, guardian, battle, menu = self.run_daily([False, True])
        self.assertEqual(error, 'verified invitation')
        self.assertEqual(guardian.invite_and_lock.call_count, 2)
        self.assertEqual(menu.call_count, 2)
        guardian.start.assert_called_once()
        battle.run.assert_called_once()

    def test_exhausted_invitation_defers_without_starting_battle(self):
        error, guardian, battle, _ = self.run_daily([False, False])
        self.assertIn('已安全退房', error)
        self.assertEqual(guardian.invite_and_lock.call_count, 2)
        guardian.start.assert_not_called()
        battle.run.assert_not_called()

    def test_unsafe_cleanup_is_not_retried(self):
        with self.assertRaisesRegex(RuntimeError, 'unsafe room'):
            self.run_daily([RuntimeError('unsafe room')])

    def test_slow_capture_budget_preserves_identity_and_lock_verification(self):
        pair = GuardianDevices(Mock(), Mock(), 'apprentice')
        pair._capture = Mock()
        pair._wait = Mock(return_value=True)
        with patch('tasks.Mentorship.guardian_device.detect', return_value=True), \
                patch('tasks.Mentorship.guardian_device.find_guard_candidate', return_value=(500, 220)), \
                patch('tasks.Mentorship.guardian_device.invite_guard_with_listener', return_value=True) as invite, \
                patch('tasks.Mentorship.guardian_device.lock_guard_lineups', return_value=True) as locks:
            self.assertTrue(pair.invite_and_lock())
        self.assertEqual(invite.call_args.kwargs['timeout'], 45)
        self.assertEqual(locks.call_args.kwargs['timeout'], 60)
        self.assertEqual(locks.call_args.args[2], pair._both_confirmed)


if __name__ == '__main__':
    unittest.main()
