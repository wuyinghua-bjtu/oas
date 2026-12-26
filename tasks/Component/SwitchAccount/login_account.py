import math
import time

import cv2
from module.atom.click import RuleClick
from module.atom.gif import RuleGif
from module.atom.image import RuleImage
from module.atom.ocr import RuleOcr
from module.atom.swipe import RuleSwipe
from module.logger import logger
from module.exception import GameStuckError
from tasks.Component.SwitchAccount.assets import SwitchAccountAssets
from tasks.Component.SwitchAccount.connection_recovery import (
    AccountSwitchConnectionError, LOGIN_CONNECTION_RECOVERY_VERSION, connection_dialog,
)
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo
from tasks.Component.SwitchAccount.sdk_identity import SdkIdentity, clipped_domain
from tasks.base_task import BaseTask


def dismiss_new_server_promotion(task):
    """Dismiss the observed promotion only when its text and cancel match."""
    box = (430,240,440,250)
    reader = RuleOcr(roi=box,area=box,mode='Full',method='Default',keyword='',
                     name='new_server_promotion')
    words = ''.join(row.ocr_text for row in reader.detect_and_ocr(task.device.image)).replace(' ','')
    if all(text in words for text in ('新服集结','立即前往','取消')):
        task.device.click(530,450,control_name='cancel_new_server_promotion')
        return True
    return False


def normalize_server_name(server):
    normalized = ''.join(server.split()).strip('!！:：|｜').replace('极乐沙城', '极乐砂城')
    for prefix in ('网易-', '网易一'):
        if normalized.startswith(prefix):
            return normalized[len(prefix):]
    return normalized


def sdk_account_login_visible(image):
    shape = getattr(image, 'shape', None)
    if not isinstance(shape, tuple) or shape[:2] != (720, 1280):
        return False
    box = (360, 175, 570, 380)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='sdk_account_login_panel')
    rows = reader.detect_and_ocr(image)
    labels = [''.join(row.ocr_text.split()) for row in rows]
    if '登录' not in labels or not any('上次登录' in label for label in labels):
        return False
    if '其他账号登录' in labels:
        return True
    # The saved-account panel can omit the alternate-login label. Require a
    # single mailbox and the exact Login button in their own regions instead.
    mailboxes = [row for row, text in zip(rows, labels) if '@' in text or '＠' in text]
    buttons = [row for row, text in zip(rows, labels) if text == '登录']
    if len(mailboxes) != 1 or len(buttons) != 1:
        return False

    def in_region(row, left, top, right, bottom):
        points = row.box
        x = box[0] + sum(float(p[0]) for p in points) / len(points)
        y = box[1] + sum(float(p[1]) for p in points) / len(points)
        return left <= x <= right and top <= y <= bottom

    return (in_region(mailboxes[0], 440, 270, 875, 350)
            and in_region(buttons[0], 450, 390, 830, 490))


