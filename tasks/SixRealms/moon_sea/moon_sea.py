import time
import json
import cv2
import numpy as np
from pathlib import Path

from module.logger import logger

from cached_property import cached_property
from datetime import datetime, timedelta

from tasks.SixRealms.moon_sea.map import MoonSeaMap
from tasks.SixRealms.moon_sea.l101 import MoonSeaL101
from tasks.SixRealms.moon_sea.l102 import MoonSeaL102
from tasks.SixRealms.moon_sea.l103 import MoonSeaL103
from tasks.SixRealms.moon_sea.l104 import MoonSeaL104
from tasks.SixRealms.moon_sea.l105 import MoonSeaL105
from tasks.SixRealms.common import MoonSeaType
from module.exception import GameStuckError
from module.atom.ocr import RuleOcr
from tasks.GameUi import six_reward


class MoonSeaRoundAbandoned(Exception):
    pass


class MoonSeaProgressGuard:
    def __init__(self, now):
        self.changed_at = now
        self.sampled_at = now - 3
        self.previous = None

    def observe(self, image, now, battle=False):
        if now - self.sampled_at < 3:
            return
        self.sampled_at = now
        sample = cv2.resize(image, (64, 36)).astype(np.int16)
        if self.previous is None or np.mean(np.abs(sample - self.previous)) > 4:
            self.changed_at = now
            self.previous = sample
        if now - self.changed_at >= (300 if battle else 120):
            raise GameStuckError('六道画面长期无变化，触发游戏重启恢复')


