"""Recognize the SDK's expired-login modal before another click is sent."""
import time

from module.atom.ocr import RuleOcr
from module.exception import GameStuckError, RequestHumanTakeover
from tasks.GameUi.login_page import current_login_page_visible


SESSION_RECOVERY_VERSION = 'group-session-recovery-v1'


def wait_after_session_loss(participant, *, timeout=25):
    """Wait for the already acknowledged disconnect to reach the login page."""
    deadline = time.monotonic() + timeout
    confirmed = 0
    while time.monotonic() < deadline:
        try:
            # Bypass the participant's dialog handler while the old frame can
            # still be visible. Reading the device cannot confirm it twice.
            image = participant.device.screenshot()
        except RequestHumanTakeover as error:
            # ADB can briefly lose the game display during the transition.
            # Keep explicit SDK/authorization messages as terminal errors.
            if str(error):
                raise
            confirmed = 0
        else:
            if image is not None and image.shape[:2] == (720, 1280) and current_login_page_visible(image):
                confirmed += 1
                if confirmed == 2:
                    participant._remote_login_ocr_at = 0
                    participant._remote_login_ocr_text = ''
                    participant.device.click_record_clear()
                    participant.device.stuck_record_clear()
                    return
            else:
                confirmed = 0
        time.sleep(.5)
    raise GameStuckError('异地登录弹窗确认后未能核实登录页，保留断点')


def install_login_expiry_guard(device, window_name):
    original = device.screenshot
    box = (388, 225, 504, 270)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='group_login_expired')
    last_check = 0.0

    def guarded_screenshot():
        nonlocal last_check
        result = original()
        image = device.image
        if time.monotonic() - last_check >= 1 and image[225:495, 388:892, :3].mean() > 210:
            last_check = time.monotonic()
            words = ''.join(row.ocr_text for row in reader.detect_and_ocr(image)).replace(' ', '')
            if '登录已失效' in words and '重新登录' in words:
                raise RequestHumanTakeover(f'{window_name} 的网易账号登录已失效，请手动重新登录')
        return result

    device.screenshot = guarded_screenshot
    return original
