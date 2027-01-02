import unittest
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from adbutils.errors import AdbError, AdbTimeout
from module.exception import RequestHumanTakeover
from tasks.GroupedAwakening.device_readiness import (
    PACKAGE, GroupDeviceNotReady, bind_game_display, ensure_group_game, group_game_display,
    verify_round_checkpoint, verify_team_devices)
from tasks.GroupedAwakening.errors import BattleRecoveryUnsafe


def window(display, app):
    return f'Display: mDisplayId={display} (organized)\n  mFocusedApp={app}\n'


LAUNCHER = window(0, 'ActivityRecord{1 u0 app.lawnchair/.LawnchairLauncher t2}')
GAME = window(21, f'ActivityRecord{{2 u0 {PACKAGE}/.Client t21}}')
COMPONENT = f'{PACKAGE}/.tag0'
STARTED = 'Starting: Intent { act=android.intent.action.MAIN }'


def device(title='member', port=12345):
    return Mock(package=PACKAGE, serial=f'127.0.0.1:{port}',
                config=NS(script=NS(device=NS(handle=title))))


class GroupDeviceReadinessTests(unittest.TestCase):
    def test_game_on_secondary_display_wins_over_default_launcher(self):
        member = device()
        member.adb_shell.return_value = LAUNCHER + GAME
        self.assertEqual(group_game_display(member, 'member'), 21)
        ensure_group_game(member, 'member')
        self.assertEqual(member.adb_shell.call_count, 2)
        self.assertTrue(all(call.args[0][:4] == ['dumpsys', '-t', '3', 'window']
                            for call in member.adb_shell.call_args_list))
        member.app_start.assert_not_called()

    def test_timeout_partial_dump_or_ambiguous_display_never_launches(self):
        for result in (AdbTimeout('read timeout'), '', window(0, 'null'),
                       LAUNCHER + "*** SERVICE 'window' DUMP TIMEOUT (3000ms) EXPIRED ***",
                       GAME + window(0, f'ActivityRecord{{3 u0 {PACKAGE}/.Client t22}}')):
            with self.subTest(result=result):
                member = device()
                member.adb_shell.side_effect = [result]
                with self.assertRaisesRegex(GroupDeviceNotReady, 'member'):
                    ensure_group_game(member, 'member')
                member.adb_shell.assert_called_once()
                member.app_start.assert_not_called()
                member.adb_reconnect.assert_not_called()

    @patch('tasks.GroupedAwakening.device_readiness.time.sleep')
    def test_verified_launcher_can_start_game_once_then_read_real_focus(self, sleep):
        member = device()
        member.adb_shell.side_effect = [LAUNCHER, COMPONENT, STARTED, LAUNCHER, LAUNCHER + GAME]
        ensure_group_game(member, 'member')
        start = member.adb_shell.call_args_list[2].args[0]
        self.assertEqual(start[:2], ['am', 'start'])
        self.assertEqual(start[-2:], ['-n', COMPONENT])
        self.assertNotIn('-W', start)
        self.assertEqual(sum(call.args[0][:2] == ['am', 'start']
                             for call in member.adb_shell.call_args_list), 1)
        sleep.assert_called_once_with(2)

    @patch('tasks.GroupedAwakening.device_readiness.time.sleep')
    def test_launch_feedback_or_readback_failure_does_not_resend(self, sleep):
        for feedback, followup, count in ((AdbTimeout('launch acknowledgement'), [], 3),
                                          ('Error type 3', [], 3),
                                          (STARTED, [AdbTimeout('focus read')], 4),
                                          (STARTED, [LAUNCHER] * 6, 9)):
            with self.subTest(feedback=feedback, count=count):
                member = device()
                member.adb_shell.side_effect = [LAUNCHER, COMPONENT, feedback, *followup]
                with self.assertRaises(GroupDeviceNotReady):
                    ensure_group_game(member, 'member')
                self.assertEqual(member.adb_shell.call_count, count)
                self.assertEqual(sum(call.args[0][:2] == ['am', 'start']
                                     for call in member.adb_shell.call_args_list), 1)
                member.app_start.assert_not_called()

    def test_unresolved_or_wrong_package_is_not_launched(self):
        for entries in ('No activity found', 'other.app/.Client', COMPONENT + f'\n{PACKAGE}/.another'):
            with self.subTest(entries=entries):
                member = device()
                member.adb_shell.side_effect = [LAUNCHER, entries]
                with self.assertRaisesRegex(GroupDeviceNotReady, '启动入口'):
                    ensure_group_game(member, 'member')
                self.assertEqual(member.adb_shell.call_count, 2)
        member = device()
        member.package = 'other.app'
        with self.assertRaisesRegex(GroupDeviceNotReady, '包名'):
            ensure_group_game(member, 'member')
        member.adb_shell.assert_not_called()

    def test_other_foreground_app_does_not_authorize_game_launch(self):
        member = device()
        browser = window(22, 'ActivityRecord{2 u0 com.android.chrome/.Main t22}')
        member.adb_shell.return_value = LAUNCHER + browser
        with self.assertRaisesRegex(GroupDeviceNotReady, '游戏显示屏'):
            ensure_group_game(member, 'member')
        member.adb_shell.assert_called_once()

    def test_team_preflight_reports_blocked_window_and_rejects_wrong_binding(self):
        lead, member = device('lead', 12001), device('member', 12002)
        lead.adb_shell.return_value = GAME
        member.adb_shell.side_effect = AdbTimeout('read timeout')
        for port, failure in ((12002, '未响应'), (12001, '不一致')):
            with self.subTest(port=port):
                inventory = [{'adb_host_ip': '127.0.0.1', 'adb_port': n} for n in (12001, port)]
                with self.assertRaisesRegex(GroupDeviceNotReady, 'member.*' + failure):
                    verify_team_devices(('lead', 'member'), (NS(device=lead), NS(device=member)), inventory)
        member.adb_shell.assert_called_once()
        lead.app_start.assert_not_called()
        member.app_start.assert_not_called()

    def test_task_display_has_no_default_fallback_and_restores_worker(self):
        member = device()
        old = member.active_app_display_id = Mock(return_value=0)
        member._screencap_display_cache = (1, ['old'])
        member.adb_shell.side_effect = [LAUNCHER + GAME, LAUNCHER, AdbTimeout('read timeout')]
        restore = bind_game_display(member, 'member')
        self.assertNotIn('_screencap_display_cache', vars(member))
        self.assertEqual(member.active_app_display_id(), 21)
        for _ in range(2):
            with self.assertRaises(RequestHumanTakeover):
                member.active_app_display_id()
        old.assert_not_called()
        member._screencap_display_cache = (2, ['new'])
        restore()
        self.assertIs(member.active_app_display_id, old)
        self.assertNotIn('_screencap_display_cache', vars(member))

    @patch('tasks.GroupedAwakening.device_readiness.time.sleep')
    def test_task_display_retries_only_the_read_after_transport_interrupt(self, sleep):
        member = device()
        member.adb_shell.side_effect = [AdbError('closed'), AdbError('device offline'), LAUNCHER + GAME]
        restore = bind_game_display(member, 'member')
        try:
            self.assertEqual(member.active_app_display_id(), 21)
            self.assertEqual([call.args[0] for call in member.adb_shell.call_args_list],
                             [['dumpsys', '-t', '3', 'window', 'displays']] * 3)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [0.5, 1.0])
            member.adb_reconnect.assert_not_called()
            member.app_start.assert_not_called()
        finally:
            restore()

    @patch('tasks.GroupedAwakening.device_readiness.time.sleep')
    def test_window_read_stops_when_offline_persists_or_serial_changes(self, sleep):
        member = device()
        member.adb_shell.side_effect = AdbError('device offline')
        with self.assertRaises(GroupDeviceNotReady):
            group_game_display(member, 'member')
        self.assertEqual(member.adb_shell.call_count, 3)
        member.adb_shell.reset_mock()
        sleep.side_effect = lambda _: setattr(member, 'serial', '127.0.0.1:12002')
        with self.assertRaisesRegex(GroupDeviceNotReady, '设备绑定'):
            group_game_display(member, 'member')
        member.adb_shell.assert_called_once()

    def test_uncertain_rounds_preserve_evidence_without_replay(self):
        pending = {'completed': 4, 'battle_in_progress': True, 'active_round': 5,
                   'pending_round': {'round': 5, 'won': {'member': True}}}
        for phase, round_number in (('starting', 5), ('fighting', True), ('fighting', 4)):
            with self.subTest(phase=phase, round_number=round_number):
                entry = dict(pending, battle_phase=phase, active_round=round_number)
                before = deepcopy(entry)
                with self.assertRaises(BattleRecoveryUnsafe):
                    verify_round_checkpoint(entry)
                self.assertEqual(entry, before)
        verify_round_checkpoint(dict(pending, battle_phase='fighting'))
        verify_round_checkpoint({'completed': 4})

    def test_conflicting_or_malformed_pending_evidence_is_rejected(self):
        valid = {'round': 5, 'won': {'member': True}, 'settled': {'member': False}}
        entry = dict(completed=4, battle_in_progress=True, active_round=5,
                     battle_phase='fighting', pending_round=valid)
        verify_round_checkpoint(entry, ['member'])
        for pending in (None, dict(valid, round=4), dict(valid, settled={'other': True}),
                        dict(valid, won={'member': False}, settled={'member': True})):
            with self.subTest(pending=pending), self.assertRaises(BattleRecoveryUnsafe):
                verify_round_checkpoint(dict(entry, pending_round=pending), ['member'])
        with self.assertRaises(BattleRecoveryUnsafe):
            verify_round_checkpoint(dict(entry, battle_in_progress=False), ['member'])


if __name__ == '__main__':
    unittest.main()
