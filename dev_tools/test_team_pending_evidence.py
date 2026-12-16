import copy
import importlib
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tasks.GroupedAwakening import ledger
from tasks.TripleAwakening.script_task import ScriptTask, WINDOWS, EXPECTED_NAMES
from tasks.Mentorship.device import validate_profiles


class TeamEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.leader = Mock()
        self.leader.device.config.script.device.handle = 'leader'
        self.record = {'completed': 2, 'pending_round': {
            'round': 3, 'won': {'leader': True}, 'settled': {'leader': True}}}

    def test_conflicting_progress_stops_without_input(self):
        for change in ({'round': 2}, {'won': {'leader': 'false'}},
                       {'settled': {'other': True}}, {'won': {'leader': False}},
                       {'won': {}}, {'round': None}):
            record = copy.deepcopy(self.record)
            record['pending_round'].update(change)
            before = copy.deepcopy(record)
            save = Mock()
            with self.assertRaises(ledger.BattleRecoveryUnsafe):
                ScriptTask.battle([self.leader], False, record, save)
            self.assertEqual(record, before)
            save.assert_not_called()
        self.leader.screenshot.assert_not_called()

    def test_duplicate_handles_and_wrong_active_round_do_not_resume(self):
        with self.assertRaises(ledger.BattleRecoveryUnsafe):
            ScriptTask.battle([self.leader, self.leader], False, self.record, Mock())
        self.record['active_round'] = 4
        with self.assertRaises(ledger.BattleRecoveryUnsafe):
            ScriptTask.battle([self.leader], False, self.record, Mock())

    def test_missing_login_evidence_cannot_credit_leader_courtyard(self):
        self.record['pending_round']['settled']['leader'] = False
        self.leader.screenshot.side_effect = [None, None, TimeoutError]
        for action in ('appear', 'appear_then_click', 'failure_visible',
                       'handle_soul_mismatch_dialog', 'is_in_room'):
            getattr(self.leader, action).return_value = False
        with patch.object(ScriptTask, 'reward_receipt_visible', return_value=False), \
                patch.object(ScriptTask, 'courtyard_settlement_visible', return_value=True), \
                patch('tasks.TripleAwakening.script_task.RuleOcr') as reader, \
                patch('tasks.TripleAwakening.script_task.time.sleep'):
            reader.return_value.detect_and_ocr.return_value = []
            with self.assertRaises(TimeoutError):
                ScriptTask.battle([self.leader], False, self.record, Mock())
        self.assertFalse(self.record['pending_round']['settled']['leader'])

    def test_reloading_ledger_keeps_exception_identity(self):
        error = ledger.BattleRecoveryUnsafe
        importlib.reload(ledger)
        self.assertIs(ledger.BattleRecoveryUnsafe, error)

    def manual_record(self):
        return dict(completed=0, target=15, rounds=[], active_round=1, battle_in_progress=True,
                    battle_phase='fighting', accounts=dict(zip(WINDOWS, EXPECTED_NAMES)),
                    pending_round=dict(round=1, won=dict.fromkeys(WINDOWS, True),
                                       settled=dict.fromkeys(WINDOWS, True)))

    def test_all_three_settled_are_counted_once_before_room_creation(self):
        record = self.manual_record()
        ScriptTask._reconcile_manual_round(record)
        ScriptTask._reconcile_manual_round(record)
        self.assertEqual(record['completed'], 1)
        self.assertEqual(len(record['rounds']), 1)
        self.assertTrue(record['rounds'][0]['all_three_won'])
        self.assertNotIn('pending_round', record)

    def test_first_round_pending_or_wrong_identity_is_preserved(self):
        for change in ({'accounts': {}}, {'active_round': True}, {'battle_phase': 'starting'},
                       {'pending_round': None}, {'battle_in_progress': 'false'},
                       {'pending_round': {'round': 1, 'won': None}}):
            record = self.manual_record()
            record.update(change)
            before = copy.deepcopy(record)
            with self.assertRaises(ledger.BattleRecoveryUnsafe):
                ScriptTask._reconcile_manual_round(record)
            self.assertEqual(record, before)

    def test_wrong_team_and_empty_team_cannot_credit(self):
        for windows in ((), WINDOWS + WINDOWS[:1]):
            record = self.manual_record()
            record['pending_round']['won'] = dict.fromkeys(windows, True)
            record['pending_round']['settled'] = dict.fromkeys(windows, True)
            self.assertFalse(ledger.finalize_settled_round(record, windows, 'now'))
            self.assertEqual(record['completed'], 0)

    def test_clone_cannot_impersonate_apprentice_by_matching_title(self):
        def profile(port, title, index):
            return SimpleNamespace(script=SimpleNamespace(device=SimpleNamespace(
                serial=f'127.0.0.1:{port}', handle=title, emulatorinfo_name=f'MuMuPlayer-15.0-{index}')))
        mentor = profile(16384, 'MuMu安卓设备', 0)
        with self.assertRaises(ValueError):
            validate_profiles(mentor, profile(16416, 'MuMu安卓设备-1', 2))
        with self.assertRaises(ValueError):
            validate_profiles(mentor, profile(16448, 'MuMu安卓设备-1-1', 2))