class LoginAccount(BaseTask, SwitchAccountAssets):
    recover_switch_connection = False

    def screenshot(self):
        image = super().screenshot()
        if not self.recover_switch_connection:
            return image
        hinted = '无法访问服务器' in self.__dict__.get('_remote_login_ocr_text', '')
        visible, button = connection_dialog(image, hinted=hinted)
        if not visible:
            return image

        logger.warning('切号遇到无法访问服务器，暂停原操作并尝试安全返回登录界面')
        if button is None:
            raise AccountSwitchConnectionError(returned=False)
        self.device.click(*button, control_name='switch_connection_acknowledge')
        recognized_frames = 0
        for _ in range(6):
            time.sleep(.5)
            image = self.device.screenshot()
            still_visible, _ = connection_dialog(image, hinted=True)
            if not still_visible and any(self.appear(rule) for rule in (
                    self.I_CHECK_LOGIN_FORM, self.I_SA_SWITCH_ACCOUNT_BTN,
                    self.I_SA_NETEASE_GAME_LOGO, self.I_SA_LOGIN_FORM_APPLE)):
                recognized_frames += 1
                if recognized_frames == 2:
                    self.device.click_record_clear()
                    self.device.stuck_record_clear()
                    raise AccountSwitchConnectionError(returned=True)
            else:
                recognized_frames = 0
        raise AccountSwitchConnectionError(returned=False)

    def selected_server_matches(self, server):
        expected = normalize_server_name(server)
        for frame in range(2):
            observed = normalize_server_name(self.get_svr_name())
            if observed != expected:
                logger.warning('Selected server mismatch: expected %s, observed %s', server, observed)
                return False
            if frame == 0:
                time.sleep(0.5)
        return True

    def login_banner_matches(self, accountInfo):
        box = (450, 50, 400, 60)
        text = ''.join(item.ocr_text.replace(' ', '')
                       for item in RuleOcr(roi=box, area=box, mode='Full', method='Default',
                                           keyword='', name='login_selected_account_banner')
                       .detect_and_ocr(self.device.image))
        return SdkIdentity(accountInfo, self.__dict__.get("sdk_login_roster", ())).direct(text)

    def account_selector_open(self):
        for item in self.O_SA_ACCOUNT_ACCOUNT_LIST.detect_and_ocr(self.device.image):
            text = ''.join(item.ocr_text.split())
            if '@' in text or '****' in text or '上次登录' in text:
                return True
        return False

    def close_account_selector(self, attempts=3):
        self.screenshot()
        for attempt in range(attempts):
            if not self.account_selector_open():
                return True
            self.device.click_record_clear()
            self.click(self.C_SA_LOGIN_FORM_ACCOUNT_CLOSE_BTN)
            time.sleep(0.5)
            self.screenshot()
            if self.account_selector_open() and attempt >= 1:
                try:
                    self.device.adb_shell(['input', '-d', str(self.device.active_app_display_id()),
                                           'keyevent', '4'])
                    time.sleep(0.5)
                    self.screenshot()
                except Exception as error:
                    logger.warning('Back key did not close account selector: %s', error)
        return not self.account_selector_open()

    def appear(self, target, *args, **kwargs):
        if not getattr(self, '_appear_contract_logged', False):
            logger.info('LoginAccount matcher loaded: login-appear-target-v1')
            self._appear_contract_logged = True
        matched = super().appear(target, *args, **kwargs)
        if matched or target is not self.I_CHECK_LOGIN_FORM:
            return matched
        from tasks.GameUi.login_page import current_login_page_visible
        return current_login_page_visible(self.device.image)

    def wait_for_login_entry(self, timeout=15):
        """Wait for the SDK transition, including an already open user center."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.screenshot()
            if any(self.appear(rule) for rule in (
                    self.I_CHECK_LOGIN_FORM, self.I_SA_NETEASE_GAME_LOGO,
                    self.I_SA_SWITCH_ACCOUNT_BTN, self.I_SA_LOGIN_FORM_APPLE)):
                return True
            if (self.appear(self.I_SA_CHECK_SELECT_SVR_1)
                    or self.appear(self.I_SA_CHECK_SELECT_SVR_2)
                    or self.ocr_appear(self.O_SA_CHECK_SELECT_SVR)):
                self.click(self.C_SA_LOGIN_FORM_CANCEL_SVR_SELECT, interval=1.5)
                time.sleep(0.5)
                continue
            time.sleep(0.5)
        return False

    def submit_account_login(self, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.screenshot()
            # These pages use different regions. RuleGif shares its first
            # target's region, so match each page independently.
            if self.appear(self.I_SA_LOGIN_FORM_APPLE):
                return True
            # Some SDK versions return to the user center immediately after
            # authentication. The caller verifies the selected account there.
            if self.appear(self.I_SA_SWITCH_ACCOUNT_BTN):
                return True
            if (self.appear(self.I_CHECK_LOGIN_FORM)
                    and not self.appear(self.I_SA_NETEASE_GAME_LOGO)
                    and not sdk_account_login_visible(self.device.image)):
                return True
            if sdk_account_login_visible(self.device.image):
                box = (450, 390, 380, 100)
                reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                                 keyword='', name='sdk_verified_login_button')
                rows = [row for row in reader.detect_and_ocr(self.device.image)
                        if ''.join(row.ocr_text.split()) == '登录']
                if len(rows) == 1:
                    points = rows[0].box
                    self.device.click(int(box[0] + sum(float(point[0]) for point in points) / len(points)),
                                      int(box[1] + sum(float(point[1]) for point in points) / len(points)),
                                      control_name='sdk_verified_account_login')
                    time.sleep(2)
                continue
            self.appear_then_click(self.I_SA_ACCOUNT_LOGIN_BTN, interval=1)
        logger.warning('Account authentication did not reach a supported page within %ss', timeout)
        return False

    def get_svr_name(self):
        self.screenshot()
        ocrRes = self.O_SA_LOGIN_FORM_SVR_NAME.ocr(self.device.image)
        return ocrRes

    def switch_svr(self, svrName: str):
        """
            需保证账号已登录 且处于登录界面
        @param svrName:
        @type svrName:
        """
        self.O_SA_LOGIN_FORM_SVR_NAME.keyword = svrName
        if self.ocr_appear(self.O_SA_LOGIN_FORM_SVR_NAME):
            return True
        if not self.ui_click(self.C_SA_LOGIN_FORM_SWITCH_SVR_BTN, self.O_SA_CHECK_SELECT_SVR, 1.5, timeout=12):
            return False
        # 展开底部角色列表,显示角色所属服务器
        self.screenshot()
        if self.appear(self.I_SA_CHECK_SELECT_SVR_1) and (not self.appear(self.I_SA_CHECK_SELECT_SVR_2)):
            self.click(self.O_SA_SELECT_SVR_CHARACTER_LIST)

        self.O_SA_SELECT_SVR_SVR_LIST.keyword = svrName
        found = False
        lastSvrList: tuple = ()
        while 1:
            self.screenshot()
            # 灰度图
            self.device.image = cv2.cvtColor(self.device.image, cv2.COLOR_BGR2GRAY)
            # ret, self.device.image = cv2.threshold(self.device.image, 200, 255, cv2.THRESH_OTSU)
            ret, self.device.image = cv2.threshold(self.device.image, 100, 255, cv2.THRESH_BINARY)
            # self.device.image = cv2.adaptiveThreshold(self.device.image, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 25, 10)
            self.device.image = abs(255 - self.device.image)

            # RGB图
            self.device.image = cv2.cvtColor(self.device.image, cv2.COLOR_GRAY2RGB)

            ocrRes = self.O_SA_SELECT_SVR_SVR_LIST.detect_and_ocr(self.device.image)
            # 受限于图像识别文字准确率,此处对识别结果与实际服务器名字 进行检查 字重合度大于阈值 就认为查找成功
            thresh = 0.5
            ocrSvrList = [res.ocr_text for res in ocrRes]
            for index, ocrSvrName in enumerate(ocrSvrList):
                if len(ocrSvrName) < 3:
                    break
                tmp = set(svrName).intersection(set(ocrSvrName))
                if len(tmp) > max(len(svrName), len(ocrSvrName)) * thresh:
                    logger.info("found svr %s which is similar with %s", ocrSvrName, svrName)
                    found = True
                    # 确定点击位置
                    box = ocrRes[index].box
                    self.O_SA_SELECT_SVR_SVR_LIST.area = [self.O_SA_SELECT_SVR_SVR_LIST.roi[0] + box[0][0],
                                                          self.O_SA_SELECT_SVR_SVR_LIST.roi[1] + box[0][1],
                                                          box[1][0] - box[0][0],
                                                          box[2][1] - box[1][1]]
                    # 跳出此层for循环
                    break
            # 两次OCR结果相等表示滑动到最右侧
            if found or lastSvrList == ocrSvrList:
                break
            lastSvrList = ocrSvrList
            self.swipe(self.S_SA_SVR_SWIPE_LEFT)
            time.sleep(3.5)
        if found:
            self.click(self.O_SA_SELECT_SVR_SVR_LIST, interval=1.5)
            return True
        # 没找到 点击空白区域关闭选择服务器界面
        self.click(self.C_SA_LOGIN_FORM_CANCEL_SVR_SELECT)
        return False

    def switch_character(self, characterName: str):
        """
              需保证账号已登录 且处于登录界面
        @param characterName:
        @return:
        @rtype:
        """
        logger.info("start switch_character")
        # 改成对比是否出现 已有角色 
        if not self.ui_click(self.C_SA_LOGIN_FORM_SWITCH_SVR_BTN, self.O_SA_CHECK_SELECT_SVR,
                             interval=getattr(self,'server_switch_interval',1),
                             timeout=getattr(self,'server_switch_timeout',12)):
            return False
        # 展开底部角色列表,显示角色所属服务器
        self.screenshot()
        while (not self.appear(self.I_SA_CHECK_SELECT_SVR_2)) and self.appear(self.I_SA_CHECK_SELECT_SVR_1):
            logger.info("open svr icon")
            self.click(self.C_SA_SELECT_SVR_CHARACTER_LIST, interval=1.5)
            self.wait_until_appear(self.I_SA_CHECK_SELECT_SVR_2, False, 1)
            # self.ui_click(self.C_SA_SELECT_SVR_CHARACTER_LIST, self.I_SA_CHECK_SELECT_SVR_2, 1.5)
            self.screenshot()

        self.O_SA_SELECT_SVR_CHARACTER_LIST.keyword = characterName
        lastCharacterNameList = []
        stable_reads = 0
        promotion_dismissals = 0
        while 1:
            self.screenshot()
            if dismiss_new_server_promotion(self):
                promotion_dismissals += 1
                if promotion_dismissals > 3:
                    raise GameStuckError('新服集结弹窗反复出现，停止切号')
                time.sleep(1)
                lastCharacterNameList = []
                stable_reads = 0
                continue
            ocrRes = self.O_SA_SELECT_SVR_CHARACTER_LIST.detect_and_ocr(self.device.image)
            # 去除角色等级数字
            characterNameList = [ocrResItem.ocr_text.lstrip('1234567890 ([<>])【】（）《》') for ocrResItem in ocrRes]
            logger.info(characterNameList)
            ocrResBoxList = [ocrResItem.box for ocrResItem in ocrRes]
            for index, item in enumerate(characterNameList):
                if item != characterName:
                    continue
                tmp = self.O_SA_SELECT_SVR_CHARACTER_LIST
                from copy import deepcopy
                tmpClick = RuleClick(
                    roi_back=deepcopy(tmp.roi),
                    roi_front=[
                        tmp.roi[0] + ocrResBoxList[index][0][0],
                        tmp.roi[1] + ocrResBoxList[index][0][1],
                        ocrResBoxList[index][1][0] - ocrResBoxList[index][0][0],
                        ocrResBoxList[index][2][1] - ocrResBoxList[index][1][1]],
                    name="tmpClick"
                )

                # 此时 tmp 内存储的时角色名位置,而点击角色名没有反应
                # 所以需要获取到对应的服务器图标位置
                tmpClick.roi_front[1] -= 30
                self.ui_click_until_disappear(tmpClick, stop=self.O_SA_CHECK_SELECT_SVR,
                                              interval=3)
                logger.info("character %s found,and clicked svr icon", characterName)
                return True
            stable_names=[name for name in characterNameList if name and not name.isdigit()]
            if lastCharacterNameList == stable_names:
                stable_reads += 1
                if stable_reads >= getattr(self, 'character_list_stable_reads', 1):
                    break
                time.sleep(0.5)
                continue
            stable_reads = 0
            logger.info(f'{characterName} not found,start swipe')
            lastCharacterNameList = stable_names
            self.swipe(self.S_SA_ACCOUNT_LIST_UP)
            # 等待滑动动画完成
            time.sleep(1.5)

        self.click(self.C_SA_LOGIN_FORM_CANCEL_SVR_SELECT, 1.5)
        return False

    def jump2SelectAccount(self):
        """
            跳转到切换账号页面 该页面有红色登录按钮
        @return:
        @rtype:
        """
        while 1:
            if self.appear(self.I_SA_NETEASE_GAME_LOGO) and self.appear(self.I_SA_ACCOUNT_LOGIN_BTN):
                return
            if self.appear_then_click(self.I_SA_SWITCH_ACCOUNT_BTN, interval=1.5):
                continue
            if self.appear(self.I_CHECK_LOGIN_FORM):
                self.click(self.C_SA_LOGIN_FORM_USER_CENTER, 1.5)
                continue
        return

    def selected_account_matches(self, accountInfo):
        identity = SdkIdentity(accountInfo, self.__dict__.get("sdk_login_roster", ()))
        clipped = False
        for frame in range(2):
            self.screenshot()
            if not self.appear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED):
                return False
            selected = self.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single(self.device.image).strip()
            if not identity.direct(selected):
                selected_box = (440, 275, 440, 65)
                selected_rows = RuleOcr(roi=selected_box, area=selected_box, mode='Full',
                                        method='Default', keyword='',
                                        name='selected_account_full_row').detect_and_ocr(self.device.image)
                if not identity.selected(selected, selected_rows):
                    return False
                clipped |= clipped_domain(selected) or clipped_domain(selected_rows[0].ocr_text)
            if frame == 0:
                time.sleep(.5)
        if clipped:
            logger.info('Verified selected SDK mailbox on two fresh frames: sdk-selected-domain-v4')
        return True

    def verify_saved_account_panel(self, identity):
        """Verify the front dialog before a background welcome banner can dismiss it."""
        box = (440, 270, 440, 80)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='sdk_saved_account_panel_identity')
        for frame in range(2):
            self.screenshot()
            if not sdk_account_login_visible(self.device.image):
                return False
            narrow = self.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single(self.device.image).strip()
            rows = [row for row in reader.detect_and_ocr(self.device.image)
                    if '@' in row.ocr_text or '＠' in row.ocr_text]
            if not identity.selected(narrow, rows):
                return False
            if frame == 0:
                time.sleep(.5)
        logger.info('Saved-account login dialog verified on two frames: sdk-saved-panel-v1')
        return True

    def selectAccount(self, accountInfo: AccountInfo):
        self._sdk_selection_unverified = False
        identity = SdkIdentity(accountInfo, self.__dict__.get("sdk_login_roster", ()))
        logger.info("start selectAccount")
        self.screenshot()
        sdk_panel = sdk_account_login_visible(self.device.image)
        if sdk_panel and self.verify_saved_account_panel(identity):
            return True
        banner_box = (450, 50, 400, 60)
        banner = ''.join(item.ocr_text.replace(' ', '')
                         for item in RuleOcr(roi=banner_box, area=banner_box, mode='Full',
                                             method='Default', keyword='',
                                             name='login_selected_account_banner').detect_and_ocr(self.device.image))
        if not sdk_panel and identity.direct(banner):
            # The login page already has this account selected. Its own row is
            # absent from the account list, so searching for it can never
            # succeed; close the selector and enter with the current account.
            logger.info('Target account is already selected in the login banner')
            return self.close_account_selector()
        self.O_SA_ACCOUNT_ACCOUNT_LIST.keyword = accountInfo.account
        self.O_SA_ACCOUNT_ACCOUNT_SELECTED.keyword = accountInfo.account
        scroll_down = RuleSwipe((650, 495, 10, 10), (650, 365, 10, 10),
                                mode='default', name='account_list_next')
        scroll_up = RuleSwipe((650, 365, 10, 10), (650, 495, 10, 10),
                              mode='default', name='account_list_previous')
        selection_attempts = 0
        # 正常情况一次就行,但防不住OCR搞幺蛾子 保险起见 多来几次吧 反正挂机不差这点
        for i in range(3):
            # A list that stops moving must end the search: repeating the same
            # swipe trips the click guard and aborts the whole scheduler.
            previous_visible = None
            stalled = 0
            swipes = 0
            reversed_search = False
            scroll = scroll_down
            remaining_frames = 100
            while 1:
                remaining_frames -= 1
                if remaining_frames < 0:
                    self._sdk_selection_unverified = True
                    logger.warning('Account list search did not settle within its frame budget')
                    return False
                self.screenshot()
                if self.appear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED):
                    if self.selected_account_matches(accountInfo):
                        return True
                    if selection_attempts:
                        # The selected account disappears from the open list.
                        # Read the closed row again instead of searching for
                        # the missing account through another full list pass.
                        time.sleep(.5)
                        if self.selected_account_matches(accountInfo):
                            return True
                        self._sdk_selection_unverified = True
                        logger.warning('Selected row remains unverified. Leaving SDK login unsubmitted.')
                        return False
                    self.ui_click_until_disappear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED,
                                                  interval=1.5)
                    continue

                # 账号列表已打开状态
                ocrRes = self.O_SA_ACCOUNT_ACCOUNT_LIST.detect_and_ocr(self.device.image)

                # 找到该账号
                scroll_target=False
                matches = [index for index, item in enumerate(ocrRes)
                           if identity.candidate(item.ocr_text)]
                if len(matches) > 1:
                    self._sdk_selection_unverified = True
                    logger.warning('Multiple saved account rows match the target. No account selected.')
                    return False
                for index in matches:
                    # if accountInfo.account in [ocrResItem.ocr_text for ocrResItem in ocrRes]:
                    #     index = [ocrResItem.ocr_text for ocrResItem in ocrRes].index(accountInfo.account)
                    ocrResBoxList = [ocrResItem.box for ocrResItem in ocrRes]
                    self.O_SA_ACCOUNT_ACCOUNT_LIST.area = [
                        self.O_SA_ACCOUNT_ACCOUNT_LIST.roi[0] + ocrResBoxList[index][0][
                            0],
                        self.O_SA_ACCOUNT_ACCOUNT_LIST.roi[1] + ocrResBoxList[index][0][
                            1],
                        ocrResBoxList[index][1][0] - ocrResBoxList[index][0][0],
                        ocrResBoxList[index][2][1] - ocrResBoxList[index][1][1]]
                    if self.O_SA_ACCOUNT_ACCOUNT_LIST.area[1] + self.O_SA_ACCOUNT_ACCOUNT_LIST.area[3] > 585:
                        logger.info('Target account is clipped at list bottom; scroll it into view')
                        self.swipe(scroll_down,1.5)
                        time.sleep(.5)
                        scroll_target=True
                        break
                    if selection_attempts >= 3:
                        self._sdk_selection_unverified = True
                        logger.warning('Saved account selection failed verification after three clicks')
                        return False
                    points = ocrResBoxList[index]
                    target_x = int(self.O_SA_ACCOUNT_ACCOUNT_LIST.roi[0]
                                   + sum(float(point[0]) for point in points) / len(points))
                    target_y = int(self.O_SA_ACCOUNT_ACCOUNT_LIST.roi[1]
                                   + sum(float(point[1]) for point in points) / len(points))
                    self.device.click(target_x, target_y, control_name='saved_account_row')
                    selection_attempts += 1
                    logger.info("Saved account row found, verifying selection")
                    if (self.wait_until_appear(self.I_SA_ACCOUNT_DROP_DOWN_CLOSED,wait_time=3)
                            and self.selected_account_matches(accountInfo)):
                        return True
                    scroll_target=True
                    break

                if scroll_target:
                    continue

                # 未找到该账号
                at_bottom = self.appear(self.I_SA_ACCOUNT_DROP_DOWN_ADD_ACCOUNT)
                visible = tuple(''.join(item.ocr_text.split()) for item in ocrRes)
                if visible and visible == previous_visible:
                    stalled += 1
                else:
                    stalled = 0
                if (at_bottom and not reversed_search) or stalled >= 2:
                    if reversed_search:
                        self._sdk_selection_unverified = True
                        logger.warning('Account list searched in both directions without a match')
                        return False
                    logger.info('Account list boundary reached; search earlier saved accounts')
                    reversed_search = True
                    scroll = scroll_up
                    previous_visible = None
                    stalled = 0
                else:
                    previous_visible = visible
                swipes += 1
                if swipes >= 40:
                    self._sdk_selection_unverified = True
                    logger.warning('Account list reached its end; [ %s ] was not found', accountInfo.account)
                    self.device.click_record_clear()
                    return False
                # The same swipe in a row must not accumulate into the click guard.
                self.device.click_record_clear()
                self.swipe(scroll, 1.5)
                time.sleep(0.5)
        logger.info("account [ %s ] not found ", accountInfo.account)
        return False

    # def loginSubmit(self, appleOrAndroid: bool):
    #     """
    #
    #     @param appleOrAndroid: 安卓平台还是苹果平台
    #     @type appleOrAndroid:   False           Apple
    #                             True            Android
    #     @return:
    #     @rtype:
    #     """
    #     self.screenshot()
    #     if not (self.appear(self.I_SA_ACCOUNT_LOGIN_BTN) and self.appear(self.I_SA_NETEASE_GAME_LOGO)):
    #         # 不在登录界面,返回失败
    #         return False
    #     self.ui_click(self.C_SA_LOGIN_FORM_LOGIN_BTN, self.I_SA_LOGIN_FORM_APPLE, 1)
    #     if appleOrAndroid:
    #         logger.info("APPLE selected")
    #         self.ui_click_until_disappear(self.I_SA_LOGIN_FORM_APPLE, 1)
    #     else:
    #         logger.info("ANDROID selected")
    #         self.ui_click_until_disappear(self.I_SA_LOGIN_FORM_ANDROID, 1)
    #     return True

    def login(self, accountInfo: AccountInfo) -> bool:
        """

        @param accountInfo:
        @type accountInfo:
        @return:    True    点击了"进入游戏"按钮
                    False   未找到相应角色
        @rtype:bool
        """
        if not self.wait_for_login_entry():
            logger.error("Unknown Page,%s %s Login Failed", accountInfo.character, accountInfo.svr)
            return False

        #
        identity = SdkIdentity(accountInfo, self.__dict__.get("sdk_login_roster", ()))
        isAccountLogon = False
        isCharacterSelected = False
        user_center_attempts = 0
        self.O_SA_ACCOUNT_ACCOUNT_SELECTED.keyword = accountInfo.account
        self.O_SA_LOGIN_FORM_USER_CENTER_ACCOUNT.keyword = accountInfo.account
        idle_rounds = 0
        last_clicks = len(self.device.click_record)
        close_attempts = 0
        stale_selector_attempts = 0
        while 1:
            self.screenshot()
            # A login page that neither loads nor reacts must not be waited on
            # forever: the device watchdog then raises "Wait too long" and takes
            # the whole script down. Give the attempt back to the caller instead,
            # which re-runs the account switch.
            if len(self.device.click_record) == last_clicks:
                idle_rounds += 1
                if idle_rounds >= 90:
                    logger.warning('Login page made no progress for %s rounds; re-run the account switch',
                                   idle_rounds)
                    self.device.click_record_clear()
                    return False
            else:
                idle_rounds = 0
            last_clicks = len(self.device.click_record)
            sdk_panel = sdk_account_login_visible(self.device.image)
            sdk_login_form = self.appear(self.I_SA_NETEASE_GAME_LOGO) or sdk_panel
            if (stale_selector_attempts < 3
                    and not sdk_panel
                    and not (sdk_login_form and self.appear(self.I_SA_ACCOUNT_LOGIN_BTN))
                    and self.account_selector_open()
                    and self.login_banner_matches(accountInfo)):
                logger.info('Target account already selected behind an open account selector; close it')
                self.device.click_record_clear()
                if not self.close_account_selector():
                    return False
                stale_selector_attempts += 1
                continue
            # 处于 选择服务器界面 直接点击空白区域退出该界面 进入切换账号流程
            if (self.appear(self.I_SA_CHECK_SELECT_SVR_1) or self.appear(self.I_SA_CHECK_SELECT_SVR_2)
                    or self.ocr_appear(self.O_SA_CHECK_SELECT_SVR)):
                self.click(self.C_SA_LOGIN_FORM_CANCEL_SVR_SELECT, interval=1.5)
                continue

            # 处于选择 苹果安卓界面
            if self.appear(self.I_SA_LOGIN_FORM_APPLE):
                btn = self.I_SA_LOGIN_FORM_ANDROID if accountInfo.apple_or_android else self.I_SA_LOGIN_FORM_APPLE
                self.ui_click_until_disappear(btn)
                isAccountLogon = True
                continue
            # 处于选择账号界面
            if sdk_login_form and not self.appear(self.I_SA_LOGIN_FORM_APPLE):
                if not accountInfo.account:
                    logger.error("param account is None,cannot switch account")
                    return False
                # 当前选择账号不是account
                if not identity.direct(self.O_SA_ACCOUNT_ACCOUNT_SELECTED.ocr_single(self.device.image).strip()):
                    # 没有找到account
                    if not self.selectAccount(accountInfo):
                        self.close_account_selector()
                        return False
                    # selectAccount 后更新图片
                    self.screenshot()
                # Android sessions can return directly to the game login page;
                # an Apple/Android chooser is no longer guaranteed to appear.
                if not self.submit_account_login():
                    return False
                self.screenshot()
                if self.appear(self.I_CHECK_LOGIN_FORM) and not self.appear(self.I_SA_NETEASE_GAME_LOGO):
                    isAccountLogon = True
                continue
            # 在用户中心界面
            if self.appear(self.I_SA_SWITCH_ACCOUNT_BTN):
                # 如果当前已登录用户就是account
                ocrRes = self.O_SA_LOGIN_FORM_USER_CENTER_ACCOUNT.ocr_single(self.device.image)
                # NOTE 由于邮箱账号@符号极易被误识别为其他,故对账号信息做预处理 便于比对
                if (accountInfo.account is None) or accountInfo.account == "" or identity.direct(ocrRes):
                    logger.info("current is the account we want:ocr result %s", ocrRes)
                    isAccountLogon = True
                    # The inner close loop has its own bound for guild switches.
                    close_attempts += 1
                    if close_attempts > 6:
                        logger.warning('User center did not close after %s clicks; re-run the account switch',
                                       close_attempts - 1)
                        self.device.click_record_clear()
                        return False
                    self.ui_click_until_disappear(self.C_SA_LOGIN_FORM_USER_CENTER_CLOSE_BTN, interval=1,
                                                  stop=self.I_SA_SWITCH_ACCOUNT_BTN)
                    continue
                #
                if self.ui_click(self.I_SA_SWITCH_ACCOUNT_BTN, self.I_SA_NETEASE_GAME_LOGO):
                    isAccountLogon = False
                    continue
                continue
            # 在游戏登录界面 不在用户中心 不在切换账号界面
            if not (self.appear(self.I_SA_NETEASE_GAME_LOGO) or self.appear(self.I_SA_SWITCH_ACCOUNT_BTN)):
                # 判断是否已经账号登录
                if not isAccountLogon:
                    if user_center_attempts >= 3:
                        logger.warning('User center did not open after three attempts; stop this account switch')
                        return False
                    if self.click(self.C_SA_LOGIN_FORM_USER_CENTER, interval=2):
                        user_center_attempts += 1
                    continue

                # 已登录 查找对应角色
                if not isCharacterSelected and self.switch_character(accountInfo.character):
                    isCharacterSelected = True
                    continue
                break
            continue

        # 切换角色失败 /未找到该角色
        # 尝试使用 选择服务器方式
        if isAccountLogon and not isCharacterSelected and accountInfo.svr is not None and accountInfo.svr != "":
            logger.info("try to find character with svrName %s", accountInfo.svr)
            isCharacterSelected = self.switch_svr(accountInfo.svr)
        if isAccountLogon and isCharacterSelected:
            if accountInfo.svr:
                if not self.selected_server_matches(accountInfo.svr):
                    if not self.switch_svr(accountInfo.svr) or not self.selected_server_matches(accountInfo.svr):
                        logger.warning('Cannot verify selected server for %s-%s', accountInfo.character, accountInfo.svr)
                        return False
            # 成功登录账号 找到角色
            # self.ui_click_until_disappear(self.C_SA_LOGIN_FORM_ENTER_GAME_BTN, stop=self.I_CHECK_LOGIN_FORM)
            logger.info("character %s-%s account:%s %s login Success", accountInfo.character, accountInfo.svr,
                        accountInfo.account,
                        'Android' if accountInfo.apple_or_android else 'Apple')
            return True

        logger.error("character %s-%s account:%s %s login Failed", accountInfo.character, accountInfo.svr,
                     accountInfo.account,
                     'Android' if accountInfo.apple_or_android else 'Apple')
        return False

    def ui_click_until_disappear(self, click, interval: float = 1, stop: RuleImage | RuleGif = None):
        """
        重写原ui_click_until_disappear方法,增加stop参数
        点击一个按钮直到stop消失
        如果click为RuleOcr ,直接当作RuleClick点击,不会进行ocr识别,
        @param interval:
        @param click:
        @param stop:
        @type stop:
        @return:
        """
        if (isinstance(click, RuleImage) or isinstance(click, RuleGif)) and (stop is None):
            stop = click
        if stop is None:
            raise ValueError('ui_click_until_disappear requires a disappearance rule')
        if self.recover_switch_connection and click is self.C_SA_LOGIN_FORM_USER_CENTER_CLOSE_BTN:
            self.screenshot()
            if not self.appear(stop):
                return
            self.click(click)
            for _ in range(6):
                time.sleep(.5)
                self.screenshot()
                if not self.appear(stop):
                    return
            raise GameStuckError('User center did not close after a single verified click')
        deadline = time.monotonic() + 30
        while 1:
            if time.monotonic() >= deadline:
                raise GameStuckError('Account switch transition did not disappear within 30 seconds')
            self.screenshot()
            if not self.appear(stop):
                break
            if isinstance(click, RuleClick) and click.name == 'tmpClick':
                box = (450, 245, 390, 85)
                promo = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                                keyword='', name='new_server_promotion')
                text = ''.join(item.ocr_text for item in promo.detect_and_ocr(self.device.image)).replace(' ', '')
                if '新服集结' in text and '立即前往' in text:
                    logger.info('Dismiss new server promotion after selecting existing character')
                    self.device.click(530, 450, control_name='cancel_new_server_promotion')
                    time.sleep(1)
                    self.screenshot()
                    if self.appear(stop):
                        self.device.click(1102, 112, control_name='close_character_selector')
                    time.sleep(1)
                    continue
            if isinstance(click, RuleImage) or isinstance(click, RuleGif):
                self.appear_then_click(click, interval=interval)
                continue
            elif isinstance(click, RuleClick):
                self.click(click, interval)
                continue
            elif isinstance(click, RuleOcr):
                self.click(click)
                continue
