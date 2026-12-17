"""Atomic ledger writes and exact, already-settled round recovery."""
import json
import os
import tempfile
import time
from pathlib import Path

from tasks.GroupedAwakening.errors import BattleRecoveryUnsafe


def check_cooperation_recovery(entry, cooperation):
    if not entry.get('battle_in_progress'):
        return
    started = cooperation.get('started_at', '')
    checkpoint = entry.get('battle_started_at', '')
    if started and (not checkpoint or started > checkpoint):
        raise BattleRecoveryUnsafe('寻找协作可能已切换战斗账号，首场结算证据待核对，禁止按旧窗口恢复')


def atomic_json_write(path, record, attempts=20):
    path = Path(path)
    payload = json.dumps(record, ensure_ascii=False, indent=2)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                     dir=path.parent, prefix=path.stem + '_',
                                     suffix='.tmp', delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        for attempt in range(attempts):
            try:
                temporary.replace(path)
                return
            except PermissionError as error:
                if getattr(error, 'winerror', None) not in (None, 5, 32, 33) or attempt + 1 == attempts:
                    raise
                time.sleep(0.1)
    finally:
        # Only our unique temporary file; never delete the ledger on failure.
        try:
            temporary.unlink(missing_ok=True)
        except PermissionError:
            pass


def finalize_settled_round(entry, windows, finished_at, *, recovered=True):
    """Credit once only when durable evidence confirms every win and settlement."""
    pending = entry.get('pending_round', {})
    if (not windows or len(set(windows)) != len(windows)
            or not isinstance(pending, dict)
            or type(entry.get('completed')) is not int or entry['completed'] < 0
            or type(entry.get('target')) is not int
            or type(entry.get('active_round')) is not int
            or type(pending.get('round')) is not int
            or not isinstance(entry.get('rounds'), list)):
        return False
    expected_round = entry['completed'] + 1
    if (entry.get('recovery_identity_required') or entry.get('battle_in_progress') is not True
            or entry.get('battle_phase') != 'fighting'
            or entry.get('active_round') != expected_round
            or pending.get('round') != expected_round
            or expected_round > entry['target']):
        return False
    for field in ('won', 'settled'):
        evidence = pending.get(field, {})
        if (not isinstance(evidence, dict) or set(evidence) != set(windows)
                or not all(evidence[w] is True for w in windows)):
            return False
    if any(isinstance(row, dict) and row.get('round') == expected_round for row in entry['rounds']):
        return False
    entry['completed'] = expected_round
    entry['rounds'].append({'round': expected_round, 'all_won': True,
                            'recovered': recovered, 'finished_at': finished_at,
                            'evidence': 'durable_all_won_and_settled'})
    clear_active_round(entry)
    return True


def clear_active_round(entry):
    for field in ('pending_round', 'battle_in_progress', 'active_round', 'battle_phase',
                  'recovery_identity_required', 'login_reward_evidence'):
        entry.pop(field, None)
