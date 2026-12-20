"""Solo exploration, stopping on the verified event drop quota."""
import json
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from module.exception import GameStuckError, ScriptEnd, TaskEnd
from module.logger import logger
from module.server.worker_pause import (ObservationInterrupted, active_time, checkpoint,
                                        observation_input, require_generation)
from tasks.EyeAwakening.progress import MAP_EYE, ProgressUncertain
from tasks.EyeAwakening.script_task import NICK, ScriptTask as EyeAwakeningTask
from tasks.EyeExploration.progress import read_reward_quota, read_drop_popup_quota
from tasks.Exploration.base import Scene
from tasks.Exploration.solo import ScriptTask as ExplorationTask
from tasks.Component.SwitchAccount.switch_account import SwitchAccount
from tasks.GameUi.page import page_exploration, page_main
from tasks.GotoMain.script_task import ScriptTask as GotoMainTask
from module.atom.ocr import RuleOcr
from module.atom.click import RuleClick

REWARD_CONTINUE = RuleClick(roi_front=(620, 520, 40, 30), roi_back=(620, 520, 40, 30),
                            name='eye_reward_continue')


def save_progress(path, state):
    state['updated_at'] = datetime.now().isoformat(timespec='seconds')
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf8')
    for attempt in range(6):
        try:
            temporary.replace(path)
            return
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in (5, 32, 33) or attempt == 5:
                raise
            time.sleep(.2 * (attempt + 1))


