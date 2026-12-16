"""A Six Realms reward can obscure both the summary and an open chat."""
import numpy as np

from module.atom.ocr import RuleOcr
from module.exception import GamePageUnknownError


def _reward_visible(image, reader_type):
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
        return False
    # A pale central item panel, with the gold title above it. Reject most
    # unrelated frames before running two additional OCR passes.
    if (image[190:220:3, 410:870:3].min(axis=2) > 125).mean() < .8:
        return False

    def labels(box, name):
        reader = reader_type(roi=box, area=box, mode='Full', method='Default',
                             keyword='', name=name)
        return [''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(image)]

    if '获得奖励' not in labels((350, 60, 580, 180), 'six_reward_overlay'):
        return False
    text = ''.join(labels((890, 340, 365, 270), 'six_reward_summary'))
    return ('回合击败月读' in text and ('触发神秘事件' in text or '宁息之屿' in text)
            and not any(word in text for word in ('购买', '放弃', '确认', '领取')))


def dismiss_six_reward(task, reader_type=RuleOcr):
    """Dismiss only the displayed items. Never credit a win or claim a reward."""
    if not _reward_visible(getattr(task.device, 'image', None), reader_type):
        task._six_reward_taps = 0
        return False
    task.screenshot()
    if not _reward_visible(task.device.image, reader_type):
        # The first observation is stale. Let navigation re-evaluate the page.
        return True
    attempts = task.__dict__.get('_six_reward_taps', 0)
    if attempts >= 3:
        raise GamePageUnknownError('Six Realms reward did not close after three verified taps')
    task._six_reward_taps = attempts + 1
    task.device.click(960, 650, control_name='six_reward_dismiss')
    return True
