"""Bounded two-device battle handling for the mentorship task."""
from module.config.local_values import local_text
import time
from dataclasses import dataclass, field

from tasks.Component.GeneralBattle.assets import GeneralBattleAssets as Battle
from tasks.Component.GeneralInvite.assets import GeneralInviteAssets as Invite
from tasks.GameUi.assets import GameUiAssets as Game
from tasks.ExperienceYoukai.assets import ExperienceYoukaiAssets as Experience
from tasks.GoldYoukai.assets import GoldYoukaiAssets as Gold
from module.atom.ocr import RuleOcr
from module.exception import GameStuckError
from module.logger import logger
from .vision import detect
from .settlement import dismiss_phone_binding


FEATURE_RECOVERY_VERSION = 'mentorship-feature-notice-v1'


@dataclass
class FeatureNotice:
    """Bound retries per device even if an OCR frame intermittently misses the notice."""
    attempts: int = 0

    @staticmethod
    def visible(words):
        text = ''.join(words.split())
        # The feature name is often absent from an otherwise clear frame.
        return ('点击空白处关闭' in text
                and ('新功能开启' in text or ('同心队' in text and '新功能' in text))
                and not any(label in text for label in ('确认', '确定', '取消', '购买', '挑战', '领取')))

    def dismiss(self, device, reader):
        """Recheck an observed notice before tapping. Discard the caller's frame."""
        def recheck(delay):
            time.sleep(delay)
            device.screenshot()
            return self.visible(''.join(row.ocr_text for row in reader.detect_and_ocr(device.image)))

        # Require a second fresh reading before each tap, including a missed tap.
        while recheck(.4):
            if self.attempts >= 2:
                raise GameStuckError('师徒新功能开启提示两次关闭后仍在，保留当前进度')
            self.attempts += 1
            logger.info('师徒新功能开启提示已核实，关闭提示 (%s/2)', self.attempts)
            device.click(900, 600, control_name='mentorship_close_new_feature')
            if not recheck(1.2):
                break


def clear_verified_statistics(device, apprentice_name, timeout=12):
    """Dismiss a finished pair's statistics after an interrupted controller."""
    footer = RuleOcr(roi=(470, 665, 350, 50), area=(470, 665, 350, 50),
                     mode='Full', method='Default', keyword='', name='mentorship_result_continue')
    names = RuleOcr(roi=(300, 180, 215, 180), area=(300, 180, 215, 180),
                    mode='Full', method='Default', keyword='', name='mentorship_result_names')
    deadline = time.monotonic() + timeout
    handled = False
    last_click = 0
    while time.monotonic() < deadline:
        device.screenshot()
        frame = device.image
        words = ''.join(x.ocr_text for x in footer.detect_and_ocr(frame)).replace(' ', '')
        identities = ''.join(x.ocr_text for x in names.detect_and_ocr(frame)).replace(' ', '')
        if not (Experience.I_EXP_WIN.match(frame) or Gold.I_GOLD_WIN.match(frame)
                or ('点击空白区域继续' in words and local_text('LOCAL_SUPPORT_') in identities
                    and apprentice_name in identities)):
            return handled
        if '点击空白区域继续' not in words or local_text('LOCAL_SUPPORT_') not in identities or apprentice_name not in identities:
            raise RuntimeError('师徒结算页身份或继续提示未确认')
        if time.monotonic() - last_click >= 1.5:
            device.click(640, 695, control_name='mentorship_resume_statistics')
            handled = True
            last_click = time.monotonic()
        time.sleep(.3)
    raise RuntimeError('师徒结算页未关闭')


@dataclass
class _Side:
    device: object
    ready_clicked: bool = False
    exit_confirm_clicked: bool = False
    exited: bool = False
    win_seen: bool = False
    returned: bool = False
    last_action: float = 0
    feature_notice: FeatureNotice = field(default_factory=FeatureNotice)