class ScriptTask(ExplorationTask):
    def __init__(self, config, device):
        super().__init__(config, device)
        # BaseExploration mutates exploration settings. Keep all temporary
        # changes in an isolated model and preserve the real configuration.
        self.original_config = config
        isolated = object.__new__(type(config))
        isolated.__dict__.update(config.__dict__)
        isolated.model = config.model.model_copy(deep=True)
        self.config = isolated
        opts = config.model.eye_exploration.options
        self.config.model.exploration.exploration_config.exploration_level = opts.exploration_level
        self.explore_init = False
        self.minions_cnt = 0
        self.progress_current = None
        self.stop_reason = None
        self.state = None
        self.entry = None
        self.save_state = None

    def map_visible(self):
        return MAP_EYE.match(self.device.image) and self.appear(self.I_EXPLORATION_GOTO_AWAKE_ZONE)

    def screenshot(self):
        super().screenshot()
        if time.monotonic() - getattr(self, '_audio_checked_at', 0) < 3:
            return
        self._audio_checked_at = time.monotonic()
        box = (400, 170, 480, 350)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='eye_optional_audio')
        rows = reader.detect_and_ocr(self.device.image)
        text = ''.join(row.ocr_text for row in rows)
        cancel = [row for row in rows if row.ocr_text.strip() == '取消']
        if '式神音频' in text and '后台下载' in text and len(cancel) == 1:
            points = cancel[0].box
            self.device.click(int(box[0] + points[:, 0].mean()),
                              int(box[1] + points[:, 1].mean()),
                              control_name='EYE_OPTIONAL_AUDIO_CANCEL')
            time.sleep(.5)
            super().screenshot()

    def ui_page_appear(self, page, skip_first_screenshot=True, interval=None):
        if page is page_exploration:
            self.maybe_screenshot(skip_first_screenshot)
            if self.map_visible():
                return True
        return super().ui_page_appear(page, skip_first_screenshot, interval)

    def get_current_scene(self, reuse_screenshot=True):
        if not reuse_screenshot:
            self.screenshot()
        if self.map_visible() and not self.appear(self.I_E_SETTINGS_BUTTON):
            return Scene.WORLD
        return super().get_current_scene(reuse_screenshot=True)

    def battle_settlement_requires_confirmation(self):
        return True

    def finish_battle_settlement(self, win, timeout=60):
        if not win:
            raise GameStuckError('探索战斗失败，保留结算现场')
        deadline = active_time() + timeout
        previous = None
        verified = None
        previous_generation = None
        while True:
            generation = checkpoint()
            if generation != previous_generation:
                previous = None
                previous_generation = generation
            try:
                with observation_input(generation):
                    self.screenshot()
                expired = active_time() >= deadline
                require_generation(generation)
            except ObservationInterrupted:
                continue
            if expired:
                break
            try:
                current = read_drop_popup_quota(self.device.image)
            except ProgressUncertain:
                current = None
            if current is None and (self.appear(self.I_REWARD) or self.appear(self.I_REWARD_GOLD)):
                try:
                    current = read_reward_quota(self.device.image)
                except ProgressUncertain:
                    current = None
            try:
                with observation_input(generation):
                    if current is not None and previous == current:
                        if self.progress_current is not None and current[0] < self.progress_current:
                            raise GameStuckError('裂变之眼结算进度倒退')
                        verified = current[0]
                        self.progress_current = verified
                        self.entry['observed_reward_progress'] = verified
                        self.save_state()
                        self.click(REWARD_CONTINUE, interval=1.5)
                    elif current is None:
                        if self.appear(self.I_WIN) or self.appear(self.I_DE_WIN):
                            self.click(self.C_WIN_1, interval=1)
                        elif self.get_current_scene() == Scene.MAIN:
                            require_generation(generation)
                            if verified is None:
                                raise GameStuckError('战斗已返回探索，但未确认结算掉落进度')
                            return True
                previous = current
            except ObservationInterrupted:
                continue
            time.sleep(.3)
        raise GameStuckError('探索结算未能确认掉落进度和返回章节')

    def check_exit(self):
        self.screenshot()
        if self.map_visible():
            progress = EyeAwakeningTask.map_progress(self)
            if self.progress_current is not None and progress < self.progress_current:
                raise GameStuckError('探索地图掉落进度倒退')
            self.progress_current = progress
            self.entry.update(progress=progress, verified_at=datetime.now().isoformat(timespec='seconds'))
            self.save_state()
        elif self.appear(self.I_E_EXPLORATION_CLICK) and self.progress_current is not None:
            progress = self.progress_current
        else:
            raise GameStuckError('未确认探索地图或章节入口，不能判断是否继续')
        if progress == 50:
            self.stop_reason = '完成'
            return True
        if self.minions_cnt >= self.original_config.model.eye_exploration.options.max_battles:
            self.stop_reason = '战斗次数上限'
            return True
        if datetime.now() - self.start_time >= self.limit_time:
            self.stop_reason = '时间上限'
            return True
        if self.minions_cnt >= self._config.exploration_config.minions_cnt:
            self.stop_reason = '探索战斗次数上限'
            return True
        self.activate_realm_raid(self._config.scrolls, self._config.exploration_config,
                                 resume_task='EyeExploration', submit_scrolls=False)
        return False

    def set_next_run(self, task, finish=False, success=None, server=True, target=None):
        start_time = datetime.now().replace(microsecond=0) if finish else self.start_time
        self.original_config.task_delay(task, start_time=start_time, success=success,
                                        server=server, target=target)

    def quit_explore(self):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            self.screenshot()
            if self.map_visible():
                self.ui_current = page_exploration
                return
            if self.appear_then_click(self.I_BATTLE_REWARD, interval=1.5):
                continue
            if self.appear_then_click(self.I_E_EXIT_CONFIRM, interval=1):
                continue
            if self.appear(self.I_E_EXPLORATION_CLICK):
                if self.appear_then_click(self.I_UI_BACK_RED, interval=1.5):
                    continue
                if self.appear_then_click(self.I_UI_BACK_YELLOW, interval=1.5):
                    continue
            elif self.appear(self.I_E_SETTINGS_BUTTON) or self.appear(self.I_E_AUTO_ROTATE_ON) or self.appear(self.I_E_AUTO_ROTATE_OFF):
                self.appear_then_click(self.I_BACK_YOLLOW, interval=1.5)
            time.sleep(.3)
        raise GameStuckError('无法确认退出探索章节，保留现场')

    def fire(self, button):
        if datetime.now().date().isoformat() != self.state['date']:
            raise GameStuckError('跨日后停止，需重新确认当日掉落进度')
        self.entry['battle_pending'] = True
        self.save_state()
        won = super().fire(button)
        if not won:
            deadline = time.monotonic() + 45
            stable = 0
            while time.monotonic() < deadline:
                self.screenshot()
                scene = self.get_current_scene()
                if scene in (Scene.BATTLE_PREPARE, Scene.BATTLE_FIGHTING):
                    self.run_general_battle(self._config.general_battle_config)
                    self.minions_cnt += 1
                    won = True
                    break
                if self.appear(self.I_REWARD) or self.appear(self.I_REWARD_GOLD):
                    won = self.finish_battle_settlement(True)
                    self.minions_cnt += 1
                    break
                stable = stable + 1 if scene == Scene.MAIN else 0
                if stable >= 3:
                    self.entry.pop('battle_pending', None)
                    self.save_state()
                    return False
                time.sleep(.5)
            if not won:
                raise GameStuckError('探索挑战状态不明，保留待核对记录')
        self.entry.update(progress=self.progress_current, battles=self.entry.get('battles', 0) + 1,
                          verified_at=datetime.now().isoformat(timespec='seconds'))
        self.entry.pop('battle_pending', None)
        self.save_state()
        if (self.progress_current == 50 or
                self.minions_cnt >= self.original_config.model.eye_exploration.options.max_battles or
                self.minions_cnt >= self._config.exploration_config.minions_cnt or
                datetime.now() - self.start_time >= self.limit_time):
            self.quit_explore()
        return True

    def run(self):
        if self.original_config.config_name != 'oas1':
            raise ScriptEnd('大号探索刷裂变之眼仅支持 oas1')
        today = datetime.now().date().isoformat()
        directory = Path('log/EyeExploration') / self.original_config.config_name
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (today + '.json')
        self.state = json.loads(path.read_text(encoding='utf8')) if path.exists() else {
            'date': today, 'accounts': {}, 'status': '运行中'}
        if self.state.get('date') != today:
            raise ScriptEnd('探索进度记录日期不符')

        def save():
            save_progress(path, self.state)
        self.save_state = save
        stage = '确认庭院账号'
        yielded_to_raid = False
        try:
            self.screenshot()
            previous_character = self.state.get('character')
            previous_entry = self.state['accounts'].get(previous_character, {})
            if previous_entry.get('battle_pending') and self.get_current_scene() == Scene.MAIN:
                self.quit_explore()
                self.ui_current = page_exploration
                if not self.ui_goto(page_main):
                    raise GameStuckError('待核对挑战返回庭院失败')
                self.screenshot()
            if (self.state.get('failure') or self.state.get('status') == '等待个人突破后继续') and not previous_entry.get('battle_pending'):
                if self.appear(self.I_E_EXIT_CONFIRM) or self.get_current_scene() == Scene.MAIN:
                    self.quit_explore()
                try:
                    GotoMainTask(self.config, self.device).run()
                except TaskEnd:
                    pass
                self.screenshot()
                if self.appear(self.I_E_EXIT_CONFIRM) or self.get_current_scene() == Scene.MAIN:
                    self.quit_explore()
                    self.ui_current = page_exploration
                    if not self.ui_goto(page_main):
                        raise GameStuckError('退出探索后无法核对庭院')
                    self.screenshot()
            if previous_entry.get('battle_pending') and not self.appear(self.I_CHECK_MAIN):
                try:
                    read_drop_popup_quota(self.device.image)
                except ProgressUncertain:
                    try:
                        read_reward_quota(self.device.image)
                    except ProgressUncertain:
                        pass
                    else:
                        self.entry = previous_entry
                        self.progress_current = previous_entry.get('progress')
                        self.finish_battle_settlement(True)
                        self.quit_explore()
                        self.ui_current = page_exploration
                        if not self.ui_goto(page_main):
                            raise GameStuckError('恢复结算后无法回庭院核对账号')
                        self.screenshot()
                else:
                    self.entry = previous_entry
                    self.progress_current = previous_entry.get('progress')
                    self.finish_battle_settlement(True)
                    self.quit_explore()
                    self.ui_current = page_exploration
                    if not self.ui_goto(page_main):
                        raise GameStuckError('恢复结算后无法回庭院核对账号')
                    self.screenshot()
            if not self.appear(self.I_CHECK_MAIN):
                for _ in range(2):
                    self.screenshot()
                    if not GotoMainTask._main_menu_visible(self):
                        raise GameStuckError('请从大号庭院启动，避免接管其他任务')
                    time.sleep(.4)
            names = []
            for _ in range(2):
                self.screenshot()
                names.append(SwitchAccount.verification_name(NICK.ocr(self.device.image)))
                time.sleep(.4)
            if not names[0] or names[0] != names[1]:
                raise GameStuckError('庭院角色名未能稳定识别')
            character = names[0]
            self.entry = self.state['accounts'].setdefault(character, {'battles': 0})
            self.state.update(status='运行中', character=character)
            self.state.pop('failure', None)
            save()
            self.ui_current = page_main
            stage = '准备探索阵容和加成'
            self.pre_process()
            stage = '进入探索地图'
            EyeAwakeningTask.enter_map(self)
            if self.entry.get('battle_pending'):
                progress = EyeAwakeningTask.map_progress(self)
                minimum = max(self.entry.get('progress', 0),
                              self.entry.get('observed_reward_progress', 0))
                if progress < minimum:
                    raise GameStuckError('断点恢复地图进度低于已确认进度')
                self.entry.update(progress=progress,
                                  verified_at=datetime.now().isoformat(timespec='seconds'),
                                  recovery='pending_reconciled_from_verified_map')
                self.entry['unverified_battles'] = self.entry.get('unverified_battles', 0) + 1
                self.entry.pop('battle_pending', None)
                self.progress_current = progress
                save()
            # Configure the cached limits from the isolated exploration copy.
            _ = self._config
            stage = '读取掉落进度并刷探索'
            self.run_solo()
            if self.stop_reason == '完成' and self.progress_current == 50:
                self.entry['completed'] = True
                self.state['status'] = '完成'
            else:
                self.state['status'] = '未完成'
                self.state['stop_reason'] = self.stop_reason or '未确认掉落上限'
            save()
            self.ui_current = page_exploration
            if not self.ui_goto(page_main):
                raise GameStuckError('退出后未确认返回庭院')
        except TaskEnd:
            self.state['status'] = '等待个人突破后继续'
            save()
            yielded_to_raid = True
            raise
        except Exception as error:
            self.state['status'] = '出错'
            self.state['failure'] = {'stage': stage, 'reason': str(error)}
            save()
            logger.exception(error)
            raise ScriptEnd('探索刷裂变之眼停止：' + str(error)) from error
        finally:
            if not yielded_to_raid:
                self.original_config.reload()
                self.original_config.model.eye_exploration.scheduler.enable = False
                self.original_config.save()
        raise TaskEnd('EyeExploration')
