import time
import re

from cached_property import cached_property

from module.logger import logger
from module.base.timer import Timer
from module.atom.ocr import RuleOcr
from module.exception import GameStuckError
from tasks.base_task import BaseTask
from tasks.SixRealms.assets import SixRealmsAssets


class MoonSeaSkills(BaseTask, SixRealmsAssets):

    cnt_skill101 = 0

    def _moon_map_title_visible(self) -> bool:
        """Recognize the Moon Sea map by its title when optional buttons are hidden."""
        image = getattr(self.device, 'image', None)
        if image is None:
            return False
        if image is getattr(self, '_moon_map_ocr_image', None):
            return getattr(self, '_moon_map_ocr_visible', False)
        self._moon_map_ocr_image = image
        if self.appear(self.I_MSTART) or self.appear(self.I_MCONINUE):
            self._moon_map_ocr_visible = False
            return False
        box = (50, 0, 300, 90)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_map_title')
        self._moon_map_ocr_visible = any(
            '月之海' in row.ocr_text for row in reader.detect_and_ocr(image))
        return self._moon_map_ocr_visible

    def in_main(self, screenshot: bool = False):
        if screenshot:
            self.screenshot()
        if self.appear(self.I_MSTART) or self.appear(self.I_MCONINUE):
            return False
        if self.appear(self.I_M_STORE):
            return True
        if self.appear(self.I_M_STORE_ACTIVITY):
            return True
        if self.boss_challenge_visible() is True:
            return True
        if self._moon_map_title_visible():
            return True
        return False

    def boss_challenge_visible(self):
        # Ordinary island challenges can also match I_BOSS_FIRE.
        return bool(self.appear(self.I_BOSS_FIRE) and (
            self.appear(self.I_BOSS_TEAM_LOCK) or self.appear(self.I_BOSS_TEAM_UNLOCK)))

    def battle_lock_team(self):
        if not self.ui_click(self.I_BATTLE_TEAM_UNLOCK, self.I_BATTLE_TEAM_LOCK, timeout=12):
            raise GameStuckError('六道岛屿阵容锁未确认，保留进度')

    def island_battle(self):
        previous_guard = getattr(self, '_boss_wait_active', False)
        self._boss_wait_active = True
        try:
            return self._island_battle()
        finally:
            self._boss_wait_active = previous_guard
            self.device.detect_record.discard('BATTLE_STATUS_S')

    def _island_battle(self):
        # 小怪战斗
        self.screenshot()
        while 1:
            self.screenshot()
            if getattr(self, '_retry_needs_encounter', False):
                self._retry_needs_encounter = False
                if self.resume_island_encounter():
                    return
            if self.appear(self.I_SKILL_REFRESH):
                break
            if self.appear(self.I_COIN):
                break
            if self.appear(self.I_SELECT_SHIKIGAMI_AND_CONFIRM):
                self.select_shikigami_and_confirm()
                continue
            if self.appear_then_click(self.I_NPC_FIRE, interval=1):
                self.device.stuck_record_clear()
                self.device.stuck_record_add('BATTLE_STATUS_S')
                continue
        self.device.stuck_record_clear()

    @cached_property
    def selects_button(self):
        return [
            self.I_SELECT_0,
            self.I_SELECT_1,
            self.I_SELECT_2,
            self.I_SELECT_3,
        ]

    def _select_skill(self) -> int:
        self.screenshot()
        self.wait_until_stable(self.I_SELECT_3)
        self.selected_priority_skill = None
        box = (100, 320, 1100, 65)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_skill_priority')
        rows = reader.detect_and_ocr(self.device.image)
        priorities = ('洞察之力', '妖力化身', '细雨化屏', '六道暴虐')
        if self.cnt_skill101 < 5:
            priorities = ('柔风',) + priorities
        for name in priorities:
            matches = []
            for row in rows:
                text = re.sub(r'[\s·・：:]', '', row.ocr_text)
                if text in ('六道最店', '六道暴堂', '六道最虐'):
                    text = '六道暴虐'
                if name not in text:
                    continue
                center = box[0] + sum(point[0] for point in row.box) / len(row.box)
                matches.append(0 if center < 360 else 1 if center < 640
                               else 2 if center < 960 else 3)
            if matches:
                select = min(matches)
                self.selected_priority_skill = name
                logger.info(f'Select priority skill {name}, card {select}')
                return select
            if name == '柔风' and self.appear(self.I_SKILL101):
                center, unused_y = self.I_SKILL101.front_center()
                select = 0 if center < 360 else 1 if center < 640 else 2 if center < 960 else 3
                self.selected_priority_skill = name
                return select
        select = 3  # 从0开始计数
        button = None
        if button is None and self.appear(self.I_SKILL105):
            self.selected_priority_skill = '洞察之力'
            button = self.I_SKILL105
        elif button is None and self.cnt_skill101 < 5 and self.appear(self.I_SKILL101):
            self.selected_priority_skill = '柔风'
            button = self.I_SKILL101
        # elif button is None and self.appear(self.I_SKILL102):
        #     button = self.I_SKILL102
        # elif button is None and self.appear(self.I_SKILL103):
        #     button = self.I_SKILL103
        # elif button is None and self.appear(self.I_SKILL104):
        #     button = self.I_SKILL104
        if button is not None:
            x, y = button.front_center()
            if x < 360:
                select = 0
            elif 360 <= x < 640:
                select = 1
            elif 640 <= x < 960:
                select = 2
            else:
                select = 3
        logger.info(f'Select {select}')
        return select

    def select_skill(self, refresh: bool = False):
        def check_coin_skill() -> bool:
            coin = self.O_COIN_NUM.ocr(self.device.image)
            return False if coin < 50 else True

        def check_refresh() -> bool:
            # 检测是否有钱刷新技能
            text = self.O_SKILL_REFRESH.ocr(self.device.image)
            matches = re.search(f"剩\d+次", text)
            if matches:
                refresh_time = int(matches.group()[1])
                logger.info(f'Refresh time: {refresh_time}')
                if refresh_time <= 0:
                    logger.warning('Refresh time is 0')
                    return False
                else:
                    return True
            return False
        # 战斗结束后选技能
        logger.info('Start select skill')
        refresh_attempts = 0
        last_progress = time.monotonic()

        while 1:
            self.screenshot()
            if self.in_main():
                break

            progressed = False
            if self.appear(self.I_UI_CONFIRM):
                self.ui_click_until_disappear(self.I_UI_CONFIRM)
                progressed = True

            if self.appear(self.I_SKILL_REFRESH) and self.appear(self.I_SELECT_3) and not self.appear(self.I_COIN2):
                progressed = True
                select = self._select_skill()
                needs_refresh = (self.selected_priority_skill != '柔风'
                                 if self.cnt_skill101 < 5
                                 else self.selected_priority_skill is None)
                if (refresh and needs_refresh
                        and refresh_attempts < 3 and check_coin_skill() and check_refresh()):
                    logger.info('Refresh skill')
                    if not self.appear_then_click(self.I_SKILL_REFRESH):
                        refresh_attempts += 1
                        continue
                    refresh_attempts += 1
                    self.wait_until_stable(self.I_UI_CONFIRM, timeout=Timer(2))
                    self.appear_then_click(self.I_UI_CONFIRM)
                    self.wait_animate_stable(self.C_MAIN_ANIMATE_KEEP, timeout=1)
                    continue
                if self.appear_then_click(self.selects_button[select]):
                    logger.info(f'Selected skill {self.selected_priority_skill or "unrecognized fallback"}, card {select}')
                    refresh_attempts = 0
                    if self.selected_priority_skill == '柔风':
                        self.cnt_skill101 = min(5, self.cnt_skill101 + 1)
                        logger.info(f'Skill 101 level: {self.cnt_skill101}')
                    self.wait_animate_stable(self.C_MAIN_ANIMATE_KEEP, timeout=2)
                    continue
            if self.appear_then_click(self.I_COIN, action=self.C_UI_REWARD, interval=1.5):
                progressed = True
                continue

            if progressed:
                last_progress = time.monotonic()
            elif time.monotonic() - last_progress >= 60:
                raise GameStuckError('六道选技能后60秒无进展，退出当前流程')


