from adbutils import device
from module.config.local_values import local_text

from module.config.config import Config
from module.device.device import Device
from tasks.Component.SwitchAccount.assets import SwitchAccountAssets
from tasks.Component.SwitchAccount.connection_recovery import AccountSwitchConnectionError
from tasks.Component.SwitchAccount.exit_game import ExitGame
from tasks.Component.SwitchAccount.login_account import LoginAccount
from tasks.Component.SwitchAccount.switch_account_config import AccountInfo
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_login
from tasks.base_task import BaseTask
from tasks.Restart.login import LoginHandler

from module.logger import logger
from module.atom.ocr import RuleOcr
from module.exception import RequestHumanTakeover, GameStuckError, GameTooManyClickError
import re
import time


class SwitchAccount(LoginAccount, ExitGame, GameUi, SwitchAccountAssets):

    @staticmethod
    def verification_name(text):
        return re.sub(r'[\s#·•]', '', text or '').rstrip('。.,，、★')

    # OCR regularly swaps glyphs that look alike (BTWD11 -> BTWDI1, TEST2 ->
    # TE5T2). Fold each group to one canonical character before comparing, so a
    # single misread glyph no longer aborts the switch, while a genuinely
    # different digit or a truncated nickname still fails.
    _CONFUSABLE_GROUPS = (
        frozenset(('1', 'I', 'L', 'i', 'l', '|', '丨')),
        frozenset(('0', 'O', 'o')),
        frozenset(('5', 'S', 's')),
        frozenset(('2', 'Z', 'z')),
        frozenset(('8', 'B', 'b')),
    )

    @staticmethod
    def _fold_confusables(text):
        table = {}
        for group in SwitchAccount._CONFUSABLE_GROUPS:
            canonical = sorted(group)[0]
            for char in group:
                table[char] = canonical
        return ''.join(table.get(char, char) for char in text.upper())

    @staticmethod
    def names_match(expected, observed):
        expected = SwitchAccount.verification_name(expected)
        observed = SwitchAccount.verification_name(observed)
        if not expected or not observed:
            return False
        if expected == observed:
            return True
        return SwitchAccount._fold_confusables(expected) == SwitchAccount._fold_confusables(observed)

    @staticmethod
    def read_identity_name(image, expected, reader):
        observed = SwitchAccount.verification_name(reader.ocr(image))
        if (re.fullmatch(r'[A-Za-z0-9]{1,5}', expected)
                and observed == expected + '★一'):
            box = (125, 25, 90, 32)
            narrow = RuleOcr(roi=box, area=box, mode='Single', method='Default',
                             keyword='', name='switch_short_character_verify')
            return SwitchAccount.verification_name(narrow.ocr(image))
        return observed

    def __init__(self, config: Config, device: Device, to: AccountInfo, frm: AccountInfo = None):
        """

        @param config:
        @type config:
        @param device:
        @type device:
        @param to: 要登录的账号信息
        @type to:
        @param frm: 上一个账号信息 ,避免关键字from
        @type frm:
        """
        super().__init__(config, device)
        self.to_account_info = to
        self.from_account_info = frm
        if to.svr == '砂狐乐园' and to.character.startswith(local_text('LOCAL_OCR_NAME')):
            from tasks.Component.SwitchAccount.character_list import MingCharacterList
            self.O_SA_SELECT_SVR_CHARACTER_LIST=MingCharacterList(to.character)

    def switchAccount(self, skip_harvest=False):
        logger.info("start switchAccount %s-%s", self.to_account_info.character, self.to_account_info.svr)
        self.screenshot()
        if self.account_selector_open():
            # A previous failed switch can leave the SDK account list open over
            # the login page. Its dialog hides the page_login markers and would
            # otherwise trap ui_get_current_page in its timeout loop.
            logger.info('Close stale account selector before resolving the login page')
            if not self.close_account_selector():
                raise GameStuckError('Cannot close stale account selector')
            self.screenshot()
        # 判断所处界面
        curPage = self.ui_get_current_page(skip_first_screenshot=False)

        if curPage != page_login and curPage != page_main:
            self.ui_goto(page_main)
            curPage = self.ui_get_current_page()
        if curPage == page_main:
            self.exitGame()

        # 网络较差时，登录页的服务器/角色列表会长时间加载不出来。
        # 这种情况不需要重启游戏，原样再执行一遍切号动作即可。
        login_ok = False
        self._sdk_selection_unverified = False
        for attempt in range(3):
            if attempt:
                logger.warning('Login page did not load; re-run the account switch action (%s/3)', attempt + 1)
                self.device.click_record_clear()
                self.device.stuck_record_clear()
                time.sleep(5)
            else:
                # A stale watchdog from an earlier page must not abort the retry.
                self.device.stuck_record_clear()
            try:
                login_ok = self.login(self.to_account_info)
            except AccountSwitchConnectionError:
                # The caller must restart the whole switch from a verified page.
                raise
            except (GameStuckError, GameTooManyClickError) as error:
                logger.warning('Login attempt failed: %s; re-run the account switch action', error)
                login_ok = False
            if login_ok:
                break
            if self._sdk_selection_unverified and self.__dict__.get('defer_unverified_sdk') is True:
                # The selector already re-read the row. A network retry here
                # would repeat an identity check as if the page had timed out.
                return False
        if not login_ok:
            return False
        logger.info("%s login suc", self.to_account_info.character)
        # 处理位于登录界面各种奇葩弹窗
        login_handler = LoginHandler(config=self.config, device=self.device)
        login_handler.set_specific_usr(self.to_account_info.svr)
        if skip_harvest:
            # Account enumeration must not collect gifts or run optional daily
            # actions before the support account's identity has been verified.
            if self.recover_switch_connection:
                login_handler.screenshot = self.screenshot
            login_handler._app_handle_login()
        else:
            login_handler.app_handle_login()

        # Keep the nickname and its numeric suffix, excluding the decorative
        # badge on the right that some profile frames read as an extra "人".
        name_ocr = RuleOcr(roi=(125,25,120,32), area=(125,25,120,32),
                           mode='Single', method='Default', keyword='', name='switch_character_verify')
        observed = ''
        expected = self.verification_name(self.to_account_info.character)
        for _ in range(3):
            self.screenshot()
            observed = self.verification_name(name_ocr.ocr(self.device.image))
            if observed == expected:
                logger.info('Verified current character: %s', self.to_account_info.character)
                return True
            if self.names_match(expected, observed):
                logger.warning('Accepted approximate character match: expected %s, observed %s',
                               expected, observed)
                return True
        # The courtyard font can read 冥 as 买. Require the exact remaining
        # nickname and a separately matched observed 冥 glyph in two frames.
        if re.fullmatch(r'BTWD[0-9]+', expected) and observed != expected:
            box = (120, 20, 130, 45)
            reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                             keyword='', name='switch_character_full_row')
            verified = 0
            for frame in range(2):
                self.screenshot()
                rows = reader.detect_and_ocr(self.device.image)
                if not any(self.names_match(expected, row.ocr_text) for row in rows):
                    break
                verified += 1
                if frame == 0:
                    time.sleep(.5)
            if verified == 2:
                logger.info('Verified current character with two exact full-row reads: %s', expected)
                return True
        if re.fullmatch(r'[A-Za-z0-9]{1,5}', expected) and observed == expected + '★一':
            verified = []
            for _ in range(2):
                self.screenshot()
                verified.append(self.read_identity_name(self.device.image, expected, name_ocr))
            if len(verified) == 2 and all(self.names_match(expected, value) for value in verified):
                logger.info('Verified short character without background decoration: %s', expected)
                return True
        if (expected.startswith(local_text('LOCAL_OCR_NAME')) and observed
                and len(observed) == len(expected) and observed[0] != expected[0]
                and self.names_match(expected[1:], observed[1:])):
            from module.atom.image import RuleImage
            glyph=RuleImage(roi_front=(130,33,21,22),roi_back=(125,28,31,32),
                            method='Template matching',threshold=.90,
                            file='./tasks/Component/SwitchAccount/res/sa_ming_character.png')
            verified=0
            for _ in range(2):
                self.screenshot()
                if not self.appear(glyph):
                    break
                verified+=1
            if verified==2:
                logger.info('Verified character using observed 冥 glyph and exact remaining nickname: %s', expected)
                return True
        raise RequestHumanTakeover(f'Character verification failed: expected {self.to_account_info.character}, observed {observed}')


if __name__ == '__main__':
    config = Config('oas1')
    device=Device()
    toAccount=AccountInfo(account=local_text('LOCAL_EXAMPLE_ACCOUNT'), account_alias="emailO#emailo", apple_or_android=True, character="粘贴", svr="立秋夕烛")
    sa=SwitchAccount(config,device,toAccount)
    sa.switchAccount()
