"""Dismiss confirmed Six Realms item overlays without crediting a round."""
import re

import numpy as np

from module.atom.ocr import RuleOcr
from module.exception import GamePageUnknownError


SIX_REWARD_VERSION = 'verified-summary-sides-v2'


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
        return False
    task.screenshot()
    if _reward_layout(task.device.image, reader_type) != layout:
        # The first observation is stale. Let navigation re-evaluate the page.
        return True
    attempts = task.__dict__.get('_six_reward_taps', 0)
    if attempts >= 3:
        raise GamePageUnknownError('Six Realms reward did not close after three verified taps')
    task._six_reward_taps = attempts + 1
    if layout == 'summary_sides':
        task.device.click(640, 650, control_name='six_reward_dismiss_summary_v2')
    else:
        task.device.click(960, 650, control_name='six_reward_dismiss')
    return True