class PairBattle:
    """Observe both devices until each has a verified terminal state."""

    def __init__(self, mentor, apprentice):
        self.mentor = _Side(mentor)
        self.apprentice = _Side(apprentice)

    @staticmethod
    def _click(side, x, y, name, interval=.8):
        now = time.monotonic()
        if now - side.last_action < interval:
            return False
        side.device.click(x, y, control_name=name)
        side.last_action = now
        return True

    def _advance(self, side, stone_leader=False, guardian=False):
        if side.returned:
            return True
        side.device.screenshot()
        frame = side.device.image
        if dismiss_phone_binding(side.device):
            return False
        if side.returned:
            return True
        if guardian and side.win_seen and detect(frame, 'guard_continue_prompt'):
            self._click(side, 525, 438, 'mentorship_guard_return')
            return False
        if guardian and side.win_seen and detect(frame, 'guard_entry'):
            side.returned = True
            return True
        if Battle.I_FALSE.match(frame):
            raise RuntimeError('师徒副本战斗失败')
        if not stone_leader:
            reader = RuleOcr(roi=(80, 120, 1120, 595), area=(80, 120, 1120, 595),
                             mode='Full', method='Default', keyword='', name='guardian_settlement')
            words = ''.join(row.ocr_text for row in reader.detect_and_ocr(frame)).replace(' ', '')
            if FeatureNotice.visible(words):
                # A template behind the overlay proves neither a win nor a return.
                if side.win_seen:
                    side.feature_notice.dismiss(side.device, reader)
                return False
            if ('点击空白区域继续' in words
                    and any(title in words for title in ('伤害排名', '防害排名'))
                    and any(reward in words for reward in ('获得经验', '得经验', '获得金币'))):
                side.win_seen = True
                self._click(side, 640, 695, 'mentorship_statistics_continue', interval=1.5)
                return False
            if '点击屏幕继续' in words and words.upper().count('EXP') >= 3:
                side.win_seen = True
                self._click(side, 640, 695, 'mentorship_result_continue', interval=1.5)
                return False
        if stone_leader and side.ready_clicked and not side.exited:
            if Battle.I_EXIT_ENSURE.match(frame):
                if self._click(side, 755, 438, 'mentor_stone_exit_confirm'):
                    side.exit_confirm_clicked = True
                return False
            if Battle.I_EXIT.match(frame) and not Battle.I_PREPARE_HIGHLIGHT.match(frame):
                self._click(side, 37, 33, 'mentor_stone_exit')
                return False
            if side.exit_confirm_clicked and (Game.I_CHECK_MAIN.match(frame) or Game.I_CHECK_TEAM.match(frame)):
                side.exited = side.returned = True
                return True
        if Battle.I_PREPARE_HIGHLIGHT.match(frame):
            if self._click(side, 1180, 590, 'mentorship_prepare'):
                side.ready_clicked = True
            return False
        gold_win = Gold.I_GOLD_WIN.match(frame)
        if (gold_win or Battle.I_WIN.match(frame) or Battle.I_DE_WIN.match(frame)
                or Experience.I_EXP_WIN.match(frame)):
            side.win_seen = True
            # The gold statistics panel covers the old (1060, 560) target.
            # Its explicit continue area is along the bottom of the screen.
            x, y = (640, 695) if gold_win else (1060, 560)
            self._click(side, x, y, 'mentorship_victory', interval=1.5)
            return False
        if (Battle.I_REWARD.match(frame) or Battle.I_REWARD_GOLD.match(frame)
                or Battle.I_REWARD_STATISTICS.match(frame)):
            side.win_seen = True
            self._click(side, 1060, 560, 'mentorship_reward')
            return False
        if side.win_seen and not (guardian and side is self.mentor) and (Game.I_CHECK_MAIN.match(frame) or Game.I_CHECK_TEAM.match(frame) or Game.I_CHECK_EXPLORATION.match(frame)
                              or (not guardian and Invite.I_GI_SURE.match(frame))):
            side.returned = True
            return True
        return False

    def run(self, stone_leader_exit=False, timeout=480, guardian=False):
        deadline = time.monotonic() + timeout
        devices = (self.mentor.device, self.apprentice.device)
        for device in devices:
            device.stuck_record_clear()
            device.click_record_clear()
            device.stuck_record_add('BATTLE_STATUS_S')
        try:
            while time.monotonic() < deadline:
                self._advance(self.mentor, stone_leader_exit, guardian)
                self._advance(self.apprentice, guardian=guardian)
                if self.mentor.returned and self.apprentice.returned:
                    return True
                time.sleep(.2)
            return False
        finally:
            for device in devices:
                device.stuck_record_clear()
