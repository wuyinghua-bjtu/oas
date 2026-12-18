"""Keep the foster friend panel and its underlying growth page disjoint."""
import time

import cv2

from module.logger import logger


def panel_visible(task):
    return any(task.appear(asset) for asset in (
        task.I_U_ENTER_REALM, task.I_UTILIZE_FRIEND_GROUP, task.I_UTILIZE_ZONES_GROUP))


def enter(task):
    """Only retry the navigation tap if the same card and row are still shown."""
    if not task.appear(task.I_U_ENTER_REALM):
        logger.warning('未确认进入结界按钮，不使用旧坐标')
        return False
    original = task.device.image.copy()
    for attempt in range(2):
        point = task.I_U_ENTER_REALM.front_center()
        display = task.device.tap_active_app_display(*point)
        task.device.click_record_add('UTILIZE_ENTER_REALM')
        logger.info('点击进入好友结界 %s，显示器 %s，第 %s 次', point, display, attempt + 1)
        clear = 0
        for _ in range(4):
            time.sleep(.6)
            task.screenshot()
            clear = 0 if panel_visible(task) else clear + 1
            if clear >= 2:
                return True
        if attempt or not task.appear(task.I_U_ENTER_REALM):
            break
        current = task.device.image
        if any(cv2.absdiff(original[y:y+h, x:x+w], current[y:y+h, x:x+w]).mean() > 5
               for x, y, w, h in ((215, 216, 400, 385), (790, 345, 192, 112))):
            logger.warning('好友列表或卡片变化，取消再次进入')
            break
    logger.warning('好友列表未确认退出，禁止点击背景式神')
    return False
