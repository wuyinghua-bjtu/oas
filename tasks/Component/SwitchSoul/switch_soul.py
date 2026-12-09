# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import sleep
from typing import Union

from module.atom.click import RuleClick
from module.atom.long_click import RuleLongClick
from module.atom.ocr import RuleOcr
from module.atom.image import RuleImage
from module.base.timer import Timer
from module.logger import logger
from module.exception import GameStuckError

from tasks.base_task import BaseTask
from tasks.GameUi.assets import GameUiAssets
from tasks.Component.GeneralInvite.assets import GeneralInviteAssets
from tasks.Component.GeneralInvite.config_invite import InviteConfig, InviteNumber, FindMode
from tasks.Component.SwitchSoul.assets import SwitchSoulAssets



def switch_parser(switch_str: str) -> tuple:
    switch_list = switch_str.split(',')
    if len(switch_list) != 2:
        raise ValueError('Switch_str must be 2 length')
    return int(switch_list[0]), int(switch_list[1])


class SwitchSoul(BaseTask, SwitchSoulAssets):
    I_SOU_ALREADY_EQUIPPED_STACKED = RuleImage(
        roi_front=(468,176,344,31), roi_back=(380,145,520,125),
        threshold=0.85, method='Template matching',
        file='./tasks/Component/SwitchSoul/ss/ss_sou_already_equipped_stacked.png')

    def dismiss_optional_audio_download(self):
        box = (400, 170, 480, 350)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='soul_optional_audio')
        rows = reader.detect_and_ocr(self.device.image)
        text = ''.join(row.ocr_text for row in rows)
        cancel = [row for row in rows if row.ocr_text.strip() == '取消']
        if '式神音频' not in text or '后台下载' not in text or len(cancel) != 1:
            return False
        points = cancel[0].box
        self.device.click(int(box[0] + points[:, 0].mean()),
                          int(box[1] + points[:, 1].mean()),
                          control_name='soul_optional_audio_cancel')
        sleep(.5)
        return True

    def goto_shikigami_records(self, button):
        """
        进入式神录
        """
        while 1:
            self.screenshot()
            if self.appear(GameUiAssets.I_CHECK_RECORDS):
                break
            if self.appear_then_click(button, interval=1.5):
                continue
        logger.info('Entry shikigami records')

    def exit_shikigami_records(self) -> None:
        """
        退出式神录的界面
        :return:
        """
        while 1:
            self.screenshot()
            if not self.appear(self.I_SOU_CHECK_IN):
                break
            if self.appear_then_click(self.I_RECORD_SOUL_BACK, interval=3.5):
                continue
        logger.info('Exit shikigami records')


    def run_switch_soul(self, target: tuple | list[tuple] | str):
        """
        保证在式神录的界面
        :return:
        """
        if isinstance(target, str):
            try:
                target = switch_parser(target)
            except ValueError:
                logger.error('Switch soul config error')
                return
        self.click_preset()
        self.switch_souls(target)

    def soul_preset_panel_visible(self):
        box = (700, 65, 190, 65)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='soul_preset_panel_title')
        text = ''.join(''.join(row.ocr_text.split())
                       for row in reader.detect_and_ocr(self.device.image))
        return '队伍预设' in text or ('全队' in text and ('预设' in text or '御魂' in text))

    def wait_soul_preset_panel(self, attempts: int = 3, interval: float = 0.4) -> bool:
        """Confirm the preset panel on fresh frames.

        soul_preset_panel_visible() reads device.image without capturing, so a
        mid-animation frame can look empty while the panel is still open.
        """
        for index in range(attempts):
            self.screenshot()
            if self.soul_preset_panel_visible():
                return True
            if index + 1 < attempts:
                sleep(interval)
        return False

    def click_preset(self) -> None:
        """
        点击预设
        :return:
        """
        deadline = Timer(45).start()
        audio_checked = False
        while 1:
            self.screenshot()
            if not audio_checked:
                audio_checked = True
                if self.dismiss_optional_audio_download():
                    deadline.reset()
                    continue
            if self.soul_preset_panel_visible():
                break
            if deadline.reached():
                raise GameStuckError('Cannot recognize soul preset panel')
            if self.appear(self.I_SOUL_PRESET):
                self.click(self.I_SOUL_PRESET, interval=3)
                continue
        logger.info('Click preset in switch soul')

    def switch_soul_one(self, group: int, team: int) -> None:
        """
        设置一个队伍的预设御魂
        :param group: 只能是[1-7]
        :param team: 只能是[1-4]
        :return:
        """

        def get_group_assets(group: int) -> tuple:
            match = {
                1: tuple([self.C_SOU_GROUP_1, self.I_SOU_CHECK_GROUP_1]),
                2: tuple([self.C_SOU_GROUP_2, self.I_SOU_CHECK_GROUP_2]),
                3: tuple([self.C_SOU_GROUP_3, self.I_SOU_CHECK_GROUP_3]),
                4: tuple([self.C_SOU_GROUP_4, self.I_SOU_CHECK_GROUP_4]),
                5: tuple([self.C_SOU_GROUP_5, self.I_SOU_CHECK_GROUP_5]),
                6: tuple([self.C_SOU_GROUP_6, self.I_SOU_CHECK_GROUP_6]),
                7: tuple([self.C_SOU_GROUP_7, self.I_SOU_CHECK_GROUP_7]),
            }
            return match[group]

        def get_team_asset(team: int):
            match = {
                1: self.I_SOU_SWITCH_1,
                2: self.I_SOU_SWITCH_2,
                3: self.I_SOU_SWITCH_3,
                4: self.I_SOU_SWITCH_4,
            }
            return match[team]

        # 滑动至分组最上层(分組過多, 导致第一个分组显示不全)
        # 分组名 OCR 会抖动，滑动次数必须有上限；面板一旦关掉就不能继续盲滑。
        cur_text = ""
        for _ in range(3):
            self.screenshot()
            if not self.soul_preset_panel_visible():
                logger.warning('Soul preset panel closed while scrolling to top; reopening')
                self.click_preset()
                break
            compare1 = self.O_SS_GROUP_NAME.detect_and_ocr(self.device.image)
            ocr_text = str([result.ocr_text for result in compare1])
            # 相等时 滑动到最上层
            if cur_text == ocr_text:
                break
            cur_text = ocr_text
            # 向上滑动
            self.swipe(self.S_SS_GROUP_SWIPE_UP, 1.5)
            # 等待滑动动画
            sleep(0.5)

        if group < 1 or group > 7:
            raise ValueError('Switch soul_one group must be in [1-7]')
        if team < 1 or team > 4:
            raise ValueError('Switch soul_one team must be in [1-4]')
        # 这一步是选择组
        target_click, target_check = get_group_assets(group)
        # while 1:
        #     self.screenshot()
        #     if self.click(target_click, interval=1):
        #         continue
        #     if self.appear(target_check):
        #         break
        # 2023.8.5 修改为无反馈的点击切换
        # 面板可能刚被滑动动画或误触关掉：用新帧复核，必要时重新打开，而不是直接判死。
        if not self.wait_soul_preset_panel():
            logger.warning('Soul preset panel lost before group selection; reopening')
            self.click_preset()
        for i in range(2):
            self.click(target_click)
            sleep(0.5)
        # 点击队伍
        target_team = get_team_asset(team)
        # The fourth row is clipped by the fixed bottom bar in the current UI.
        # Scroll exactly one row so preset 4 occupies the former row-3 slot.
        if (team == 4 and group == 3
                and any(base.__name__ == 'BondlingFairylandAssets' for base in type(self).__mro__)):
            for _ in range(4):
                self.device.swipe((750, 310), (750, 575), duration=0.4)
            expected = None
            if any(base.__name__ == 'BondlingFairylandAssets' for base in type(self).__mro__) and group == 3:
                expected = self.config.bondling_fairyland.bondling_config.bondling_stone_class
                expected = getattr(expected, 'value', expected)
            for _ in range(6):
                self.screenshot()
                rows = self.O_SS_TEAM_NAME.detect_and_ocr(self.device.image)
                row = next((r for r in rows if expected and str(expected) in r.ocr_text), None)
                if row is not None:
                    y = int(row.box[:, 1].mean()) + self.O_SS_TEAM_NAME.roi[1]
                    if y < 595:
                        target_team = RuleImage(
                            roi_front=(978,y-13,25,26), roi_back=(962,y-25,58,50),
                            threshold=0.8, method='Template matching', file=self.I_SOU_SWITCH_3.file)
                        break
                self.device.swipe((750, 540), (750, 420), duration=0.5)
                sleep(0.5)
            else:
                raise GameStuckError(f'Cannot locate preset row {group},{team}: {expected}')
        self.apply_soul_preset(target_team, group, team)
        logger.info(f'Switch soul_one group {group} team {team}')

    def apply_soul_preset(self, target_team, group, team):
        timeout = Timer(15).start()
        confirmed = False
        confirmation_clicked = False
        selected = False
        stable_frames = 0
        while not timeout.reached():
            self.screenshot()
            # Check immediately after every click: this toast is brief and
            # replaces the confirmation dialog when the same preset is in use.
            if selected and self.preset_already_equipped():
                logger.info('Preset group %s team %s is already equipped', group, team)
                return
            if self.appear(self.I_SOU_SWITCH_SURE):
                if self.appear_then_click(self.I_SOU_SWITCH_SURE, interval=1):
                    confirmation_clicked = True
                confirmed = True
                stable_frames = 0
                continue
            if self.appear_then_click(self.I_CHECK_BLOCK, interval=1):
                stable_frames = 0
                continue
            if confirmed:
                if confirmation_clicked and self.appear(self.I_SOU_TEAM_PRESENT):
                    stable_frames += 1
                    if stable_frames >= 2:
                        return
                else:
                    stable_frames = 0
                continue
            if self.appear_then_click(target_team, interval=3):
                selected = True
        raise GameStuckError(f'Cannot confirm soul preset group {group} team {team}')

    def preset_already_equipped(self):
        if self.appear(self.I_SOU_ALREADY_EQUIPPED) or self.appear(self.I_SOU_ALREADY_EQUIPPED_STACKED):
            return True
        # The toast scales while fading in. Its final word may be OCR'd as
        # 木/来, so use the complete, unambiguous prefix for this state.
        ocr = RuleOcr(roi=(380,150,510,125), area=(380,150,510,125),
                      mode='Full', method='Default', keyword='', name='soul_already_equipped')
        text = ''.join(''.join(item.ocr_text.split()) for item in ocr.detect_and_ocr(self.device.image))
        return '全队正在使用预设御魂' in text

    def switch_souls(self, target: tuple or list[tuple]) -> None:
        """
        切换御魂
        :param target: [(1, 1), (2, 2), (3, 3), (4, 4)]  或者是单独的一个元组(4, 4) 第一个是组, 第二个是队伍
        :return:
        """
        if isinstance(target, tuple):
            target = [target]
        for group, team in target:
            group = int(group)
            team = int(team)
            self.switch_soul_one(group, team)

    def run_switch_soul_by_name(self, groupName, teamName):
        """
        保证在式神录的界面
        :return:
        """
        if isinstance(groupName, str) and isinstance(teamName, str):
            self.click_preset()
            self.switch_soul_by_name(groupName, teamName)

    def switch_soul_by_name(self, groupName, teamName):
        """
        保证在式神录的界面
        :return:
        """
        logger.hr('Switch soul by name')
        # 滑动至分组最上层
        last_group_text = ''
        while 1:
            self.screenshot()
            compare1 = self.O_SS_GROUP_NAME.detect_and_ocr(self.device.image)
            now_group_text = str([result.ocr_text for result in compare1])
            if now_group_text == last_group_text:
                break
            self.swipe(self.S_SS_GROUP_SWIPE_UP, 2)
            sleep(2.5)
            last_group_text = now_group_text
        logger.info('Swipe to top of group')

        # 判断有无目标分组
        while 1:
            self.screenshot()
            # 获取当前分组名
            results = self.O_SS_GROUP_NAME.detect_and_ocr(self.device.image)
            text1 = [result.ocr_text for result in results]
            # 判断当前分组有无目标分组
            result = set(text1).intersection({groupName})
            # 有则跳出检测
            if result and len(result) > 0:
                break
            self.swipe(self.S_SS_GROUP_SWIPE_DOWN)
            sleep(1.5)
        logger.info('Swipe down to find target group')

        # 选中分组
        while 1:
            self.screenshot()
            self.O_SS_GROUP_NAME.keyword = groupName
            if self.ocr_appear_click(self.O_SS_GROUP_NAME):
                break
        logger.info(f'Select group {groupName}')

        # 滑动至阵容最上层
        last_team_text = ''
        while 1:
            self.screenshot()
            compare1 = self.O_SS_TEAM_NAME.detect_and_ocr(self.device.image)
            now_team_text = str([result.ocr_text for result in compare1])
            # 向上滑动
            if now_team_text == last_team_text:
                break
            self.swipe(self.S_SS_TEAM_SWIPE_DOWN, 1.5)
            sleep(2)
            last_team_text = now_team_text
        logger.info('Swipe to top of team')

        # 判断当前分组有无目标阵容
        while 1:
            self.screenshot()
            # 获取当前阵容名
            results = self.O_SS_TEAM_NAME.detect_and_ocr(self.device.image)
            text1 = [result.ocr_text for result in results]
            # 判断当前分组有无目标阵容
            result = set(text1).intersection({teamName})
            # 有则跳出检测
            if result and len(result) > 0:
                break
            self.swipe(self.S_SS_TEAM_SWIPE_UP, 0.3)
        logger.info('Swipe up to find target team')

        # 选中分组
        while 1:
            self.screenshot()
            self.O_SS_TEAM_NAME.keyword = teamName
            if self.ocr_appear_click(self.O_SS_TEAM_NAME):
                break
        logger.info(f'Select team {teamName}')
        # 切换御魂
        cnt_click: int = 0
        self.O_SS_TEAM_NAME.keyword = teamName
        while 1:
            self.screenshot()
            if cnt_click >= 4:
                break
            if self.appear_then_click(self.I_SOU_SWITCH_SURE, interval=0.8):
                continue
            if self.ocr_appear_click_by_rule(self.O_SS_TEAM_NAME, self.I_SOU_CLICK_PRESENT, interval=1.5):
                cnt_click += 1
                continue
        logger.info(f'Switch soul_one group {groupName} team {teamName}')

    def ocr_appear_click_by_rule(self,
                                 target: RuleOcr,
                                 action: Union[RuleClick, RuleLongClick] = None,
                                 interval: float = None,
                                 duration: float = None) -> bool:
        """
        ocr识别目标，如果目标存在，则触发动作
        :param target:
        :param action:
        :param interval:
        :param duration:
        :return:
        """
        appear = self.ocr_appear(target, interval)

        if not appear:
            return False

        x1, y1, w1, h1 = target.area
        x, y = action.coord()

        self.device.click(x=x, y=y1, control_name=target.name)
        return True


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    s = SwitchSoul(c, d)

    s.click_preset()
    # s.switch_soul_one(4, 1)
    # s.switch_soul_by_name('契灵', '茨球')
    s.switch_soul_by_name('默认分组', '队伍5')
