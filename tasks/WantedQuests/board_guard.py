"""Guard the transition from the courtyard into the bounty board."""
from time import monotonic, sleep

import cv2
import numpy as np

from module.atom.ocr import RuleOcr
from module.exception import GameStuckError
from module.logger import logger
from tasks.WantedQuests import board_state
from tasks.WantedQuests.assets import WantedQuestsAssets as Assets


def board_header(image):
    """Normalized matching also finds the title behind a dimmed detail scroll."""
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
        return None
    strip = cv2.cvtColor(image[20:90, 545:735], cv2.COLOR_RGB2BGR)
    for name in ('wq_board_header_sealed.png', 'wq_board_header_current.png'):
        template = board_state._template(name)
        scores = cv2.matchTemplate(strip, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score >= .9:
            h, w = template.shape[:2]
            return 'dim' if strip[y:y+h, x:x+w].mean() < template.mean() * .55 else 'board'
    return None


def overlay(image):
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
        return None
    if Assets.I_WQ_INVITE_CANCEL.match(image) and Assets.I_WQ_INVITE_ENSURE.match(image):
        return 'friends'
    if board_header(image) != 'dim':
        return None
    box = (617, 140, 540, 295)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='wanted_coop_detail')
    text = ''.join(''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(image))
    if '自己击败' in text and '好友击败' in text:
        return 'detail'
    return None


def sidebar_reward(task):
    """Claim once on the map. A brief reward can disappear without a tap."""
    task.screenshot()
    if not task.appear(task.I_CHECK_EXPLORATION) or not task.appear_then_click(task.I_WQ_BOX):
        return False
    return finish_sidebar_reward(task)


def current_map_reward_visible(task):
    return (task.appear(task.I_CHECK_EXPLORATION)
            and board_state.current_reward_banner_visible(task.device.image))


def finish_sidebar_reward(task, *, already_open=False):
    """Dismiss a verified reward overlay and require two clear map frames."""
    box = (450, 175, 380, 130)
    title = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                    keyword='', name='wanted_map_reward')
    clear = confirmed = 0
    dismissed = False
    seen = already_open
    deadline = monotonic() + 16
    while monotonic() < deadline:
        sleep(.35)
        task.screenshot()
        image = task.device.image
        on_map = task.appear(task.I_CHECK_EXPLORATION)
        current_banner = board_state.current_reward_banner_visible(image)
        visible = current_banner or any(''.join(row.ocr_text.split()) == '获得奖励'
                                         for row in title.detect_and_ocr(image))
        if visible:
            seen = True
            clear = 0
            if not dismissed and on_map and (current_banner or board_state.reward_quantity_visible(image)):
                confirmed += 1
                if confirmed >= 2:
                    task.device.click(950, 350, control_name='wanted_map_reward_close')
                    dismissed = True
            else:
                confirmed = 0
            continue
        confirmed = 0
        if on_map and (seen or not task.appear(task.I_WQ_BOX)):
            clear += 1
            if clear >= 2:
                logger.info('悬赏侧栏奖励画面已退出，重新读取地图进度')
                return True
        else:
            clear = 0
    task.device.save_screenshot(genre='wanted_map_reward_uncertain', interval=0)
    logger.warning('悬赏侧栏领奖后未能确认返回地图，不重复点击宝箱')
    return False


class BoardGuard:
    def __init__(self):
        self.next_entry = 0
        self.entries = 0
        self.returns = 0

    def enter(self, task):
        # Both courtyard icons open the same panel. Their positions overlap
        # the first bounty card during the opening animation.
        if board_header(task.device.image) or task.appear(task.I_UI_BACK_RED):
            return False
        if monotonic() < self.next_entry:
            return True
        if self.entries >= 3:
            raise GameStuckError('三次打开悬赏入口后仍未确认悬赏板')
        if not (task.appear_then_click(task.I_WQ_SEAL, interval=3)
                or task.appear_then_click_multi_scale(task.I_WQ_DONE, scale_range=(.8, 1.2), interval=3)):
            return False
        self.entries += 1
        self.next_entry = monotonic() + 4
        sleep(1.6)
        return True

    def recover(self, task):
        # Only used while opening the board, never during a requested invitation.
        layer = overlay(task.device.image)
        if not layer:
            return False
        if self.returns >= 4:
            raise GameStuckError('悬赏协作弹窗未退出，停止重复返回')
        sleep(.35)
        task.screenshot()
        if overlay(task.device.image) != layer:
            return True
        if layer == 'friends':
            button = Assets.I_WQ_INVITE_CANCEL
            task.device.click(*button.front_center(), control_name='wanted_cancel_unexpected_picker')
            logger.info('悬赏板误入好友列表，已点取消，重新识别')
        elif task.appear_then_click(task.I_UI_BACK_RED, interval=2):
            logger.info('悬赏板误入协作详情，已点返回，重新识别')
        else:
            raise GameStuckError('悬赏协作详情返回按钮未确认')
        self.returns += 1
        sleep(1)
        return True
