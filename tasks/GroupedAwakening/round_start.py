"""Submit one challenge and require positive evidence before settling it."""
import time

from module.exception import GameStuckError
from module.logger import logger
from tasks.GroupedAwakening.errors import BattleRecoveryUnsafe


ROUND_VERSION = 'group-round-checkpoints-v1'


def start_round(players, entry, save, started_at, timeout=35):
    if (entry.get('battle_in_progress') or any(key in entry for key in
            ('active_round', 'battle_phase', 'pending_round', 'recovery_identity_required'))):
        raise BattleRecoveryUnsafe('仍有未清理的觉醒场次记录，禁止再次挑战')

    leader = players[0]
    leader.screenshot()
    if (not leader.is_in_room(False) or leader.appear(leader.I_ADD_1)
            or (len(players) == 3 and leader.appear(leader.I_ADD_2))):
        raise GameStuckError('队伍人数未确认，禁止开始')
    if not leader.appear(leader.I_FIRE, threshold=0.8):
        raise GameStuckError('觉醒挑战按钮未确认，未提交挑战')
    x, y = leader.I_FIRE.coord()
    device = leader.device
    display = device.active_app_display_id()
    device.handle_control_check('group_challenge_once')

    entry.update(battle_in_progress=True, active_round=entry['completed'] + 1,
                 battle_phase='starting', battle_started_at=started_at)
    save()
    # click_adb has its own retry loop. Dispatch this checkpointed tap directly.
    try:
        feedback = device.adb_shell(['input', '-d', str(display), 'tap', int(x), int(y)], timeout=5)
        if feedback:
            logger.warning('Group challenge input returned diagnostic output: %s', feedback)
    except Exception as error:
        # The command may have reached Android. Only game UI can acknowledge it.
        logger.warning('Group challenge input acknowledgement lost: %s', type(error).__name__)

    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            leader.screenshot()
            if leader.is_in_room(False):
                # This known prompt can overlay the room before preparation.
                leader.handle_soul_mismatch_dialog()
            elif (leader.appear(leader.I_PREPARE_HIGHLIGHT) or leader.appear(leader.I_PREPARE_DARK)
                    or leader.is_in_real_battle(False) or leader.battle_result_visible()):
                entry['battle_phase'] = 'fighting'
                save()
                return
            time.sleep(0.25)
    except Exception as error:
        raise BattleRecoveryUnsafe('挑战已尝试提交，读取开战画面失败，保留断点并暂停') from error
    raise BattleRecoveryUnsafe('挑战已尝试提交，未核实进入战斗，保留断点并暂停')
