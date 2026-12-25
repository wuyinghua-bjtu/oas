"""Submit one challenge and require positive evidence before settling it."""
import time

from module.exception import GameStuckError
from module.logger import logger
from tasks.GroupedAwakening.errors import BattleRecoveryUnsafe


ROUND_VERSION = 'group-round-checkpoints-v2'


def start_round(players, entry, save, started_at, timeout=35):
    if (entry.get('battle_in_progress') or any(key in entry for key in
            ('active_round', 'battle_phase', 'pending_round', 'recovery_identity_required'))):
        raise BattleRecoveryUnsafe('仍有未清理的觉醒场次记录，禁止再次挑战')

    leader = players[0]
    # Recheck each member immediately before submission. The leader's last
    # room image can still show an occupied slot after that client drops out.
    for member in players[1:]:
        member.screenshot()
        if not member.is_in_room(False):
            raise GameStuckError('开战前队员未确认在房间，未提交挑战：' + member.expected_name)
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
    waiting = list(players)
    try:
        while time.monotonic() < deadline:
            for player in waiting[:]:
                player.screenshot()
                if player.is_in_room(False):
                    if player is leader:
                        # This known prompt can overlay the room before preparation.
                        leader.handle_soul_mismatch_dialog()
                    continue
                if (player.appear(player.I_PREPARE_HIGHLIGHT) or player.appear(player.I_PREPARE_DARK)
                        or player.is_in_real_battle(False) or player.battle_result_visible()):
                    if entry['battle_phase'] != 'fighting':
                        entry['battle_phase'] = 'fighting'
                        save()
                    waiting.remove(player)
            if not waiting:
                logger.info('%s 已逐个核实 %s 个窗口进入本场', ROUND_VERSION, len(players))
                return
            time.sleep(0.25)
    except Exception as error:
        raise BattleRecoveryUnsafe('挑战已尝试提交，读取开战画面失败，保留断点并暂停') from error
    unconfirmed = '、'.join(player.expected_name for player in waiting)
    raise BattleRecoveryUnsafe('挑战已尝试提交，以下角色未确认进入本场，保留断点并暂停：' + unconfirmed)
