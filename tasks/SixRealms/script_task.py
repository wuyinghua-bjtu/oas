# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from cached_property import cached_property
import importlib



from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_soul_zones, page_shikigami_records
from module.logger import logger
from module.atom.ocr import RuleOcr
from module.exception import TaskEnd, GameStuckError


from time import sleep
import time as clock
from datetime import time, datetime, timedelta

from tasks.Sougenbi.assets import SougenbiAssets
from tasks.Sougenbi.config import SougenbiConfig, SougenbiClass

from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_main, page_exploration, page_six_gates
from tasks.SixRealms.moon_sea import skills, map as moon_map, l101, l102, l103, l104, l105, moon_sea
from module.logger import logger


for dependency in (skills, moon_map, l101, l102, l103, l104, l105, moon_sea):
    importlib.reload(dependency)
MoonSea = moon_sea.MoonSea
logger.info('SixRealms island recovery loaded: center-label-and-encounter-title')
logger.info('SixRealms challenge routing loaded: boss-team-control-required')
logger.info('SixRealms modules reloaded: skill priority and boss wait protection')


class ScriptTask(GameUi, SwitchSoul, MoonSea):

    @property
    def _config(self):
        return self.config.model.six_realms

    def run(self):
        if self.config.config_name == 'oas1':
            from tasks.GameUi import six_reward
            importlib.reload(six_reward)
            logger.info('SixRealms startup recovery loaded: abandon-handoff-v1; %s', six_reward.SIX_REWARD_VERSION)
        self._progress_guard = moon_sea.MoonSeaProgressGuard(clock.monotonic())
        self._startup_deadline = clock.monotonic() + 180
        try:
            self.dismiss_pending_rewards()
            if self.in_active_battle():
                self.resume_active_battle()
            elif getattr(self, '_defeat_retries', 0):
                self.run_l104()
            elif self.resume_island_encounter():
                self.screenshot()
            resume_map = (self.on_moon_map() or self.appear(self.I_STORE_EXIT)
                          or self.on_trial_selection() or self.appear(self.I_MFIRST_SKILL)
                          or self.boss_challenge_visible() is True or self.appear(self.I_BOSS_SHARE)
                          or self.appear(self.I_MSTART) or self.appear(self.I_MCONINUE))
            if not resume_map and self._config.switch_soul_config.enable:
                self.ui_get_current_page()
                self.ui_goto(page_shikigami_records)
                self.run_switch_soul(self._config.switch_soul_config.switch_group_team)
            if not resume_map and self._config.switch_soul_config.enable_switch_by_name:
                self.ui_get_current_page()
                self.ui_goto(page_shikigami_records)
                self.run_switch_soul_by_name(self._config.switch_soul_config.group_name, self._config.switch_soul_config.team_name)
            if not resume_map:
                self.ui_get_current_page()
                if not self.appear(self.I_CHECK_SIX_GATES):
                    if not self.ui_goto(page_exploration):
                        raise GameStuckError('六道之门未返回探索页，保留当前进度')
                    self.enter_six_gates_by_label()
        except moon_sea.MoonSeaRoundAbandoned:
            # The screenshot hook can abandon during startup navigation, before
            # the round loop owns the result. Close it before entering the batch.
            self.__dict__.pop('_lucky_box_pending', None)
            logger.info('SixRealms startup caught abandoned round: abandon-handoff-v1')
            self.return_after_abandon()

        self.__dict__.pop('_startup_deadline', None)
        self.run_moon_sea()

        # 退出六道
        deadline = clock.monotonic() + 30
        while 1:
            if clock.monotonic() >= deadline:
                raise GameStuckError('六道退出超过30秒，触发恢复')
            self.screenshot()
            if self.appear(self.I_CHECK_EXPLORATION) or self.appear(self.I_CHECK_MAIN):
                break
            if self.appear_then_click(self.I_BACK_EXIT, interval=2):
                continue

        self.set_next_run('SixRealms', success=True, finish=True)
        raise TaskEnd

    def dismiss_pending_rewards(self):
        for attempt in range(10):
            self.screenshot()
            if self.cancel_leave_prompt():
                sleep(0.5)
                continue
            if self.cancel_store_purchase_prompt():
                sleep(0.5)
                continue
            if not self.ui_reward_appear_click():
                return
            sleep(0.5)
        raise GameStuckError('六道奖励弹窗连续十次未消失，保留现场')

    def enter_six_gates_by_label(self):
        box = (46, 480, 1234, 240)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_entry_label')
        for attempt in range(3):
            self.screenshot()
            if self.appear(self.I_CHECK_SIX_GATES):
                return
            if not self.appear(self.I_CHECK_EXPLORATION):
                break
            labels = [row for row in reader.detect_and_ocr(self.device.image)
                      if ''.join(row.ocr_text.split()).count('六道之门') == 1]
            if len(labels) != 1:
                break
            points = labels[0].box
            text = ''.join(labels[0].ocr_text.split())
            left = min(point[0] for point in points)
            right = max(point[0] for point in points)
            label_position = text.index('六道之门') + len('六道之门') / 2
            center_x = box[0] + left + (right - left) * label_position / len(text)
            center_y = box[1] + sum(point[1] for point in points) / len(points)
            if not (46 <= center_x < 1280 and 620 <= center_y < 720):
                break
            self.device.click(int(center_x), int(center_y), control_name='six_realms_entry_label')
            sleep(2)
            deadline = clock.monotonic() + 30
            source_frames = 0
            while clock.monotonic() < deadline:
                self.screenshot()
                if self.appear(self.I_CHECK_SIX_GATES):
                    return
                title_box = (50, 0, 300, 90)
                title_reader = RuleOcr(roi=title_box, area=title_box, mode='Full', method='Default',
                                       keyword='', name='six_realms_entry_title')
                if any(''.join(row.ocr_text.split()) == '六道之门'
                       for row in title_reader.detect_and_ocr(self.device.image)):
                    logger.info('SixRealms entry confirmed by title after transition')
                    return
                # A stale map frame often precedes the loading illustration.
                # One frame must not end the wait or trigger a second tap.
                source_frames = source_frames + 1 if self.appear(self.I_CHECK_EXPLORATION) else 0
                if source_frames >= 3:
                    break
                sleep(0.5)
            else:
                # The destination is unknown. Do not start a fresh click budget.
                break
        self.screenshot()
        if not self.appear(self.I_CHECK_SIX_GATES):
            raise GameStuckError('六道之门入口未确认，不能开始月之海流程')

    def run_moon_sea(self):
        self._run_moon_sea()
        self.ui_click(self.I_BACK_EXIT, self.I_CHECK_SIX_GATES)






if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device
    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    t.screenshot()

    t.run()