class MoonSea(MoonSeaMap, MoonSeaL101, MoonSeaL102, MoonSeaL103, MoonSeaL104, MoonSeaL105):

    def ui_reward_appear_click(self, screenshot=False):
        if screenshot:
            self.screenshot()
        if super().ui_reward_appear_click():
            return True
        box = (350, 60, 580, 180)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_reward_title')
        rows = reader.detect_and_ocr(self.device.image)
        if not any(row.ocr_text.replace(' ', '') == '获得奖励' for row in rows):
            return False
        x = six_reward.SIX_OVERLAY_SAFE_X if six_reward.use_six_chat_recovery(self) else 640
        self.device.click(x, 680, control_name='six_realms_verified_reward_continue')
        return True

    def screenshot(self):
        if getattr(self, '_boss_wait_active', False):
            self.device.detect_record.add('BATTLE_STATUS_S')
        image = super().screenshot()
        if six_reward.use_six_chat_recovery(self):
            while six_reward.dismiss_six_chat(self):
                time.sleep(0.35)
                image = super().screenshot()
        guard = self.__dict__.get('_progress_guard')
        if guard is not None:
            guard.observe(self.device.image, time.monotonic(),
                          battle=getattr(self, '_boss_wait_active', False))
        round_deadline = self.__dict__.get('_round_deadline')
        if round_deadline is not None and time.monotonic() >= round_deadline:
            raise GameStuckError('六道单轮超过20分钟，保留完成记录并触发恢复')
        startup_deadline = self.__dict__.get('_startup_deadline')
        if (startup_deadline is not None and not getattr(self, '_boss_wait_active', False)
                and time.monotonic() >= startup_deadline):
            raise GameStuckError('六道入口恢复超过180秒，触发恢复')
        if (not getattr(self, '_abandoning_round', False) and hasattr(self.device, 'image')
                and time.monotonic() >= getattr(self, '_defeat_check_at', 0)):
            self._defeat_check_at = time.monotonic() + 3
            self.retry_defeated_battle()
        return image

    def retry_defeated_battle(self):
        box = (350, 230, 580, 280)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_defeat_retry')
        rows = reader.detect_and_ocr(self.device.image)
        text = ''.join(row.ocr_text for row in rows).replace(' ', '')
        if '战斗失败' not in text or '退出当前战斗' not in text:
            return False
        buttons = [row for row in rows if row.ocr_text.strip() in ('放弃前行', '放弃')]
        if len(buttons) != 1:
            return False
        points = buttons[0].box
        center_x = box[0] + sum(point[0] for point in points) / len(points)
        center_y = box[1] + sum(point[1] for point in points) / len(points)
        if not (640 <= center_x <= 920 and 350 <= center_y <= 490):
            return False
        logger.warning('Moon Sea battle defeated; abandon and start a fresh round; not completed')
        self.device.click(int(center_x), int(center_y), control_name='six_realms_defeat_abandon')
        raise MoonSeaRoundAbandoned

    def return_after_abandon(self):
        self._abandoning_round = True
        self._retry_needs_encounter = False
        self.device.stuck_record_clear()
        self.device.click_record_clear()
        deadline = time.monotonic() + 30
        try:
            while time.monotonic() < deadline:
                self.screenshot()
                if self.appear(self.I_MSTART):
                    logger.info('Moon Sea abandoned round returned; starting a fresh round')
                    return
                if self.config.config_name == 'oas1':
                    from tasks.GameUi.six_reward import dismiss_six_reward
                    if dismiss_six_reward(self, reader_type=RuleOcr):
                        time.sleep(0.5)
                        continue
                if self.ui_reward_appear_click():
                    continue
                if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                    continue
                if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                    continue
                if self.appear(self.I_BOSS_SHARE):
                    self.click(self.I_BOSS_SHUTU, interval=2)
        finally:
            self._abandoning_round = False
        raise GameStuckError('六道放弃后30秒内未返回开局页，未计完成')

    def cancel_leave_prompt(self):
        box = (350, 230, 580, 280)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_leave_prompt')
        rows = reader.detect_and_ocr(self.device.image)
        text = ''.join(row.ocr_text for row in rows).replace(' ', '')
        if '暂时离开' in text and '放弃试炼' in text:
            self.device.click(1000, 500, control_name='six_realms_dismiss_leave_menu')
            return True
        if '是否离开月之海' not in text:
            return False
        buttons = [row for row in rows if row.ocr_text.strip() == '取消']
        if len(buttons) != 1:
            return False
        points = buttons[0].box
        center_x = box[0] + sum(point[0] for point in points) / len(points)
        center_y = box[1] + sum(point[1] for point in points) / len(points)
        if not (380 <= center_x <= 640 and 350 <= center_y <= 490):
            return False
        self.device.click(int(center_x), int(center_y), control_name='six_realms_cancel_leave')
        return True

    def on_moon_map(self):
        return self._moon_map_title_visible()

    def in_active_battle(self):
        box = (850, 560, 430, 160)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_active_battle')
        text = ''.join(row.ocr_text for row in reader.detect_and_ocr(self.device.image))
        return '普攻' in text and '妖术' in text

    def resume_active_battle(self):
        deadline = time.monotonic() + 300
        logger.info('Resume active Moon Sea battle without navigation')
        self._boss_wait_active = True
        try:
            while time.monotonic() < deadline:
                self.screenshot()
                if self.in_active_battle():
                    continue
                if self.resume_island_encounter():
                    return
                if self.appear(self.I_SKILL_REFRESH):
                    self.select_skill(refresh=True)
                    return
                if self.ui_reward_appear_click():
                    continue
                if self.on_moon_map() or self.appear(self.I_BOSS_SHARE):
                    return
                if self.appear_then_click(self.I_COIN, action=self.C_UI_REWARD, interval=1):
                    continue
            raise GameStuckError('六道战斗接管超过300秒，未确认结算')
        finally:
            self._boss_wait_active = False
            self.device.detect_record.discard('BATTLE_STATUS_S')

    @cached_property
    def island_func(self) -> dict:
        return {
            MoonSeaType.island101: self.run_l101(),
            MoonSeaType.island102: self.run_l102(),
            MoonSeaType.island103: self.run_103(),
            MoonSeaType.island104: self.run_l104(),
            MoonSeaType.island105: self.run_l105(),
        }

    @property
    def _conf(self):
        return self.config.model.six_realms.six_realms_gate

    def _run_moon_sea(self):
        # 在六道界面
        limit_time = self._conf.limit_time
        max_cont = self._conf.limit_count
        max_time: timedelta = timedelta(
            hours=limit_time.hour,
            minutes=limit_time.minute,
            seconds=limit_time.second
        )
        progress_path = Path('log/six_realms') / f'{self.config.config_name}.json'
        run_key = str(self.config.model.six_realms.scheduler.next_run)
        progress = json.loads(progress_path.read_text(encoding='utf-8')) if progress_path.exists() else {}
        if progress.get('retry_at') == run_key:
            run_key = progress['run_key']
        cnt = int(progress.get('completed', 0)) if progress.get('run_key') == run_key else 0
        while 1:
            if cnt >= max_cont:
                logger.info('Run out of count, exit')
                break
            if datetime.now() - self.start_time >= max_time:
                logger.info('Run out of time, exit')
                break
            self.one()
            cnt += 1
            progress_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = progress_path.with_suffix('.tmp')
            temporary_path.write_text(json.dumps({'run_key': run_key, 'completed': cnt,
                                                  'retry_at': str(self.config.model.six_realms.scheduler.next_run)},
                                                 ensure_ascii=False), encoding='utf-8')
            temporary_path.replace(progress_path)
            logger.info(f'Moon Sea round completed and returned: {cnt}')
        logger.info('Exit Moon Sea')


    def one(self):
        self._round_deadline = time.monotonic() + 1200
        try:
            return MoonSea._run_round_with_retry(self)
        finally:
            self.__dict__.pop('_round_deadline', None)

    def _run_round_with_retry(self):
        while True:
            try:
                return self._one()
            except MoonSeaRoundAbandoned:
                self.return_after_abandon()

    def _one(self):
        self._defeat_retries = 0
        self.cnt_skill101 = 1
        if self._start():
            return
        while 1:
            self.screenshot()
            if self.is_l103_box():
                self.leave_l103_box()
                continue
            if not self.in_main():
                if self.in_active_battle():
                    self.resume_active_battle()
                elif self.ui_reward_appear_click():
                    continue
                elif self.resume_island_encounter():
                    continue
                continue
            isl_type, isl_num, isl_roi = self.decide()
            if isl_num == 1 and isl_type != MoonSeaType.island106:
                # 如果前一个，召唤一次宁息
                if self.cnt_skill101 >= 5:
                    # 如果柔风满级就不召唤
                    pass
                elif self.appear(self.I_M_STORE):
                    # 如果没有三百块就不能召唤
                    logger.info('There have no money to active store at the last island')
                    pass
                else:
                    self.activate_store()
                    self.wait_animate_stable(self.C_MAIN_ANIMATE_KEEP, timeout=3)
                    isl_type, isl_num, isl_roi = self.decide()
                    # 文字检测不一定发现到宁息
                    if isl_type != MoonSeaType.island101:
                        logger.warning('OCR not found island101')
                        logger.warning('Try to entry the island in the right randomly order')
                        self.entry_island_random()

            # 如果是boss
            if isl_type == MoonSeaType.island106:
                self.boss_team_lock()
                if self.boss_battle():
                    break
                else:
                    continue

            self.enter_island(isl_type=isl_type, isl_roi=isl_roi)
            isl_type = self.island_name()
            if isl_type == MoonSeaType.island100:
                continue
            match isl_type:
                case MoonSeaType.island101: self.run_l101()
                case MoonSeaType.island102: self.run_l102()
                case MoonSeaType.island103: self.run_103()
                case MoonSeaType.island104: self.run_l104()
                case MoonSeaType.island105: self.run_l105()
            self.wait_animate_stable(self.C_MAIN_ANIMATE_KEEP, timeout=3)
            continue

    def _continue(self):
        logger.warning('Moon Sea Continue')
        while 1:
            self.screenshot()
            if self.ui_reward_appear_click():
                continue
            if self.appear(self.I_BOSS_SHARE):
                logger.info('Resume completed Moon Sea settlement')
                self.return_from_settlement()
                return True
            if self.in_main():
                return False
            if self.resume_island_encounter():
                return False
            if self.appear_then_click(self.I_BOSS_GET_EXP, interval=1):
                continue
            if self.appear_then_click(self.I_UI_CANCEL, interval=1):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                continue
            if self.appear(self.I_SELECT_SHIKIGAMI_AND_CONFIRM):
                self.select_shikigami_and_confirm()
                continue
            if self.appear_then_click(self.I_MCONINUE, interval=1):
                continue

    def resume_island_encounter(self):
        if self.appear(self.I_SKILL_REFRESH):
            self.select_skill(refresh=True)
            return True
        box = (0, 0, 450, 125)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_resume_island')
        island_titles = ('战之屿', '战之岛', '星之屿', '星之岛', '混沌之屿',
                         '混沌之岛', '混池之屿', '混之屿', '神秘之屿', '神秘之岛',
                         '宁息之屿', '宁息之岛', '鏖战之屿', '鏖战之岛')
        titles = {''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(self.device.image)}
        recognized = titles.intersection(island_titles)
        if len(recognized) != 1:
            return False
        text = recognized.pop()
        if '战之屿' in text or '战之岛' in text:
            self.run_l104()
        elif '星之屿' in text or '星之岛' in text:
            self.run_l105()
        elif '混' in text and ('之屿' in text or '之岛' in text):
            self.run_103()
        elif '神秘' in text:
            self.run_l102()
        elif '宁息' in text:
            self.run_l101()
        else:
            return False
        return True

    def on_trial_selection(self):
        box = (350, 0, 600, 100)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_trial_selection')
        text = ''.join(row.ocr_text for row in reader.detect_and_ocr(self.device.image))
        return '选择1名试炼式神' in text.replace(' ', '')

    def _start(self):
        logger.hr('Moon Sea', 1)
        while 1:
            self.screenshot()
            if self.appear(self.I_BOSS_SHARE):
                self.return_from_settlement()
                return True
            if self.in_active_battle():
                self.resume_active_battle()
                continue
            if self.appear(self.I_BOSS_FIRE):
                self.boss_team_lock()
                return self.boss_battle()
            if self.cancel_leave_prompt():
                continue
            if self.cancel_store_purchase_prompt():
                continue
            if self.on_trial_selection():
                self.appear_then_click(self.I_MSTART_CONFIRM, interval=2)
                continue
            if self.appear(self.I_MFIRST_SKILL):
                self.appear_then_click(self.I_MFIRST_SKILL, interval=1)
                continue
            if self.appear(self.I_STORE_EXIT):
                self.run_l101()
                return False
            if self.appear(self.I_MCONINUE):
                return self._continue()
            if self.appear(self.I_MSTART):
                break
            if self.on_moon_map():
                return False
            if self.resume_island_encounter():
                return False
            if self.appear_then_click(self.I_MENTER, interval=1):
                continue
        logger.info("Ensure select ShouZu")
        while 1:
            self.screenshot()
            if self.appear(self.I_MSHOUZU):
                break
            if self.appear_then_click(self.I_MSHUTEN, interval=3):
                continue
            if self.appear_then_click(self.I_MSHOUZU_SELECT, interval=1):
                continue
        logger.info("Ensure selected ShouZu")
        while 1:
            self.screenshot()
            if self.appear(self.I_PREPARE_BATTLE):
                break
            if self.appear_then_click(self.I_MSTART_UNCHECK, interval=0.6):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                continue
            if self.appear_then_click(self.I_MSKIP, interval=1.5):
                continue
            if self.appear_then_click(self.I_MSTART, interval=3):
                continue
            if self.appear_then_click(self.I_MSTART_CONFIRM, interval=3):
                continue
            if self.appear_then_click(self.I_MSTART_CONFIRM2, interval=3):
                continue
            if self.appear_then_click(self.I_MCONINUE, interval=3):
                continue
        # Hook: select one shikigami and confirm before starting
        if self.appear(self.I_SELECT_SHIKIGAMI_AND_CONFIRM):
            self.select_shikigami_and_confirm()

        logger.info("Start Roguelike")
        while 1:
            self.screenshot()
            if self.appear(self.I_M_STORE):
                break
            if self.appear_then_click(self.I_MFIRST_SKILL, interval=1):
                continue
        # 选中第一个柔风
        logger.info("Select first skill")

    def island_name(self) -> MoonSeaType:
        deadline = time.monotonic() + 15
        while 1:
            self.screenshot()
            text = self.O_ISLAND_NAME.ocr(self.device.image)
            if '月之海' in text or '月心海' in text:
                logger.warning('Island entry returned to Moon Sea map; select again')
                return MoonSeaType.island100
            if '星' in text:
                return MoonSeaType.island105
            if '战' in text:
                return MoonSeaType.island104
            if '混' in text:
                return MoonSeaType.island103
            if '神秘' in text:
                return MoonSeaType.island102
            if '宁息' in text:
                return MoonSeaType.island101
            if self.on_moon_map():
                logger.warning('Island entry is still on Moon Sea map; select again')
                return MoonSeaType.island100
            if time.monotonic() >= deadline:
                raise GameStuckError('六道岛屿名称15秒内未确认，保留当前进度')

    def boss_team_lock(self):
        while 1:
            self.screenshot()
            if self.appear(self.I_BOSS_TEAM_LOCK):
                break
            if self.appear_then_click(self.I_BOSS_TEAM_UNLOCK, interval=2):
                logger.info('Click lock Boss Team')
                continue

    def boss_battle(self) -> bool:
        self._boss_wait_active = True
        try:
            return self._boss_battle()
        finally:
            self._boss_wait_active = False
            self.device.detect_record.discard('BATTLE_STATUS_S')

    def _boss_battle(self) -> bool:
        logger.hr('Boss Battle')
        self.ui_click_until_disappear(self.I_BOSS_FIRE, interval=1)
        self.device.stuck_record_clear()
        self.device.stuck_record_add('BATTLE_STATUS_S')
        deadline = time.monotonic() + 300
        while 1:
            if time.monotonic() >= deadline:
                raise GameStuckError('六道 Boss 战斗或结算超过300秒，未确认完成')
            self.screenshot()
            if self.appear(self.I_BOSS_SHARE):
                break
            if getattr(self, '_retry_needs_encounter', False) and self.appear(self.I_BOSS_FIRE):
                logger.info('Resume Boss challenge after defeat without abandoning Moon Sea')
                self.boss_team_lock()
                self.ui_click_until_disappear(self.I_BOSS_FIRE, interval=1)
                self._retry_needs_encounter = False
                self.device.stuck_record_clear()
                self.device.stuck_record_add('BATTLE_STATUS_S')
                deadline = time.monotonic() + 300
                continue
            if self.appear(self.I_BOSS_BATTLE_GIVEUP):
                # 打boss失败了
                logger.warning('Boss battle give up')
                self.ui_click_until_disappear(self.I_BOSS_BATTLE_GIVEUP, interval=1)
                continue

            if self.appear(self.I_BOSS_USE_DOUBLE, interval=1):
                # 双倍奖励
                logger.info('Double reward')
                self.ui_get_reward(self.I_BOSS_USE_DOUBLE)
            if self.ui_reward_appear_click():
                continue
            if self.appear_then_click(self.I_BOSS_GET_EXP, interval=1):
                logger.info('Get EXP')
                continue
            if self.appear_then_click(self.I_UI_CANCEL, interval=1):
                # 取消购买 万相赐福
                continue
            if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                continue
            if self.appear_then_click(self.I_BOSS_SKIP, interval=1):
                # 第二个boss
                self.device.stuck_record_clear()
                self.device.stuck_record_add('BATTLE_STATUS_S')
                continue
        logger.info('Boss battle end')
        self.return_from_settlement()
        logger.info('Moon Sea settlement verified and returned')
        return True

    def return_from_settlement(self):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_MSTART):
                return
            if self.ui_reward_appear_click():
                continue
            if self.appear_then_click(self.I_BOSS_GET_EXP, interval=1):
                continue
            if self.appear(self.I_BOSS_SHARE):
                if six_reward.use_six_chat_recovery(self):
                    self.device.click(six_reward.SIX_OVERLAY_SAFE_X, 650,
                                      control_name='six_realms_settlement_safe_back')
                    time.sleep(1)
                else:
                    self.click(self.I_BOSS_SHUTU, interval=2)
        raise GameStuckError('六道结算返回未确认，不能计为完成')

    def select_shikigami_and_confirm(self):
        """Select shikigami and confirm to start battle."""
        while True:
            self.screenshot()
            if not self.appear(self.I_SELECT_SHIKIGAMI_AND_CONFIRM):
                break
            self.swipe(self.S_TEAM_SWIPE_UP)
            self.appear_then_click(self.I_MSTART_CONFIRM, interval=2)
            self.appear_then_click(self.I_COIN2, interval=2)


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = MoonSea(c, d)
    t.screenshot()

    t.one()
