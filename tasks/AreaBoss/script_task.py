# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import time

import cv2
import numpy as np
import random
import re
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from module.atom.click import RuleClick
from module.atom.ocr import RuleOcr
from module.config.atomicwrites import atomic_write
from tasks.base_task import BaseTask
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_area_boss, page_shikigami_records, page_login, page_exploration, page_main
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.AreaBoss.assets import AreaBossAssets
from tasks.AreaBoss.config_boss import AreaBossFloor
from module.logger import logger
from module.exception import TaskEnd, GameStuckError, GameSessionExpiredError
from module.atom.image import RuleImage
from module.atom.swipe import RuleSwipe
from module.base.timer import Timer
from typing import List


_AREA_BOSS_TIMEZONE = timezone(timedelta(hours=8))
_AREA_BOSS_RESET_OFFSET = timedelta(hours=6)
_NORMAL_LV1_HANDLE_CENTER = (186, 284)


def _area_boss_game_day(moment):
    return (moment.astimezone(_AREA_BOSS_TIMEZONE) - _AREA_BOSS_RESET_OFFSET).date()


def _read_daily_progress(marker, day):
    if not marker.exists():
        return ''
    raw = marker.read_text(encoding='utf-8').strip()
    timestamp = marker.stat().st_mtime
    written_at = datetime.fromtimestamp(timestamp, _AREA_BOSS_TIMEZONE)
    if _area_boss_game_day(written_at) != day:
        logger.info('地域鬼王断点已跨过北京时间 06:00 刷新，按本轮悬赏重新扫描')
        return ''
    marker_date, separator, progress = raw.partition(':')
    # Older markers used the machine's calendar date. Only migrate them if
    # their write time belongs to this same game day.
    legacy_date = datetime.fromtimestamp(timestamp).date().isoformat()
    if separator and marker_date in (day.isoformat(), legacy_date):
        return f'{day}:{progress}'
    return ''


class AreaBossDefeated(GameStuckError):
    """The game explicitly reported a battle defeat."""


class NoEligibleBounty(GameStuckError):
    """No accessible bounty could be confirmed at ultra difficulty."""


class AreaBossResultUnknown(GameStuckError):
    """An interrupted challenge does not yet have readable game evidence."""


