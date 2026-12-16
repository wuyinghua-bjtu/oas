import time

import numpy as np

from module.atom.ocr import RuleOcr
from module.exception import GameStuckError
from module.logger import logger


class LoginOverlay:
    """Keep the visible entry behind a connection mask or exit dialog inert."""

    def __init__(self):
        self.wait_since = None
        self.cancellations = 0

    def handle(self, device):
        image = device.image
        if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
            return False
        # The mask dims both the entry lettering and the SDK sidebar to 40%.
        # Only the center spinner (or a dialog) stays bright.
        if (image[572:618, 550:730].max() > 145
                or image[120:565, 1190:1265].max() > 145
                or np.count_nonzero(image[341:379, 621:659].min(axis=2) > 190) < 100):
            self.wait_since = None
            return False
        # A broad white panel needs OCR. Other SDK dialogs, e.g. update and
        # connection errors, must still go through the existing login checks.
        if (image[260:450:5, 380:900:5].min(axis=2) > 220).mean() > .7:
            if not current_login_page_visible(image):
                return False
            box = (360, 175, 570, 380)
            reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                             keyword='', name='login_exit_dialog')
            rows = reader.detect_and_ocr(image)
            labels = [''.join(row.ocr_text.split()) for row in rows]
            if not any('退出游戏' in label for label in labels):
                return False
            if labels.count('取消') != 1 or labels.count('确认') != 1:
                raise GameStuckError('Login exit dialog has ambiguous buttons')
            points = rows[labels.index('取消')].box
            x = box[0] + int(sum(p[0] for p in points) / len(points))
            y = box[1] + int(sum(p[1] for p in points) / len(points))
            if not (755 <= x <= 850 and 410 <= y <= 465) or self.cancellations >= 3:
                raise GameStuckError('Cannot safely cancel login exit dialog')
            self.cancellations += 1
            device.click(x, y, control_name='LOGIN_CANCEL_EXIT')
            self.wait_since = None
            return True
        # The entry text may disappear during the animation. A matching
        # sidebar plus the mask is enough to wait, never to authorize a tap.
        if not _login_sidebar_visible(image):
            return False
        now = time.monotonic()
        if self.wait_since is None:
            logger.info('Login connection pending, waiting without tapping the entry')
            self.wait_since = now
        if now - self.wait_since >= 75:
            raise GameStuckError('Login connection to server failed: loading mask persisted for 75s')
        return True


def current_login_page_visible(image):
    entry = (500, 530, 280, 130)
    entry_reader = RuleOcr(roi=entry, area=entry, mode='Full', method='Default',
                           keyword='', name='current_login_entry')
    entries = [''.join(str(row.ocr_text).split())
               for row in entry_reader.detect_and_ocr(image)]
    # Dimmed entries sometimes lose one character. Still require the SDK sidebar.
    if not any(text == '入游戏' or ('进入' in text and '戏' in text) for text in entries):
        return False
    return _login_sidebar_visible(image)


def _login_sidebar_visible(image):
    sidebar = (1170, 100, 110, 380)
    sidebar_reader = RuleOcr(roi=sidebar, area=sidebar, mode='Full', method='Default',
                             keyword='', name='current_login_sidebar')
    labels = ''.join(''.join(str(row.ocr_text).split())
                     for row in sidebar_reader.detect_and_ocr(image))
    # Observed OCR variant: 用户中心 may be read as 用启中心.
    return '中心' in labels and ('账号' in labels or ('扫码' in labels and '反馈' in labels))
