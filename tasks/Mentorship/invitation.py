"""Fast, bounded handling of a guardian invitation on the apprentice device."""
import time
import cv2
import numpy as np
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from module.exception import GameStuckError
from module.logger import logger

from .vision import guard_accept_position, detect
from module.atom.ocr import RuleOcr
from tasks.GameUi.assets import GameUiAssets
from tasks.GlobalGame.assets import GlobalGameAssets


INVITATION_OVERLAY_VERSION = 'verified-invitation-overlays-v14'


def _overlay_labels(image, box, name):
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default', keyword='', name=name)
    return {''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(image, logDisplay=False)}


def _sdk_close_visible(patch):
    # The SDK's gray X occupies four diagonal arms on a light background.
    dark = patch.max(axis=2) < 198
    return (float((patch.min(axis=2) > 232).mean()) >= .70
            and all(dark[y:y+5, x:x+5].any()
                    for x, y in ((3, 4), (20, 4), (3, 17), (20, 17))))


def _invitation_overlay(image):
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
        return None
    # Verify the SDK title and layout before acting on its close icon. The
    # expected COPY template is absent in this variant of the user center.
    title_bar = image[99:111, 550:725]
    if (title_bar.min(axis=2) > 232).mean() >= .85:
        if '用户中心' in _overlay_labels(image, (530, 95, 215, 60), 'mentorship_sdk_title'):
            labels = _overlay_labels(image, (463, 495, 340, 62), 'mentorship_sdk_menu')
            close = {'登录管理', '隐私政策'} <= labels and _sdk_close_visible(image[112:140, 1051:1081])
            return 'sdk', (1065, 125) if close else None
    for button, point, limit in (
        (GlobalGameAssets.I_CHAT_CLOSE_BUTTON, (657, 406), .035),
        (GameUiAssets.I_CLOSE_CHAT_WINDOW, (662, 406), .02),
    ):
        region, template = button.corp(image), button.image
        if template is not None and region.shape == template.shape:
            score = cv2.matchTemplate(region, template, cv2.TM_SQDIFF_NORMED)[0, 0]
            if score <= limit:
                return 'chat', point
    return None


def _clear_invitation_overlays(device, deadline):
    previous = None
    for attempt in range(3):
        overlay = _invitation_overlay(device.image)
        if overlay is None:
            if previous:
                logger.info('Mentorship invitation overlay cleared: %s', previous)
            return True
        kind, point = overlay
        if point is None or attempt == 2 or time.monotonic() + .6 >= deadline:
            logger.warning('Mentorship invitation overlay still blocks the receiver: %s', kind)
            return False
        device.click(*point, control_name='mentorship_invitation_close_' + kind)
        previous = kind
        time.sleep(.6)
        device.screenshot()
    return False


def wait_invitation_session_ready(device, timeout=20):
    box = (280, 0, 720, 140)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default', keyword='',
                     name='mentorship_invitation_login_settle_v10')
    deadline = time.monotonic() + timeout
    stable = 0
    while time.monotonic() < deadline:
        device.screenshot()
        words = ''.join(''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(device.image))
        stable = 0 if any(label in words for label in ('正在连接', '正在登录')) else stable + 1
        if stable >= 2:
            return True
        time.sleep(1)
    logger.warning('徒弟登录提示仍未消失，本轮不发送邀请，保留进度')
    return False


def accept_guard_invitation(device, timeout=15, interval=0.2, ready=None):
    """Accept only a recognized guardian banner; confirm the room afterwards.

    The caller should start this poll before sending the invitation. A click is
    never proof of joining: only the guardian room marker confirms the result.
    """
    deadline = time.monotonic() + timeout
    clicked = False
    previous_point = None
    last_click = 0.0
    saved = False
    while time.monotonic() < deadline:
        device.screenshot()
        before_cleanup = device.image
        if not _clear_invitation_overlays(device, deadline):
            return False
        image = device.image
        if image is not before_cleanup:
            previous_point = None
        if ready is not None and not ready.is_set():
            ready.set()
        if not saved and image is not None and deadline - time.monotonic() < timeout - 2:
            path = Path('log/mentorship/guard_invite_live.png')
            path.parent.mkdir(parents=True, exist_ok=True)
            cv2.imencode('.png', cv2.cvtColor(image, cv2.COLOR_RGB2BGR))[1].tofile(str(path))
            saved = True
        if clicked and detect(image, 'guard_room'):
            return True
        point = guard_accept_position(image)
        now = time.monotonic()
        # A short-lived or shifting overlay can disappear between frames.
        # Require the same verified accept control in consecutive frames.
        if (point and previous_point and max(abs(a - b) for a, b in zip(point, previous_point)) <= 4
                and now - last_click >= 1):
            device.click(*point, control_name='mentorship_accept_guard_invitation')
            clicked = True
            last_click = now
            previous_point = None
        else:
            previous_point = point
        time.sleep(interval)
    if getattr(device, 'image', None) is not None:
        path = Path('log/mentorship/guard_invite_timeout.png')
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imencode('.png', cv2.cvtColor(device.image, cv2.COLOR_RGB2BGR))[1].tofile(str(path))
    logger.warning('Guardian invitation was not received or room not verified; no battle credit')
    return False


def invite_guard_with_listener(device, send_invitation, timeout=15):
    """Start listening before sending; only succeed after verified room entry."""
    logger.info('Mentorship invitation recovery: %s', INVITATION_OVERLAY_VERSION)
    if not wait_invitation_session_ready(device):
        return False
    device.screenshot()
    if not _clear_invitation_overlays(device, time.monotonic() + 6):
        return False
    ready = Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        listener = executor.submit(accept_guard_invitation, device, timeout, 0.2, ready)
        if not ready.wait(10):
            return False
        if not send_invitation():
            # The listener remains bounded even if sending failed.
            return False
        try:
            return listener.result()
        except GameStuckError:
            logger.warning('Guardian invitation listener stalled; return to verified room cleanup and retry')
            return False