class ScriptTask(GeneralBattle, GameUi, SwitchSoul, AreaBossAssets):
    RESULT_RECOVERY_VERSION = 'area-boss-login-handoff-v7'
    POPULAR_DAILY_VERSION = 'area-boss-bounty-popular-normal-lv1-v3'
    O_AB_GROUP_RANK = RuleOcr(roi=(890,415,95,85), area=(890,415,95,85),
                              mode='Single', method='Default', keyword='', name='ab_group_rank')
    O_AB_SELECTED_STARS = RuleOcr(roi=(373,109,82,45), area=(373,109,82,45),
                                  mode='Single', method='Default', keyword='', name='ab_selected_stars')
    # Keep both ends of the gesture inside the scrollable list.  The older
    # diagonal gestures can begin outside the list and fail to move it.
    S_BOUNTY_TO_TOP = RuleSwipe(roi_front=(1000,270,1,1), roi_back=(1000,640,1,1), mode='default', name='bounty_to_top')
    S_BOUNTY_TO_BOTTOM = RuleSwipe(roi_front=(1000,640,1,1), roi_back=(1000,270,1,1), mode='default', name='bounty_to_bottom')

    def battle_wait(self, random_click_swipt_enable):
        # Ten-star battles can run far longer than ordinary encounters.
        old_timer = self.device.stuck_timer_long
        self.device.stuck_timer_long = Timer(1200, count=300).start()
        try:
            return super().battle_wait(random_click_swipt_enable)
        finally:
            self.device.stuck_timer_long = old_timer

    def run_daily_two_bosses(self):
        """One maximum-popularity bounty and one specifically identified favorite."""
        stage = '准备地域鬼王'
        marker = Path('config') / f'.area_boss_{self.config.config_name}_daily_progress'
        day = _area_boss_game_day(datetime.now(_AREA_BOSS_TIMEZONE))
        try:
            raw = _read_daily_progress(marker, day)
            parts = raw.split(':', 2)
            progress = ':'.join(parts[:2])
            favorite_done = progress in (f'{day}:favorite_complete', f'{day}:bounty_after_favorite')
            if progress in (f'{day}:first_battle', f'{day}:bounty_after_favorite'):
                stage = '核对悬赏鬼王战绩'
                expected = parts[2] if len(parts) == 3 else self._legacy_pending_bounty(marker, day)
                if not expected:
                    raise AreaBossResultUnknown('旧断点缺少可核实的悬赏鬼王名称，已保留进度')
                self._verify_pending_bounty(expected)
                progress = f'{day}:both_complete' if favorite_done else f'{day}:first_complete'
                marker.write_text(progress, encoding='utf-8')
            if progress == f'{day}:both_complete':
                self._finish_daily_area_boss(marker)
                return

            if self.ui_get_current_page(skip_first_screenshot=False) is page_login:
                stage = '恢复地域鬼王登录'
                self._recover_daily_login()
                stage = '准备地域鬼王'

            if progress == f'{day}:first_complete':
                if not self.enter_area_boss():
                    raise GameStuckError('恢复收藏挑战时无法进入地域鬼王')
                stage = '挑战收藏中的鲤鱼精'
                self.open_favorite_species(self.config.area_boss.boss.favorite_species)
                self.fight_open_detail_preserving_debuffs(activity_day=day)
                marker.write_text(f'{day}:both_complete', encoding='utf-8')
                self._finish_daily_area_boss(marker)
                return
            soul = self.config.area_boss.switch_soul
            if soul.enable or soul.enable_switch_by_name:
                self._switch_daily_souls(soul)
            if not self.enter_area_boss():
                raise GameStuckError('无法进入地域鬼王')

            stage = '查找人数最多的悬赏鬼王'
            try:
                bounty_name = self.open_maximum_bounty()
            except NoEligibleBounty as error:
                if not favorite_done:
                    stage = '挑战收藏中的鲤鱼精'
                    self.open_favorite_species(self.config.area_boss.boss.favorite_species)
                    self.fight_open_detail_preserving_debuffs(activity_day=day)
                    marker.write_text(f'{day}:favorite_complete', encoding='utf-8')
                logger.warning('%s；收藏已完成，下次仅重试悬赏', error)
                self.go_back()
                self.schedule_daily_area_boss(False)
                return
            stage = '挑战人数最多的悬赏鬼王'
            try:
                pending_state = 'bounty_after_favorite' if favorite_done else 'first_battle'
                self.fight_open_detail_preserving_debuffs(
                    pending_marker=marker, pending_state=pending_state, pending_bounty=bounty_name,
                    activity_day=day)
            except AreaBossDefeated:
                # A confirmed defeat is safe to retry; an interrupted or
                # unrecognized fight must keep its pending marker.
                self._restore_favorite_progress(marker, day, favorite_done)
                raise
            if not favorite_done:
                marker.write_text(f'{day}:first_complete', encoding='utf-8')
                stage = '挑战收藏中的鲤鱼精'
                self.open_favorite_species(self.config.area_boss.boss.favorite_species)
                self.fight_open_detail_preserving_debuffs(activity_day=day)
            marker.write_text(f'{day}:both_complete', encoding='utf-8')
            self._finish_daily_area_boss(marker)
        except GameSessionExpiredError:
            raise
        except AreaBossResultUnknown as error:
            logger.warning('地域鬼王暂缓核对：%s', error)
            self.schedule_daily_area_boss(False)
        except Exception as error:
            logger.exception(f'地域鬼王失败：{stage}: {error}')
            self.notify_daily_failure(stage, error)
            self.schedule_daily_area_boss(False)

    def _recover_daily_login(self):
        logger.warning('地域鬼王启动时处于登录界面，先恢复登录')
        from tasks.Restart.login import LoginHandler
        self.device.stuck_record_clear()
        self.device.click_record_clear()
        if not LoginHandler(config=self.config, device=self.device).login_with_deadline(label='AreaBoss'):
            raise GameStuckError('地域鬼王登录未确认')
        self.device.stuck_record_clear()
        self.device.click_record_clear()
        if self.ui_get_current_page(skip_first_screenshot=False) is not page_main:
            raise GameStuckError('地域鬼王登录后未确认回到庭院')
        logger.info('地域鬼王登录恢复：已确认庭院，继续任务导航')

    def _switch_daily_souls(self, soul):
        if not self.ui_goto(page_shikigami_records):
            raise GameStuckError('无法进入式神录切换御魂')
        if soul.enable:
            self.run_switch_soul(soul.switch_group_team)
        if soul.enable_switch_by_name:
            self.run_switch_soul_by_name(soul.group_name, soul.team_name)
        self.ui_get_current_page()

    def run_daily_bounty_and_popular(self):
        stage = '准备地域鬼王'
        day = _area_boss_game_day(datetime.now(_AREA_BOSS_TIMEZONE))
        directory = Path('config')
        profile = self.config.config_name
        marker = directory / f'.area_boss_{profile}_popular_progress.json'
        try:
            legacy = directory / f'.area_boss_{profile}_daily_progress'
            if _read_daily_progress(legacy, day):
                raise AreaBossResultUnknown('当前刷新周期有旧版地鬼断点，保留原进度，刷新后再启用新流程')
            progress = self._load_popular_progress(marker, day)
            pending = progress['pending']
            if pending:
                stage = '核对上次地域鬼王战绩'
                kind, name = pending
                if kind == 'bounty':
                    self._verify_pending_bounty(name)
                else:
                    floor = AreaBossFloor.NORMAL_LV1 if kind == 'popular_lv1' else AreaBossFloor.ONE
                    self._verify_pending_popular(name, floor)
                self._record_daily_boss_win(marker, progress, kind, name)

            if not progress['bounty'] or len(progress['popular']) < 2:
                stage = '准备地域鬼王'
                if self.ui_get_current_page(skip_first_screenshot=False) is page_login:
                    self._recover_daily_login()
                soul = self.config.area_boss.switch_soul
                if not (progress['bounty'] or progress['popular']) and (soul.enable or soul.enable_switch_by_name):
                    self._switch_daily_souls(soul)
                if not self.enter_area_boss():
                    raise GameStuckError('无法进入地域鬼王')

            if not progress['bounty']:
                stage = '挑战悬赏极十星'
                bounty = self.open_maximum_bounty()
                self.ensure_ten_stars_preserving_debuffs()
                self._fight_daily_boss(marker, progress, 'bounty', bounty)

            stage = '挑战两个不同的热门鬼王普通一级'
            excluded = {progress['bounty'], *progress['popular']}
            while len(progress['popular']) < 2:
                name = self._open_popular_boss(excluded)
                self._fight_daily_boss(marker, progress, 'popular_lv1', name)
                excluded.add(name)

            self.go_back()
            logger.info('地域鬼王完成：悬赏极十星 %s，热门 %s',
                        progress['bounty'], '、'.join(progress['popular']))
            self.schedule_daily_area_boss(True)
        except GameSessionExpiredError:
            raise
        except (AreaBossResultUnknown, NoEligibleBounty) as error:
            logger.warning('地域鬼王暂缓核对：%s', error)
            self.schedule_daily_area_boss(False)
        except Exception as error:
            logger.exception(f'地域鬼王失败：{stage}: {error}')
            self.notify_daily_failure(stage, error)
            self.schedule_daily_area_boss(False)

    @staticmethod
    def _load_popular_progress(marker, day):
        fresh = {'day': day.isoformat(), 'bounty': '', 'popular': [], 'pending': None}
        if not marker.exists():
            return fresh
        try:
            progress = json.loads(marker.read_text(encoding='utf-8'))
            if datetime.strptime(progress['day'], '%Y-%m-%d').date() < day:
                return fresh
            bounty = progress['bounty']
            popular = progress['popular']
            pending = progress['pending']
            if (progress['day'] == fresh['day'] and isinstance(bounty, str)
                    and isinstance(popular, list) and len(popular) <= 2
                    and (bounty or not popular)
                    and all(isinstance(name, str) and name for name in popular)
                    and len(set(popular)) == len(popular) and bounty not in popular
                    and (pending is None or (isinstance(pending, list) and len(pending) == 2
                         and isinstance(pending[1], str) and pending[1]
                         and pending[1] not in [bounty, *popular]
                         and ((pending[0] == 'bounty' and not bounty)
                              or (pending[0] in ('popular', 'popular_lv1') and bounty and len(popular) < 2))))):
                return progress
        except (ValueError, KeyError, TypeError):
            pass
        raise AreaBossResultUnknown('热门地鬼断点无法核验，已保留文件和挑战记录')

    @staticmethod
    def _save_popular_progress(marker, progress):
        with atomic_write(marker, overwrite=True, encoding='utf-8') as stream:
            json.dump(progress, stream, ensure_ascii=False, indent=2)

    def _record_daily_boss_win(self, marker, progress, kind, name):
        if kind == 'bounty':
            progress['bounty'] = name
        else:
            progress['popular'].append(name)
        progress['pending'] = None
        self._save_popular_progress(marker, progress)

    def _fight_daily_boss(self, marker, progress, kind, name):
        def record_pending():
            if progress['day'] != _area_boss_game_day(datetime.now(_AREA_BOSS_TIMEZONE)).isoformat():
                raise AreaBossResultUnknown('地域鬼王已于 06:00 刷新，本次不挑战，重试时重新扫描')
            if kind == 'popular_lv1' and not self._normal_level_one_selected():
                raise AreaBossResultUnknown('点击挑战前未确认热门鬼王为普通一级')
            progress['pending'] = [kind, name]
            self._save_popular_progress(marker, progress)

        if not self.start_fight(before_challenge=record_pending):
            progress['pending'] = None
            self._save_popular_progress(marker, progress)
            raise AreaBossDefeated(f'{name} 挑战失败')
        self._record_daily_boss_win(marker, progress, kind, name)
        if not self.wait_until_appear(self.I_AB_CLOSE_RED, wait_time=25):
            raise GameStuckError('战斗已记录胜利，尚未确认返回鬼王详情')
        self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)

    def _verify_pending_popular(self, expected, floor):
        self.screenshot()
        if self.is_in_real_battle(False) or self.battle_result_visible() or self.is_in_prepare(False):
            raise AreaBossResultUnknown('当前还有战斗画面，暂缓核对原热门战绩')
        on_detail = self.appear(self.I_AB_CLOSE_RED)
        if not on_detail or self._read_detail_name() != expected:
            if on_detail:
                self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
            if self.ui_get_current_page(skip_first_screenshot=False) is page_login:
                raise GameSessionExpiredError('核对地域鬼王战绩前需要恢复登录')
            if not self.enter_area_boss():
                raise AreaBossResultUnknown('核对热门战绩时无法进入地域鬼王地图')
            self._open_popular_boss(set(), expected=expected, floor=floor)
        else:
            self._ensure_popular_floor(floor)
        rank = self._read_confirmed_group_rank(floor)
        if rank is None:
            self.go_back()
            raise AreaBossResultUnknown(f'{expected}：未读到{floor.value}小组名次，已保留断点')
        logger.info('已从游戏战绩补记热门完成：%s，%s小组第 %s 名', expected, floor.value, rank)
        self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)

    def _legacy_pending_bounty(self, marker, day):
        """Bind a name-less marker to the same worker's preflight immediately before it."""
        stamp = datetime.fromtimestamp(marker.stat().st_mtime)
        if _area_boss_game_day(stamp) != day:
            return None
        pattern = re.compile(r'已确认已读取悬赏中人数最多的目标：([^，]+)，[0-9]+ 人')
        names = set()
        log_dates = {stamp.date(), (stamp - timedelta(seconds=45)).date()}
        for log_date in log_dates:
            log = Path('log') / f'{log_date}_{self.config.config_name}.txt'
            try:
                with log.open(encoding='utf-8', errors='replace') as rows:
                    for row in rows:
                        match = pattern.search(row)
                        if not match:
                            continue
                        try:
                            logged_at = datetime.fromisoformat(row[:23])
                        except ValueError:
                            continue
                        offset = (stamp - logged_at).total_seconds()
                        if 0 <= offset <= 45 and _area_boss_game_day(logged_at) == day:
                            names.add(match[1].strip())
            except FileNotFoundError:
                continue
        return next(iter(names)) if len(names) == 1 else None

    def _verify_pending_bounty(self, expected):
        self.screenshot()
        if self.is_in_real_battle(False) or self.battle_result_visible() or self.is_in_prepare(False):
            raise AreaBossResultUnknown('当前还有战斗画面，暂缓核对原悬赏战绩')
        if self.appear(self.I_AB_CLOSE_RED) and self.appear(self.I_AB_DIFFICULTY_JI):
            if self._read_detail_name() != expected:
                self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
                self._reopen_pending_bounty(expected)
        else:
            self._reopen_pending_bounty(expected)
        rank = self._read_confirmed_group_rank()
        if rank is None:
            self.device.save_screenshot(genre='area_boss_rank_unconfirmed', interval=60)
            self.go_back()
            raise AreaBossResultUnknown(f'{expected}：未读到极十星小组名次，已保留断点，未重新挑战')
        logger.info('已从游戏战绩补记悬赏完成：%s，极十星小组第 %s 名', expected, rank)
        self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)

    def _reopen_pending_bounty(self, expected):
        if self.appear(self.I_AB_CLOSE_RED) and self.appear(self.I_AB_DIFFICULTY_NORMAL):
            self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
        if self.ui_get_current_page(skip_first_screenshot=False) == page_login:
            raise GameSessionExpiredError('核对地域鬼王战绩前需要恢复登录')
        if not self.enter_area_boss():
            raise AreaBossResultUnknown('核对悬赏战绩时无法进入地域鬼王地图')
        self._open_named_bounty(expected)
        self.screenshot()
        if self.appear(self.I_AB_DIFFICULTY_NORMAL):
            self.switch_difficulty(True)
        if self._read_detail_name() != expected:
            raise AreaBossResultUnknown(f'极难度详情与原悬赏不符：{expected}')

    def _read_confirmed_group_rank(self, floor=AreaBossFloor.TEN):
        previous = None
        for _ in range(5):
            self.screenshot()
            rank = None
            if (self.appear(self.I_AB_CLOSE_RED) and not self.appear(self.I_AB_GROUP_RANK_NONE)
                    and (self._normal_level_one_selected() if floor is AreaBossFloor.NORMAL_LV1 else
                         self.appear(self.I_AB_DIFFICULTY_JI) and
                         (self._one_star_selected() if floor is AreaBossFloor.ONE
                          else self.appear(self.I_AB_SELECTED_TEN)))):
                raw = self.O_AB_GROUP_RANK.ocr_single(self.device.image) or ''
                match = re.fullmatch(r'(?:第)?([1-9][0-9]{0,4})(?:名)?', re.sub(r'\s+', '', raw))
                if match:
                    rank = int(match[1])
            if rank is not None and rank == previous:
                return rank
            previous = rank
            time.sleep(0.3)
        return None

    @staticmethod
    def _restore_favorite_progress(marker, day, favorite_done):
        if favorite_done:
            marker.write_text(f'{day}:favorite_complete', encoding='utf-8')
        else:
            marker.unlink(missing_ok=True)

    def _finish_daily_area_boss(self, marker):
        logger.info('Daily area boss: both requested battles succeeded')
        self.go_back()
        self.schedule_daily_area_boss(True)
        marker.unlink(missing_ok=True)

    def schedule_daily_area_boss(self, succeeded):
        now = datetime.now()
        target = now + timedelta(minutes=30)
        if succeeded:
            target = now.replace(hour=15, minute=0, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
        self.set_next_run(task='AreaBoss', finish=True, server=False, target=target)

    def enter_area_boss(self):
        """Retry the known entrance while the exploration page is visible."""
        self.screenshot()
        if self.ui_page_appear(page_area_boss):
            self.ui_current = page_area_boss
            return True
        if not self.ui_goto(page_exploration):
            return False
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            self.screenshot()
            if self.ui_page_appear(page_area_boss):
                self.ui_current = page_area_boss
                return True
            if self.ui_page_appear(page_exploration):
                self.appear_then_click(self.I_EXPLORATION_GOTO_AREA_BOSS, interval=2)
            time.sleep(0.3)
        logger.warning('地域鬼王入口重试后仍未确认进入')
        return False

    def notify_daily_failure(self, stage, error):
        """Send only this task's failures to the configured WeChat channel."""
        try:
            from module.notify.notify import Notifier
            settings = self.config.model.script.error
            notify_config = settings.notify_config if settings.notify_enable else ''
            if not notify_config:
                other = json.loads(Path('config/oas_leveling.json').read_text(encoding='utf-8-sig'))
                push = other.get('script', {}).get('error', {})
                notify_config = push.get('notify_config', '') if push.get('notify_enable') else ''
            if not notify_config:
                logger.error('AreaBoss failure push unavailable: notification channel not configured')
                return False
            notifier = Notifier(notify_config, True)
            notifier.config_name = self.config.config_name.upper()
            ok = notifier.push(title='地域鬼王执行失败', content=f'步骤：{stage}\n原因：{type(error).__name__}: {error}')
            if not ok:
                logger.error('AreaBoss failure notification was not accepted')
            return ok
        except Exception as notify_error:
            logger.error(f'地域鬼王失败推送出错: {type(notify_error).__name__}')
            return False

    def _reward_position(self, index):
        positions = [self.C_AB_BOSS_REWARD_PHOTO_1, self.C_AB_BOSS_REWARD_PHOTO_2,
                     self.C_AB_BOSS_REWARD_PHOTO_3, self.C_AB_BOSS_REWARD_PHOTO_MINUS_2,
                     self.C_AB_BOSS_REWARD_PHOTO_MINUS_1]
        return positions[index]

    def _position_reward_list(self, bottom):
        self.open_filter()
        self.switch_to_reward()
        # A full swipe reaches either endpoint on the five-entry bounty list.
        direction = self.S_BOUNTY_TO_BOTTOM if bottom else self.S_BOUNTY_TO_TOP
        for _ in range(2):
            self.swipe(direction)
            time.sleep(0.5)

    def _read_detail_name(self):
        previous = ''
        header = RuleOcr(roi=(0,0,750,180), area=(0,0,750,180),
                         mode='Full', method='Default', keyword='', name='area_boss_detail_header')
        for attempt in range(8):
            self.screenshot()
            results = self.O_AB_BOSS_NAME.detect_and_ocr(self.device.image)
            if not results:
                results = [result for result in header.detect_and_ocr(self.device.image)
                           if 110 <= result.box[:, 0].mean() <= 370
                           and 30 <= result.box[:, 1].mean() <= 105]
            name = ''.join(''.join(result.ocr_text.split()) for result in results)
            if name and name == previous:
                return name
            previous = name
            if attempt < 7:
                time.sleep(0.5)
        raise GameStuckError('鬼王地区名称识别不稳定')

    def _read_detail_challenge_count(self):
        readings = []
        for _ in range(3):
            self.screenshot()
            raw = self.O_AB_NUM_OF_CHALLENGE.ocr_single(self.device.image)
            digits = re.sub(r'[^0-9]', '', str(raw or ''))
            if digits:
                value = int(digits)
                readings.append(value)
                if readings.count(value) >= 2:
                    return value
        raise GameStuckError('鬼王挑战人数识别不稳定')

    def supports_ultra_difficulty(self):
        for attempt in range(12):
            self.screenshot()
            if (self.appear(self.I_AB_DIFFICULTY_JI)
                    or self.appear(self.I_AB_DIFFICULTY_NORMAL)):
                return True
            time.sleep(0.5)
        logger.warning('当前悬赏未确认极难度入口，跳过，不发起普通挑战')
        return False

    def open_maximum_bounty(self):
        # Positions at opposite scroll endpoints overlap. Identify entries by
        # the detail name, never by an assumed list index after scrolling.
        groups = (
            (False, (self.C_AB_BOSS_REWARD_PHOTO_1, self.C_AB_BOSS_REWARD_PHOTO_2,
                     self.C_AB_BOSS_REWARD_PHOTO_3)),
            (True, (self.C_AB_BOSS_REWARD_PHOTO_MINUS_3, self.C_AB_BOSS_REWARD_PHOTO_MINUS_2,
                    self.C_AB_BOSS_REWARD_PHOTO_MINUS_1)),
        )
        candidates = {}
        self._bounty_lock_reasons = []
        for bottom, positions in groups:
            for position in positions:
                # Reopening the filter after a detail can reset the scroll offset.
                self._position_reward_list(bottom=bottom)
                if not self.open_boss_detail(position, 3):
                    logger.warning('悬赏位置 %s 无法打开，无法读取该位置的人数', position.name)
                    continue
                name = self._read_detail_name()
                if not self.supports_ultra_difficulty():
                    logger.warning('跳过不支持极难度的悬赏：%s', name)
                    self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
                    continue
                count = self._read_detail_challenge_count()
                candidates[name] = max(candidates.get(name, 0), count)
                logger.info('已读取悬赏鬼王 %s，挑战人数 %s', name, count)
                self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
        if not candidates:
            reasons = '; '.join(dict.fromkeys(self._bounty_lock_reasons))
            raise NoEligibleBounty('没有确认支持极难度的悬赏鬼王' + (f'；{reasons}' if reasons else ''))
        expected, count = max(candidates.items(), key=lambda item: item[1])
        self._open_named_bounty(expected, require_challenge=True)
        logger.info('已确认已读取悬赏中人数最多的目标：%s，%s 人', expected, count)
        return expected

    def _open_named_bounty(self, expected, require_challenge=False):
        groups = (
            (False, (self.C_AB_BOSS_REWARD_PHOTO_1, self.C_AB_BOSS_REWARD_PHOTO_2,
                     self.C_AB_BOSS_REWARD_PHOTO_3)),
            (True, (self.C_AB_BOSS_REWARD_PHOTO_MINUS_3, self.C_AB_BOSS_REWARD_PHOTO_MINUS_2,
                    self.C_AB_BOSS_REWARD_PHOTO_MINUS_1)),
        )
        visited = set()
        for bottom, positions in groups:
            for position in positions:
                self._position_reward_list(bottom=bottom)
                if require_challenge:
                    opened = self.open_boss_detail(position, 3)
                else:
                    opened = self._open_bounty_detail_for_result(position)
                if not opened:
                    continue
                try:
                    name = self._read_detail_name()
                except GameStuckError:
                    self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
                    continue
                if name not in visited:
                    visited.add(name)
                    # The title was verified on consecutive frames. Remove only
                    # the two navigation actions that successfully moved the scan.
                    self.device.click_record_remove(self.I_AB_CLOSE_RED)
                    self.device.click_record_remove(self.I_FILTER)
                    logger.info('悬赏核对已读到 %s，目标 %s', name, expected)
                if name == expected and self.supports_ultra_difficulty():
                    return
                self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
        if require_challenge:
            raise GameStuckError(f'无法重新找到已读取人数最多的悬赏鬼王：{expected}')
        names = '、'.join(sorted(visited)) or '无'
        raise AreaBossResultUnknown(f'悬赏列表中未能重新打开原鬼王：{expected}（已确认：{names}）')

    def _open_bounty_detail_for_result(self, position):
        self.screenshot()
        if not self.appear(self.I_AB_FILTER_TITLE_REWARD):
            return False
        # A click without an interval sends input but returns False. Use the
        # subsequent detail frame to confirm that the portrait actually opened.
        self.click(position)
        return self.wait_until_appear(self.I_AB_CLOSE_RED, wait_time=3)

    def open_favorite_species(self, expected):
        if not expected:
            raise GameStuckError('未设置收藏鬼王名称')
        self.open_filter()
        self.switch_to_collect()
        for position in (self.C_AB_BOSS_PHOTO_1, self.C_AB_BOSS_PHOTO_2):
            self.open_filter()
            if not self.open_boss_detail(position, 3):
                raise GameStuckError('无法打开收藏鬼王详情')
            names = []
            for _ in range(2):
                self.screenshot()
                names.append(''.join((self.O_AB_BOSS_SPECIES.ocr_single(self.device.image) or '').split()))
            if names == [expected, expected]:
                logger.info(f'已确认收藏鬼王：{expected}')
                return
            self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
        raise GameStuckError(f'两个收藏中未能确认 {expected}')

    def _open_popular_boss(self, excluded, expected=None, *, floor=AreaBossFloor.NORMAL_LV1):
        positions = (
            (self.S_BOUNTY_TO_TOP, (self.C_AB_BOSS_PHOTO_1, self.C_AB_BOSS_PHOTO_2,
                                    self.C_AB_BOSS_PHOTO_3)),
            (self.S_BOUNTY_TO_BOTTOM, (self.C_AB_BOSS_PHOTO_MINUS_3, self.C_AB_BOSS_PHOTO_MINUS_2,
                                       self.C_AB_BOSS_PHOTO_MINUS_1)),
        )
        visited = set(excluded)
        for direction, entries in positions:
            for position in entries:
                self.open_filter()
                self.switch_to_famous()
                for _ in range(2):
                    self.swipe(direction)
                    time.sleep(0.5)
                self.screenshot()
                if not self.appear(self.I_AB_FILTER_TITLE_FAMOUS):
                    continue
                self.click(position)
                if not self.wait_until_appear(self.I_AB_CLOSE_RED, wait_time=4):
                    continue
                try:
                    name = self._read_detail_name()
                    if name not in visited and (expected is None or name == expected):
                        self._ensure_popular_floor(floor)
                        if expected is not None or self._popular_boss_can_be_challenged():
                            logger.info('已确认热门鬼王：%s，%s', name, floor.value)
                            return name
                        visited.add(name)
                except GameStuckError as error:
                    logger.warning('热门鬼王详情未确认，检查下一项：%s', error)
                self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
        if expected is not None:
            raise AreaBossResultUnknown(f'热门榜未能重新打开原鬼王：{expected}')
        raise GameStuckError('未找到可核验且未挑战的热门普通一级鬼王')

    def _ensure_popular_floor(self, floor):
        if floor is AreaBossFloor.ONE:
            self.ensure_one_star()
        else:
            self.ensure_normal_level_one()

    def _normal_level_handle_center(self):
        if (not self.appear(self.I_AB_DIFFICULTY_NORMAL) or self.appear(self.I_AB_DIFFICULTY_JI)
                or not self.appear(self.I_AB_LEVEL_HANDLE)):
            return None
        return self.I_AB_LEVEL_HANDLE.front_center()

    def _normal_level_one_selected(self):
        center = self._normal_level_handle_center()
        minimum_x, track_y = _NORMAL_LV1_HANDLE_CENTER
        return center is not None and abs(center[0] - minimum_x) <= 1 and abs(center[1] - track_y) <= 2

    def ensure_normal_level_one(self):
        self.screenshot()
        if self.appear(self.I_AB_CLOSE_RED) and self.appear(self.I_AB_DIFFICULTY_JI):
            self.switch_difficulty(False)
        consecutive = 0
        remaining_drags = 2
        for _ in range(8):
            self.screenshot()
            if self.appear(self.I_AB_CLOSE_RED) and self._normal_level_one_selected():
                consecutive += 1
                if consecutive == 2:
                    return
            else:
                consecutive = 0
                if remaining_drags and self.appear(self.I_AB_CLOSE_RED):
                    center = self._normal_level_handle_center()
                    minimum_x, track_y = _NORMAL_LV1_HANDLE_CENTER
                    if center is not None and center[0] > minimum_x + 1 and abs(center[1] - track_y) <= 2:
                        self.device.swipe(center, (170, center[1]), duration=(0.35, 0.45),
                                          control_name='ab_level_left', distance_check=False)
                        remaining_drags -= 1
            time.sleep(0.4)
        if self.appear(self.I_AB_CLOSE_RED) and self.appear(self.I_AB_LEVEL_HANDLE):
            self.device.save_screenshot(genre='area_boss_normal_level_unconfirmed', interval=60)
        raise GameStuckError('未能连续确认热门鬼王为普通一级')

    def _one_star_selected(self):
        if self.appear(self.I_AB_JI_FLOOR_LIST_CHECK):
            return False
        text = self.O_AB_SELECTED_STARS.ocr_single(self.device.image) or ''
        return re.sub(r'\s+', '', str(text)) in {'壹星', '一星', '1星'}

    def ensure_one_star(self):
        if not self.supports_ultra_difficulty():
            raise GameStuckError('无法确认热门鬼王支持极难度')
        if not self.appear(self.I_AB_DIFFICULTY_JI):
            self.switch_difficulty(True)
        if not self._one_star_selected():
            self.switch_to_floor_1()
        confirmed = 0
        for _ in range(6):
            self.screenshot()
            if (self.appear(self.I_AB_CLOSE_RED) and self.appear(self.I_AB_DIFFICULTY_JI)
                    and self._one_star_selected()):
                confirmed += 1
                if confirmed == 2:
                    return
            else:
                confirmed = 0
            time.sleep(0.3)
        raise GameStuckError('未能连续确认热门鬼王为极一星')

    def _popular_boss_can_be_challenged(self):
        for _ in range(2):
            self.screenshot()
            if not (self.appear(self.I_AB_CLOSE_RED) and self.appear(self.I_FIRE)
                    and self._normal_level_one_selected()
                    and self.appear(self.I_AB_GROUP_RANK_NONE)):
                return False
        return True

    def _debuff_mask(self):
        template = self.I_AB_DEBUFF_CHECK.image
        result = []
        for y in (237, 318):
            for x in (188, 268, 348, 428, 508, 588):
                region = self.device.image[y-20:y+20, x-20:x+20]
                score = cv2.minMaxLoc(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED))[1]
                result.append(score >= 0.85)
        return tuple(result)

    def ensure_ten_stars_preserving_debuffs(self):
        difficulty = None
        for attempt in range(12):
            self.screenshot()
            if self.appear(self.I_AB_DIFFICULTY_JI):
                difficulty = True
                break
            if self.appear(self.I_AB_DIFFICULTY_NORMAL):
                difficulty = False
                break
            time.sleep(0.5)
        if difficulty is None:
            self.device.save_screenshot(genre='area_boss_difficulty_unknown', interval=0)
            raise GameStuckError('无法确认地域鬼王难度')
        if not difficulty:
            self.switch_difficulty(True)
        self.screenshot()
        if not self.appear(self.I_AB_DIFFICULTY_JI):
            raise GameStuckError('未能确认极难度')
        before = self._debuff_mask()
        if not self.appear(self.I_AB_SELECTED_TEN):
            self.switch_to_floor_10()
            self.screenshot()
            if not self.appear(self.I_AB_SELECTED_TEN):
                raise GameStuckError('未能确认极十星')
            after = self._debuff_mask()
            for index, (wanted, actual) in enumerate(zip(before, after)):
                if wanted != actual:
                    x = 162 + (index % 6) * 80
                    y = 207 + (index // 6) * 81
                    self.device.click(x, y, control_name=f'restore_area_boss_debuff_{index}')
                    time.sleep(0.3)
            self.screenshot()
            if self._debuff_mask() != before:
                raise GameStuckError('切换十星后未能恢复原有减益')
        logger.info(f'已确认极十星，保留 {sum(before)} 项减益')

    def fight_open_detail_preserving_debuffs(self, pending_marker=None, pending_state='first_battle',
                                             pending_bounty=None, activity_day=None):
        self.ensure_ten_stars_preserving_debuffs()
        current_day = _area_boss_game_day(datetime.now(_AREA_BOSS_TIMEZONE))
        if activity_day is not None and activity_day != current_day:
            raise AreaBossResultUnknown('地域鬼王已于 06:00 刷新，本次不挑战，重试时重新扫描')
        if pending_marker is not None:
            if not pending_bounty or ':' in pending_bounty:
                raise GameStuckError('未确认悬赏鬼王名称，未发起挑战')
            pending_marker.write_text(
                f'{current_day}:{pending_state}:{pending_bounty}', encoding='utf-8')
        if not self.start_fight():
            raise AreaBossDefeated('地域鬼王挑战失败')
        if not self.wait_until_appear(self.I_AB_CLOSE_RED, wait_time=25):
            raise GameStuckError('战斗后没有返回鬼王详情')
        self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)

    def _get_dynamic_boss_count(self) -> int:
        """
        从地域鬼王主界面 OCR 声望值，动态决定可挑战次数
        :return: 可挑战鬼王数量 (1/2/3)
        """
        self.screenshot()
        rep = self.O_AB_REPUTATION.ocr_digit(self.device.image)
        logger.info(f"Area boss reputation: {rep}")
        if rep >= 10000:
            return 3
        elif rep >= 2000:
            return 2
        else:
            return 1

    def run(self) -> bool:
        """
        运行脚本
        :return:
        """
        # 直接手动关闭这个锁定阵容的设置
        self.config.area_boss.general_battle.lock_team_enable = False
        con = self.config.area_boss.boss

        if con.daily_bounty_and_favorite and not con.use_collect and not con.favorite_species:
            logger.info('AreaBoss daily logic: %s', self.POPULAR_DAILY_VERSION)
            self.run_daily_bounty_and_popular()
            raise TaskEnd('AreaBoss')

        if con.daily_bounty_and_favorite:
            logger.info('AreaBoss daily logic: %s', self.RESULT_RECOVERY_VERSION)
            self.run_daily_two_bosses()
            raise TaskEnd('AreaBoss')

        if self.config.area_boss.switch_soul.enable:
            self.ui_get_current_page()
            self.ui_goto(page_shikigami_records)
            self.run_switch_soul(self.config.area_boss.switch_soul.switch_group_team)

        if self.config.area_boss.switch_soul.enable_switch_by_name:
            self.ui_get_current_page()
            self.ui_goto(page_shikigami_records)
            self.run_switch_soul_by_name(self.config.area_boss.switch_soul.group_name,
                                         self.config.area_boss.switch_soul.team_name)

        self.ui_get_current_page()
        self.ui_goto(page_area_boss)

        # 已挑战鬼王数量
        boss_fought = 0
        if con.boss_reward:
            if self.fight_reward_boss():  # 挑战成功则加一
                boss_fought += 1

        self.open_filter()
        # 切换到对应集合(热门/收藏)
        if con.use_collect:
            self.switch_to_collect()
        else:
            self.switch_to_famous()

        # 动态获取可挑战次数
        dynamic_count = self._get_dynamic_boss_count()
        available = dynamic_count - boss_fought
        if available >= 3:
            self.boss_fight(self.I_BATTLE_1)
            self.boss_fight(self.I_BATTLE_2)
            self.boss_fight(self.I_BATTLE_3)
        elif available == 2:
            self.boss_fight(self.I_BATTLE_1)
            self.boss_fight(self.I_BATTLE_2)
        elif available == 1:
            self.boss_fight(self.I_BATTLE_1)
        # 退出
        self.go_back()
        self.set_next_run(task='AreaBoss', success=True, finish=False)

        # 以抛出异常的形式结束
        raise TaskEnd

    def go_back(self) -> None:
        """
        从鬼王详情、筛选面板或地图返回庭院。
        :return:
        """
        logger.info("Script back home")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.screenshot()
            if self.ui_page_appear(page_main):
                self.ui_current = page_main
                return
            if self.appear(self.I_AB_CLOSE_RED):
                self.appear_then_click(self.I_AB_CLOSE_RED, interval=2)
                continue
            if self.ui_page_appear(page_area_boss):
                self.ui_current = page_area_boss
                if self.ui_goto(page_main, timeout=25):
                    return
                raise GameStuckError('地域鬼王返回庭院失败')
            if self.ui_page_appear(page_exploration):
                self.ui_current = page_exploration
                if self.ui_goto(page_main, timeout=25):
                    return
                raise GameStuckError('探索返回庭院失败')
            time.sleep(0.3)
        raise GameStuckError('地域鬼王退出时未确认可安全返回的页面')

    def boss(self, battle: RuleImage, collect: bool = False):

        # 点击右上角的鬼王选择
        logger.info("Script filter")
        while 1:
            self.screenshot()
            # 如果筛选界面已经打开 点击热门按钮
            if self.appear(self.I_AB_FILTER_OPENED):
                self.click(self.C_AB_FAMOUS_BTN)
                break
            if self.appear_then_click(self.I_FILTER, interval=3):
                continue

        if collect:
            self.switch_to_collect()
        # 页面没有可挑战的BOSS
        if not (self.appear(self.I_BATTLE_1) or self.appear(self.I_BATTLE_2) or self.appear(self.I_BATTLE_3)):
            logger.error("There is no boss could be challenged")
            return
        # 点击第几个鬼王
        logger.info(f'Script area boss {battle}')
        self.ui_click(battle, self.I_AB_CLOSE_RED)
        # 点击挑战
        logger.info("Script fire ")
        while 1:
            self.screenshot()
            if self.appear_then_click(self.I_FIRE, interval=1):
                continue
            if not self.appear(self.I_AB_CLOSE_RED):  # 如果这个红色的关闭不见了才可以进行继续
                break
        if not self.run_general_battle(self.config.area_boss.general_battle):
            logger.info("地域鬼王第2只战斗失败")
        # 红色关闭
        logger.info("Script close red")
        self.wait_until_appear(self.I_AB_CLOSE_RED)
        self.ui_click(self.I_AB_CLOSE_RED, self.I_FILTER)

    def boss_fight(self, battle: RuleImage, fileter_open: bool = True) -> bool:
        """
            完成挑战一个鬼王的全流程
            从打开筛选界面开始 到关闭鬼王详情界面结束
        @param battle: 挑战按钮,鬼王头像也可,只要点击能进入详情界面
        @type battle:
        @return:    True        挑战成功
                    False       挑战失败
        @rtype:
        """
        reward_floor = self.config.area_boss.boss.reward_floor
        if fileter_open and not self.appear(self.I_AB_FILTER_OPENED):
            self.open_filter()
        # 如果打不开鬼王详情界面,直接退出
        if not self.open_boss_detail(battle, 3):
            return False

        # 如果已经打过该BOSS,直接跳过不打了
        if self.is_group_ranked():
            logger.warning("There is no boss could be challenged")
            self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=3)
            return True

        # 根据 reward_floor 决定模式
        if reward_floor in (AreaBossFloor.ONE, AreaBossFloor.TEN):
            # 极模式分支
            if self.setup_ultra(reward_floor):
                pass
        elif reward_floor == AreaBossFloor.NORMAL_LV60:
            # 普通模式-拉到60级
            self.setup_normal()
            self.switch_to_level_60()
        elif reward_floor == AreaBossFloor.NORMAL_LV1:
            # 普通模式-保持1级
            self.setup_normal()
        # DEFAULT: 不更改，直接打

        result = True
        if not self.start_fight():
            result = False
            logger.warning("Area Boss Fight Failed ")
        self.wait_until_appear(self.I_AB_CLOSE_RED)
        self.ui_click_until_disappear(self.I_AB_CLOSE_RED, interval=1)
        return result

    def start_fight(self, *, before_challenge=None) -> bool:
        deadline = time.monotonic() + 15
        challenge_sent = False
        while time.monotonic() < deadline:
            self.screenshot()
            on_detail = self.appear(self.I_AB_CLOSE_RED)
            if challenge_sent and not on_detail:
                if self.is_in_prepare(False) or self.is_in_real_battle(False):
                    return self.run_general_battle(self.config.area_boss.general_battle)
            elif on_detail and not challenge_sent:
                if before_challenge is None:
                    challenge_sent = self.appear_then_click(self.I_FIRE)
                elif self.appear(self.I_FIRE):
                    before_challenge()
                    self.click(self.I_FIRE)
                    challenge_sent = True
            time.sleep(0.3)
        self.device.save_screenshot(genre='area_boss_entry_unconfirmed', interval=60)
        raise AreaBossResultUnknown('挑战后未确认进入战斗，已停止点击并保留进度' if challenge_sent
                                    else '未确认可点击的挑战入口，已保留进度')

    def setup_ultra(self, floor: AreaBossFloor = AreaBossFloor.ONE) -> bool:
        # 确定进入鬼王界面
        self.wait_until_appear(self.I_AB_CLOSE_RED)
        # 尝试切换
        if not self.get_difficulty():
            # 如果可以切换，直接切换
            if self.appear(self.I_AB_DIFFICULTY_NORMAL):
                self.switch_difficulty(True)
            else:
                logger.warning("Cannot switch difficulty")
                return False
        # 调整极地鬼层数
        match floor:
            case AreaBossFloor.ONE:
                self.switch_to_floor_1()
            case AreaBossFloor.TEN:
                self.switch_to_floor_10()
        return True

    def setup_normal(self) -> bool:
        """
        确保当前为普通地鬼模式
        :return: True 成功（已处于普通模式），False 失败
        """
        self.wait_until_appear(self.I_AB_CLOSE_RED)
        if self.get_difficulty():
            # 当前是极地鬼，需要切回普通
            if self.appear(self.I_AB_DIFFICULTY_JI):
                self.switch_difficulty(False)
            else:
                logger.warning("Cannot switch to normal difficulty")
                return False
        return True

    def switch_to_level_60(self):
        logger.info("Switch to level 60")
        while 1:
            self.screenshot()
            if self.appear(self.I_AB_LEVEL_60):
                break
            if self.appear(self.I_AB_LEVEL_HANDLE):
                x, y = self.I_AB_LEVEL_HANDLE.front_center()
                self.S_AB_LEVEL_RIGHT.roi_front = (x, y, 10, 10)
                self.swipe(self.S_AB_LEVEL_RIGHT, interval=3)

    def get_difficulty(self) -> bool:
        """
        @return:    True           极地鬼
                    False           普通地鬼
        @rtype: bool
        """
        self.screenshot()
        return self.appear(self.I_AB_DIFFICULTY_JI)

    def switch_difficulty(self, ultra: bool = True):
        """
            切换普通地鬼/极地鬼
        @param ultra:  是否切换到极地鬼
                    True        切换到极地鬼
                    False       切换到普通地鬼
        @type ultra:
        """
        _from = self.I_AB_DIFFICULTY_NORMAL if ultra else self.I_AB_DIFFICULTY_JI
        _to = self.I_AB_DIFFICULTY_JI if ultra else self.I_AB_DIFFICULTY_NORMAL
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(_to):
                return
            if self.appear(_from):
                self.click(_from, interval=3)
            time.sleep(0.3)
        raise GameStuckError('地域鬼王难度切换超时')

    def switch_to_floor_1(self):
        """
            更改层数为一层
        """
        if not self.ui_click(self.C_AB_JI_FLOOR_SELECTED, self.I_AB_JI_FLOOR_LIST_CHECK,
                             interval=3, timeout=8):
            raise GameStuckError('极难度星级列表未确认打开')
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_AB_JI_FLOOR_LIST_CHECK):
                if self.appear_then_click(self.I_AB_JI_FLOOR_ONE):
                    logger.info("Switch to floor 1")
                    return
                self.swipe(self.S_AB_FLOOR_DOWN, interval=1)
            time.sleep(0.3)
        raise GameStuckError('星级列表中未确认极一星选项')

    def switch_to_floor_10(self):
        """
            更改层数为十层
        """
        # 打开选择列表
        self.ui_click(self.C_AB_JI_FLOOR_SELECTED, self.I_AB_JI_FLOOR_LIST_CHECK, interval=3)
        while 1:
            self.screenshot()
            if self.appear(self.I_AB_JI_FLOOR_TEN):
                self.click(self.I_AB_JI_FLOOR_TEN)
                logger.info("Switch to floor 10")
                break
            self.wait_until_appear(self.I_AB_JI_FLOOR_TEN, False, 1)

    def fight_reward_boss(self):
        BOSS_REWARD_PHOTO1 = [self.C_AB_BOSS_REWARD_PHOTO_1, self.C_AB_BOSS_REWARD_PHOTO_2, self.C_AB_BOSS_REWARD_PHOTO_3]
        BOSS_REWARD_PHOTO2 = [self.C_AB_BOSS_REWARD_PHOTO_MINUS_2, self.C_AB_BOSS_REWARD_PHOTO_MINUS_1]
        need_open_filter, boss_name, photo = self.get_hot_in_reward()  # 获取挑战人数最多的Boss的名字
        if photo is None or boss_name == '声望不够':
            return False
        # 不需要打开筛选界面说明直接找到了目标boss, 直接挑战
        if not need_open_filter:
            return self.boss_fight(photo, fileter_open=False)
        # 滑动到最顶层
        logger.info("Swipe to top")
        for i in range(random.randint(1, 3)):
            self.swipe(self.S_AB_FILTER_DOWN)
        # 遍历所有boss找到名称一致的即目前挑战人数最多的
        for PHOTO in BOSS_REWARD_PHOTO1:
            self.open_filter()
            name = self.get_bossName(PHOTO)
            if self.check_common_chars(str(name), boss_name):
                return self.boss_fight(PHOTO, fileter_open=False)
            self.ui_click_until_disappear(self.I_AB_CLOSE_RED)
        # 倒数一和二
        for i in range(random.randint(1, 3)):
            self.swipe(self.S_AB_FILTER_UP)
        for PHOTO in BOSS_REWARD_PHOTO2:
            self.open_filter()
            name = self.get_bossName(PHOTO)
            if self.check_common_chars(str(name), boss_name):
                return self.boss_fight(PHOTO, fileter_open=False)
            self.ui_click_until_disappear(self.I_AB_CLOSE_RED)
        self.ui_click_until_disappear(self.I_AB_CLOSE_RED)

    def get_hot_in_reward(self):
        """
            返回挑战人数最多的悬赏鬼王
        @return: 是否打开筛选界面, boss名称, boss图片的click
        @rtype:
        """
        self.switch_to_reward()
        boss_configs = [
            {"photo": self.C_AB_BOSS_REWARD_PHOTO_1, "need_swipe": False},
            {"photo": self.C_AB_BOSS_REWARD_PHOTO_2, "need_swipe": False},
            {"photo": self.C_AB_BOSS_REWARD_PHOTO_3, "need_swipe": False},
            {"photo": self.C_AB_BOSS_REWARD_PHOTO_MINUS_2, "need_swipe": True},
            {"photo": self.C_AB_BOSS_REWARD_PHOTO_MINUS_1, "need_swipe": True},
        ]

        def check_boss(photo: RuleClick):
            """
            检查boss是否满足条件
            :param photo:
            :return: 是否满足条件, 挑战数量, boss名称
            """
            self.open_filter()
            num = self.get_num_challenge(photo) or 0
            if not num:
                name = '声望不够'
            else:
                name = self.get_bossName(photo)
                if num >= 20000 and not self.appear(self.I_AB_NUM_CHALLENGE_RAIL):
                    logger.info("The number of challenges is enough")
                    return True, num, name
            # 没找到满足的则关闭boss页面
            self.ui_click_until_disappear(self.I_AB_CLOSE_RED)
            return False, num, name

        mx_challenge_boss_name = None
        mx_challenge_num = 0
        photo = None
        # 遍历所有boss配置, 找挑战人数最多的boss
        for cfg in boss_configs:
            if cfg["need_swipe"]:
                self.open_filter()
                for _ in range(random.randint(1, 3)):
                    self.swipe(self.S_AB_FILTER_UP)
                self.wait_until_appear(cfg["photo"], wait_time=1)
            ret, challenge_num, boss_name = check_boss(cfg["photo"])
            if ret:  # 直接找到满足条件的, 则不需要打开筛选界面直接挑战即可
                return False, boss_name, cfg["photo"]
            if challenge_num > mx_challenge_num:
                mx_challenge_num = challenge_num
                mx_challenge_boss_name = boss_name
                photo = cfg['photo']
                logger.attr(mx_challenge_num, f'Select:{boss_name},{photo.name}')
        return True, mx_challenge_boss_name if mx_challenge_boss_name else '声望不够', photo if mx_challenge_boss_name else None

    def get_num_challenge(self, click_area):
        """
            获取鬼王挑战人数
        @param click_area: 鬼王相应的挑战按钮
        @type click_area:
        @return:
        @rtype:
        """
        # 如果鬼王不可挑战(未解锁),限制3次尝试打开鬼王详情界面
        if not self.open_boss_detail(click_area, 3):
            logger.info("%s unavailable", str(click_area))
            return 0
        return self.O_AB_NUM_OF_CHALLENGE.ocr_digit(self.device.image)

    def get_bossName(self, click_area):
        """
            获取鬼王名字
        @param click_area: 鬼王相应的挑战按钮
        @type click_area:
        @return:
        @rtype:
        """
        # 如果鬼王不可挑战(未解锁),限制3次尝试打开鬼王详情界面
        if not self.open_boss_detail(click_area, 3):
            logger.info("%s unavailable", str(click_area))
            return 0
        ocrName = self.O_AB_BOSS_NAME.detect_and_ocr(self.device.image)
        bossName = re.sub(r"[\'\[\]]", "", str([result.ocr_text for result in ocrName]))
        return bossName

    @staticmethod
    def parse_reputation_lock(text):
        normalized = re.sub(r'\s+', '', text)
        match = re.search(r'声望达到(\d+)开启挑战.*当前声望(\d+)', normalized)
        if match and int(match.group(1)) > int(match.group(2)):
            return int(match.group(1)), int(match.group(2))
        return None

    def read_reputation_lock(self):
        rule = RuleOcr(roi=(250,200,850,300), area=(250,200,850,300),
                       mode='Full', method='Default', keyword='', name='area_reputation_lock')
        text = ''.join(result.ocr_text for result in rule.detect_and_ocr(self.device.image))
        return self.parse_reputation_lock(text)

    def open_boss_detail(self, battle: RuleImage, try_num: int = 3) -> bool:
        """
            打开鬼王详情界面
        @param battle:
        @type battle:
        @param try_num: 重试次数
        @type try_num:
        @return:    True        打开成功
                    False       打开失败
        @rtype:
        """
        try_count = 0
        while 1:
            self.screenshot()
            if self.appear(self.I_AB_CLOSE_RED) and self.appear(self.I_FIRE):
                self.screenshot()
                if not self.appear(self.I_FIRE):
                    continue
                return True
            if try_count >= try_num:
                logger.warning(f"Cannot boss_detail, try {try_count} times")
                return False
            if try_count:
                lock = self.read_reputation_lock()
                if lock:
                    required, current = lock
                    reason = f'当前声望{current}，该入口需要{required}'
                    logger.warning('悬赏入口声望不足，停止重复点击：%s', reason)
                    if hasattr(self, '_bounty_lock_reasons'):
                        self._bounty_lock_reasons.append(reason)
                    return False
            if self.click(battle, interval=3):
                try_count += 1
                continue
        return True

    def is_group_ranked(self):
        """
            判断该鬼王是否已经获取到小组排名
        """
        return not self.appear(self.I_AB_GROUP_RANK_NONE)
        pass

    def open_filter(self):
        """打开筛选界面"""
        logger.info("openFilter")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_AB_CLOSE_RED):
                self.appear_then_click(self.I_AB_CLOSE_RED, interval=1)
            elif self.appear(self.I_AB_FILTER_OPENED):
                return
            elif self.appear(self.I_FILTER):
                self.appear_then_click(self.I_FILTER, interval=3)
            time.sleep(0.3)
        raise GameStuckError('地域鬼王筛选面板未确认打开')

    def switch_to_collect(self):
        while 1:
            self.screenshot()
            if self.appear(self.I_AB_FILTER_TITLE_COLLECTION):
                break
            if self.appear(self.I_AB_FILTER_OPENED):
                self.click(self.C_AB_COLLECTION_BTN, 1.5)
                continue

    def switch_to_famous(self):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            self.screenshot()
            if self.appear(self.I_AB_FILTER_TITLE_FAMOUS):
                return
            if self.appear(self.I_AB_FILTER_OPENED):
                self.click(self.C_AB_FAMOUS_BTN, interval=1.5)
            time.sleep(0.3)
        raise GameStuckError('热门鬼王榜未确认打开')

    def switch_to_reward(self):
        self.open_filter()
        while 1:
            self.screenshot()
            if self.appear(self.I_AB_FILTER_TITLE_REWARD):
                break
            if self.appear(self.I_AB_FILTER_OPENED):
                self.click(self.C_AB_REWARD_BTN, 1.5)
                continue

    def check_common_chars(self, bossName, name):
        # 将两个字符串转为集合，去除重复的字符
        set_boss = set(bossName)
        set_name = set(name)

        # 计算交集，判断交集的元素个数
        common_chars = set_boss & set_name  # & 是集合的交集运算符

        if len(common_chars) >= 2:
            return 1
        else:
            return 0  # 如果交集的字符少于2个，可以根据需要返回其他值
if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    # time.sleep(3)
    # t.switchFloor2One()
    # t.switch2Level60()
    t.run()
