"""Dismiss confirmed Six Realms item or chat overlays without crediting a round."""
import re

import cv2
import numpy as np

from module.atom.ocr import RuleOcr
from module.exception import GamePageUnknownError
from module.logger import logger
from tasks.GlobalGame.assets import GlobalGameAssets


SIX_REWARD_VERSION = 'verified-summary-and-chat-v3'
SIX_OVERLAY_SAFE_X = 960


def six_chat_visible(image):
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
        return False
    button = GlobalGameAssets.I_CHAT_CLOSE_BUTTON
    # A full, undimmed collapse arrow at its registered position identifies
    # both writable and read-only channels without relying on chat text.
    region = button.corp(image)
    template = button.image
    if region.shape != template.shape:
        return False
    return float(cv2.matchTemplate(region, template, cv2.TM_SQDIFF_NORMED)[0, 0]) <= .035


def dismiss_six_chat(task):
    """Collapse a verified expanded chat panel without using Android Back."""
    attempts = task.__dict__.get('_six_chat_taps', 0)
    if not six_chat_visible(getattr(task.device, 'image', None)):
        if attempts:
            task._six_chat_taps = 0
            logger.info('Six Realms chat arrow cleared on a fresh frame')
        return False
    if attempts >= 3:
        raise GamePageUnknownError('六道聊天三次点击收起箭头后仍未关闭，保留进度')
    x, y, _, _ = GlobalGameAssets.I_CHAT_CLOSE_BUTTON.roi_back
    task.device.click(x + 25, y + 63, control_name='six_chat_verified_collapse_arrow')
    task._six_chat_taps = attempts + 1
    return True


def use_six_chat_recovery(task):
    return getattr(getattr(task, 'config', None), 'config_name', None) == 'oas1'


def _reward_layout(image, reader_type):
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
        return None
    # The newer panel's light strip lies below its title. Keep the legacy
    # strip for the older layout, which can appear over the chat overlay.
    legacy_panel = (image[190:220:3, 410:870:3].min(axis=2) > 125).mean() >= .8
    summary_panel = (image[245:275:3, 450:830:3].min(axis=2) > 125).mean() >= .8
    if not (legacy_panel or summary_panel):
        return None

    def labels(box, name):
        reader = reader_type(roi=box, area=box, mode='Full', method='Default',
                             keyword='', name=name)
        return [''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(image)]

    if '获得奖励' not in labels((350, 60, 580, 180), 'six_reward_overlay'):
        return None
    right = labels((890, 340, 365, 270), 'six_reward_summary')
    right_text = ''.join(right)
    blocked = ('购买', '放弃', '确认', '领取', '待整理', '已弃置', '固有属性')
    if any(word in right_text for word in blocked):
        return None
    if legacy_panel and '回合击败月读' in right_text and (
            '触发神秘事件' in right_text or '宁息之屿' in right_text):
        return 'legacy'
    if not summary_panel or not all(any(re.fullmatch(pattern, row) for row in right) for pattern in (
            r'触发神秘事件[0-9]+次', r'进入宁息之屿[0-9]+次')):
        return None
    left = labels((90, 285, 350, 290), 'six_reward_summary_left')
    if any(word in ''.join(left) for word in blocked):
        return None
    if all(any(re.fullmatch(pattern, row) for row in left) for pattern in (
            r'击败普通妖怪[0-9]+只', r'击败大妖[0-9]+只')):
        return 'summary_sides'
    return None


def dismiss_six_reward(task, reader_type=RuleOcr):
    """Dismiss only the displayed items. Never credit a win or claim a reward."""
    layout = _reward_layout(getattr(task.device, 'image', None), reader_type)
    if layout is None:
        task._six_reward_taps = 0
        return use_six_chat_recovery(task) and dismiss_six_chat(task)
    task.screenshot()
    if _reward_layout(task.device.image, reader_type) != layout:
        # The first observation is stale. Let navigation re-evaluate the page.
        return True
    attempts = task.__dict__.get('_six_reward_taps', 0)
    if attempts >= 3:
        raise GamePageUnknownError('Six Realms reward did not close after three verified taps')
    task._six_reward_taps = attempts + 1
    if layout == 'summary_sides':
        if use_six_chat_recovery(task):
            task.device.click(SIX_OVERLAY_SAFE_X, 650, control_name='six_reward_dismiss_summary_v3')
        else:
            task.device.click(640, 650, control_name='six_reward_dismiss_summary_v2')
    else:
        task.device.click(960, 650, control_name='six_reward_dismiss')
    return True
