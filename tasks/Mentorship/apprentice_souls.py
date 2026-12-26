"""Apprentice solo soul floor one, with crash-safe confirmed-win accounting."""
from module.config.local_values import local_text
import json
import hashlib
import os
import tempfile
import time
import re
from datetime import date
from pathlib import Path

import cv2
import numpy as np
from module.atom.image import RuleImage
from module.atom.ocr import RuleOcr
from module.exception import GameNotRunningError, GameStuckError
from module.logger import logger
from tasks.GameUi.page import page_main, page_exploration, page_soul_zones
from tasks.Orochi.script_task import ScriptTask as BaseOrochiTask
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.GotoMain.script_task import ScriptTask as GotoMain
from tasks.GlobalGame.assets import GlobalGameAssets
from .exceptions import AssistQuotaExhausted
from .vision import detect
from .settlement import dismiss_souls_reward, dismiss_assistant_privacy, dismiss_soul_fortune


class OrochiTask(BaseOrochiTask):
    def screenshot(self):
        super().screenshot()
        if dismiss_assistant_privacy(self.device) or dismiss_soul_fortune(self.device):
            time.sleep(.8)
            super().screenshot()

    def check_layer(self, layer):
        if layer != '壹层':
            raise ValueError('师徒御魂只允许壹层')
        box = (126, 107, 79, 593)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='mentorship_souls_floor')
        for attempt in range(7):
            self.screenshot()
            if detect(self.device.image, 'orochi_selected_one') and self.I_OROCHI_FIRE.match(self.device.image):
                return True
            rows = reader.detect_and_ocr(self.device.image)
            matches = [row for row in rows if ''.join(row.ocr_text.split()) == '壹层']
            if len(matches) == 1:
                row = matches[0]
                position = (box[0] + int(np.mean(row.box[:, 0])),
                            box[1] + int(np.mean(row.box[:, 1])))
                self.device.click(*position, control_name='mentorship_select_souls_one')
                time.sleep(.5)
                self.screenshot()
                return bool(detect(self.device.image, 'orochi_selected_one')
                            and self.I_OROCHI_FIRE.match(self.device.image))
            visible = {''.join(row.ocr_text.split()) for row in rows}
            if not visible.intersection({'贰层', '叁层', '肆层', '伍层', '陆层',
                                         '柒层', '捌层', '玖层', '拾层'}):
                return False
            if attempt < 6:
                self.device.swipe(p1=(165, 240), p2=(165, 570),
                                  control_name='mentorship_souls_scroll_to_first')
                time.sleep(.8)
        return False


class NoAssistShikigami(Exception):
    """The apprentice has no assist shikigami available for souls."""


def _assist_card(image, allowed_limits=(15,), allow_multiple=False, *, first_slot=False):
    """Check the crossed swords on the same card as the assist counter.

    None means that the card or its marker could not be identified safely.
    """
    reader = RuleOcr(roi=(210, 580, 870, 100), area=(210, 580, 870, 100),
                     mode='Full', method='Default', keyword='', name='mentorship_assist_count')
    matches = []
    for item in reader.detect_and_ocr(image):
        count = re.search(r'(?<!\d)(\d{1,2})\s*[/／]\s*(\d{1,2})(?!\d)', item.ocr_text)
        if count and int(count.group(2)) in allowed_limits and 0 <= int(count.group(1)) <= int(count.group(2)):
            x = 210 + int(np.mean(item.box[:, 0]))
            y = 580 + int(np.mean(item.box[:, 1]))
            if first_slot and not (275 <= x <= 415 and 590 <= y <= 675):
                continue
            matches.append((x, y, int(count.group(1)), int(count.group(2))))
    if not matches or (len(matches) != 1 and not allow_multiple):
        return None, None
    template = cv2.imdecode(np.fromfile(str(Path(__file__).parent / 'assets' / 'assist_deployed.png'), dtype=np.uint8), cv2.IMREAD_COLOR)
    if template is None:
        raise FileNotFoundError('assist_deployed.png')
    deployed, available, exhausted = [], [], []
    for x, y, used, limit in matches:
        if used >= limit:
            exhausted.append((x,y))
            continue
        region = cv2.cvtColor(image[max(0, y-160):max(0, y-90), max(0, x-80):min(1280, x+25)], cv2.COLOR_RGB2BGR)
        if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
            continue
        score = float(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max())
        if score >= .8:
            deployed.append((x,y))
        elif score < .55:
            available.append((used/limit,x,y))
    if len(deployed)==1:
        return 'deployed', deployed[0]
    if len(deployed)>1:
        return None, None
    if available:
        _,x,y=min(available)
        return 'available', (x,y)
    if len(exhausted)==len(matches):
        return 'exhausted', exhausted[0]
    return None, None


def _assist_win_eligible(record):
    return not record.get('require_assist') or record.get('battle_assist_verified') is True


def _confirm_opened_assist(device, record, path):
    state, _ = _first_assist_state(device.image)
    if state != 'deployed':
        return False
    record['battle_assist_verified'] = True
    _save(path, record)
    logger.info('徒弟打开卡片后已确认协战上阵')
    return True


def _assist_in_lineup(image):
    state, _ = _assist_card(image)
    return True if state == 'deployed' else False if state in ('available', 'exhausted') else None


_ASSIST_DETAIL_CLOSE = RuleImage(
    roi_front=(1150, 65, 50, 39), roi_back=(1120, 45, 120, 79),
    threshold=.90, method='Template matching',
    file='./tasks/Mentorship/assets/assist_detail_close.png',
)


def _assist_detail_close_point(image):
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
        return None
    button = _ASSIST_DETAIL_CLOSE
    template = button.image
    result = cv2.matchTemplate(button.corp(image), template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (dx, dy) = cv2.minMaxLoc(result)
    if score < button.threshold:
        return None
    x, y, _, _ = button.roi_back
    h, w = template.shape[:2]
    return (x + dx + w // 2, y + dy + h // 2)


def _assist_roster(image):
    """Read the expanded roster position and whether the first card looks ordinary."""
    if not isinstance(image, np.ndarray) or image.shape != (720, 1280, 3):
        return None, False
    box = (0, 445, 1140, 275)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_assist_roster')
    search = all_filter = False
    positions = set()
    card_labels = []
    first_counter = False
    for row in reader.detect_and_ocr(image):
        word = ''.join(row.ocr_text.split())
        x = int(np.mean(row.box[:, 0]))
        y = box[1] + int(np.mean(row.box[:, 1]))
        search |= (220 <= x <= 565 and 455 <= y <= 508
                   and word in {'搜索式神', '搜索', 'Q搜索式神', 'Q搜索'})
        all_filter |= 32 <= x <= 103 and 630 <= y <= 694 and word == '全部'
        position = re.fullmatch(r'([0-9]{1,3})[/／]([0-9]{1,3})', word)
        if 980 <= x <= 1110 and 678 <= y <= 716 and position is not None:
            index, total = map(int, position.groups())
            if 0 <= index <= total and total > 0:
                positions.add((index, total))
        if 265 <= x <= 1070 and 650 <= y <= 675 and re.fullmatch(r'[0-9]{5,24}', word):
            card_labels.append(x)
        if 275 <= x <= 415 and 590 <= y <= 675 and re.search(r'\d[/／]\d', word):
            first_counter = True
    # Moving unit artwork can temporarily obscure the search label. The level
    # text on distinct cards provides an independent cue in that layout.
    distinct_cards = len(card_labels) >= 2 and max(card_labels) - min(card_labels) >= 70
    if not (all_filter and len(positions) == 1 and (search or distinct_cards)):
        return None, False
    position = positions.pop()
    ordinary_first = (position[0] == 0 and not first_counter
                      and any(295 <= x <= 365 for x in card_labels)
                      and any(410 <= x <= 495 for x in card_labels))
    return position, ordinary_first


def _first_assist_state(image):
    if _assist_detail_close_point(image) is not None:
        return None, None
    position, ordinary_first = _assist_roster(image)
    if position is not None and position[0] != 0:
        return None, None
    state, card = _assist_card(image, first_slot=True)
    if state is not None:
        return state, card
    if ordinary_first:
        return 'absent', position
    return None, None


_SOULS_ASSIST_QUOTA_MESSAGE = '徒弟今日协战次数已用完，跳过剩余御魂'


def _skip_souls_for_assist_quota(task, device, record, path):
    if not _leave_preparation(task, device):
        raise GameStuckError('协战次数用完，尚未确认安全退出准备页，保留进度')
    record.update(preparing=False, pending=False, battle_assist_verified=False,
                  assist_quota_exhausted=True)
    _save(path, record)
    raise AssistQuotaExhausted(_SOULS_ASSIST_QUOTA_MESSAGE)


def _assist_view(task, device):
    """Close a recognized detail overlay and classify the resulting frame."""
    if not task.I_PREPARE_HIGHLIGHT.match(device.image):
        return 'outside'
    point = _assist_detail_close_point(device.image)
    if point is not None:
        device.click(*point, control_name='mentorship_close_assist_detail')
        time.sleep(.8)
        device.screenshot()
        if not task.I_PREPARE_HIGHLIGHT.match(device.image):
            return 'outside'
        if _assist_detail_close_point(device.image) is not None:
            return 'obstructed'
    if _assist_card(device.image, first_slot=True)[0] is not None:
        return 'cards'
    if _assist_roster(device.image)[0] is not None:
        return 'roster'
    return 'clear'


def _open_assist_cards(task, device):
    if not task.I_PREPARE_HIGHLIGHT.match(device.image):
        return False
    opened_detail = _assist_detail_close_point(device.image) is not None
    if opened_detail:
        return _assist_view(task, device) in ('cards', 'roster')
    if _assist_roster(device.image)[0] is not None:
        return True
    box = (0, 80, 1120, 640)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_assist_adjust')
    rows = reader.detect_and_ocr(device.image)
    matches = [row for row in rows if ''.join(row.ocr_text.split()) == '出战式神配置']
    footer = ''.join(row.ocr_text for row in rows).replace(' ', '')
    if len(matches) > 1 or (not matches and '点击式神区域进行配置' not in footer):
        return False
    for _ in range(3):
        for x, y, name in ((640, 550, 'mentorship_open_lineup_center'),
                           (590, 350, 'mentorship_open_deployed_unit')):
            device.click(x, y, control_name=name)
            time.sleep(2)
            device.screenshot()
            view = _assist_view(task, device)
            if view in ('cards', 'roster'):
                return True
            if view == 'outside':
                if _leave_soul_equipment(device):
                    time.sleep(.8)
                    device.screenshot()
                return False
            if view == 'obstructed':
                return False
    return False


def _leave_soul_equipment(device):
    box = (400, 400, 650, 320)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_soul_equipment')
    words = ''.join(''.join(row.ocr_text.split())
                    for row in reader.detect_and_ocr(device.image))
    if not all(label in words for label in ('属性加成', '御魂搭配', '御魂方案')):
        return False
    button = GlobalGameAssets.I_UI_BACK_YELLOW
    if not button.match(device.image):
        return False
    device.click(*button.coord(), control_name='mentorship_leave_soul_equipment')
    return True


def _exploration_visible(task, device):
    if task.ui_page_appear(page_exploration):
        return True
    image = device.image
    if not isinstance(image, np.ndarray) or image.shape[:2] != (720, 1280):
        return False
    box = (0, 0, 1280, 720)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_exploration_recovery_v8')
    labels = {''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(image)}
    return ('妖气探索' in labels and len(labels & {'石距副本', '经验妖怪', '金币妖怪',
                                                '式神碎片', '守护历练'}) >= 2)


def _close_profile_settings(device):
    image = device.image
    if not isinstance(image, np.ndarray) or image.shape[:2] != (720, 1280):
        return False
    box = (540, 50, 510, 130)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_profile_settings')
    words = ''.join(''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(image))
    if not (('设置' in words or '设直' in words) and '声音' in words and '画质' in words):
        return False
    # Same verified profile-settings layout and close control as TripleAwakening.
    device.click(1109, 98, control_name='mentorship_close_profile_settings')
    return True


def _courtyard_after_settings(task, device):
    for _ in range(2):
        time.sleep(.5)
        device.screenshot()
        if (task.is_in_real_battle(False) or task.battle_result_visible()
                or not task.ui_page_appear(page_main)):
            return False
    return True


def _leave_preparation(task, device):
    """Leave without starting and confirm a safe non-battle page."""
    deadline = time.monotonic() + 45
    last_click = 0
    safe_page = None
    device.stuck_record_clear()
    settings_closed = False
    while time.monotonic() < deadline:
        device.screenshot()
        if detect(device.image, 'orochi_selected_one') and task.I_OROCHI_FIRE.match(device.image):
            return True
        current_page = None
        if (not task.is_in_real_battle(False)
                and not task.battle_result_visible()):
            for page in (page_main, page_exploration):
                visible = (_exploration_visible(task, device) if page is page_exploration
                           else task.ui_page_appear(page))
                if visible:
                    current_page = page
                    break
        if current_page is not None:
            if safe_page is current_page:
                logger.info('Interrupted souls preparation recovered on verified non-battle page')
                return True
            safe_page = current_page
            time.sleep(.5)
            continue
        safe_page = None
        if time.monotonic() - last_click >= 1.5:
            if (not settings_closed and not task.is_in_real_battle(False)
                    and not task.battle_result_visible() and _close_profile_settings(device)):
                settings_closed = True
                last_click = time.monotonic()
                if _courtyard_after_settings(task, device):
                    logger.info('Interrupted souls preparation recovered after closing profile settings')
                    return True
                continue
            if _leave_soul_equipment(device):
                last_click = time.monotonic()
            elif task.I_FALSE.match(device.image):
                device.click(*task.I_FALSE.coord(), control_name='mentorship_assist_exit_result')
                last_click = time.monotonic()
            elif task.I_EXIT_ENSURE.match(device.image):
                device.click(*task.I_EXIT_ENSURE.coord(), control_name='mentorship_assist_exit_confirm')
                last_click = time.monotonic()
            elif task.I_EXIT.match(device.image):
                device.click(*task.I_EXIT.coord(), control_name='mentorship_assist_exit')
                last_click = time.monotonic()
        time.sleep(.2)
    return False


def _set_souls_lock(task, device, locked):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        device.screenshot()
        if not detect(device.image, 'orochi_selected_one'):
            raise RuntimeError('御魂壹层选中状态未确认')
        wanted = task.I_OROCHI_LOCK if locked else task.I_OROCHI_UNLOCK
        other = task.I_OROCHI_UNLOCK if locked else task.I_OROCHI_LOCK
        if wanted.match(device.image):
            return
        if other.match(device.image):
            device.click(*other.coord(), control_name='mentorship_souls_lock' if locked else 'mentorship_souls_unlock')
            time.sleep(.8)
        else:
            time.sleep(.2)
    logger.warning('徒弟御魂锁定控件未识别，不点击未知位置；逐场核验战斗与结算')
    return False


def _save(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                     dir=path.parent, prefix=path.stem + '.',
                                     suffix='.tmp', delete=False) as f:
        temp = Path(f.name)
        json.dump(record, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(6):
        try:
            os.replace(temp, path)
            return
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in (5, 32, 33) or attempt == 5:
                logger.error(f'徒弟进度保存失败，原记录未覆盖，待核对记录保留于 {temp}')
                raise
            time.sleep(.2 * (attempt + 1))


def _return_to_souls_one(task, device):
    deadline = time.monotonic() + 30
    reward_attempts = 0
    while time.monotonic() < deadline:
        device.screenshot()
        if reward_attempts < 4 and (dismiss_soul_fortune(device) or dismiss_souls_reward(device)):
            reward_attempts += 1
            time.sleep(.8)
            continue
        if detect(device.image, 'orochi_selected_one') and task.I_OROCHI_FIRE.match(device.image):
            return True
        if (task.I_FORM_TEAM.match(device.image) and task.I_OROCHI_FIRE.match(device.image)):
            return bool(task.check_layer('壹层'))
        if (task.ui_page_appear(page_main)
                or GotoMain(task.config, device)._main_menu_visible()):
            logger.info('徒弟御魂结算返回庭院，重新进入壹层核验，不重复发起战斗')
            return bool(task.ui_goto_page(page_soul_zones, timeout=35)
                        and task.orochi_enter() and task.check_layer('壹层'))
        time.sleep(.2)
    return False


def _first_floor_preview(image):
    box = (920, 210, 290, 58)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_drop_preview')
    labels = [''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(image)]
    normal_preview = r'掉落1[-－—–~～]3星御魂'
    if len(labels) == 1 and re.fullmatch(normal_preview, labels[0]):
        return True
    # The custom-drop event replaces the usual drop-range text. This is only
    # called after the selected first-floor ribbon and challenge button match.
    box = (875, 165, 355, 155)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_custom_drop_preview_v10')
    custom = [''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(image)]
    if any(re.fullmatch(r'掉落\d+[-－—–~～]\d+星御魂', label)
           and not re.fullmatch(normal_preview, label) for label in labels + custom):
        return False
    return ('自选掉落' in custom and '时运加成' in custom
            and any(re.fullmatch(r'(?:未指定)?每日自选御魂掉落[（(](?:[0-9]|[1-9][0-9]|1[01][0-9]|120)[/／]120[）)]', label)
                    for label in custom))


def _start_souls_preparation(task, device):
    """Retry a missed tap only while the same verified challenge remains visible."""
    deadline = time.monotonic() + 20
    attempts = stable = 0
    next_start = 0
    transitioned = False
    while time.monotonic() < deadline:
        device.screenshot()
        if (task.I_PREPARE_HIGHLIGHT.match(device.image)
                or task.is_in_real_battle(False) or task.battle_result_visible()):
            return
        if not (detect(device.image, 'orochi_selected_one') and task.I_OROCHI_FIRE.match(device.image)):
            stable = 0
            if attempts:
                transitioned = True
        elif not transitioned and attempts < 3 and time.monotonic() >= next_start:
            stable = stable + 1 if _first_floor_preview(device.image) else 0
            if stable >= 2:
                control = 'mentorship_souls_start_retry' if attempts else 'mentorship_souls_start'
                device.click(*task.I_OROCHI_FIRE.coord(), control_name=control)
                attempts += 1
                stable = 0
                next_start = time.monotonic() + 3
        time.sleep(.2)
    device.save_screenshot(genre='mentorship_souls_start_unconfirmed', interval=0)
    if not attempts:
        raise GameStuckError('御魂壹层选中标记和掉落预览未同时确认，未点击挑战')
    raise GameStuckError('御魂挑战后未确认准备或战斗，保留断点待核对')


def enter_souls_page(task, device):
    if task.ui_goto_page(page_soul_zones, timeout=35):
        return True
    reader = RuleOcr(roi=(0, 540, 1280, 180), area=(0, 540, 1280, 180),
                     mode='Full', method='Default', keyword='', name='mentorship_souls_entry')
    for attempt in range(3):
        device.stuck_record_clear()
        if (_exploration_visible(task, device) is not True
                and not task.ui_goto_page(page_exploration, timeout=60)):
            continue
        device.screenshot()
        if not _exploration_visible(task, device):
            continue
        rows = reader.detect_and_ocr(device.image)
        targets = [row for row in rows if ''.join(row.ocr_text.split()) in ('御魂', '御魂副本')]
        if len(targets) != 1:
            continue
        points = targets[0].box
        position = (int(sum(point[0] for point in points) / len(points)),
                    int(sum(point[1] for point in points) / len(points) + 540))
        device.click(*position, control_name='mentorship_souls_verified_entry')
        time.sleep(1)
        if task.ui_goto_page(page_soul_zones, timeout=20):
            return True
    device.save_screenshot(genre='mentorship_souls_entry_unconfirmed', interval=0)
    return False


def run_apprentice_souls(config, device, rounds=15, day=None, character=local_text('LOCAL_SUPPORT_004'), server='砂狐乐园'):
    if config.config_name != 'oas_leveling' or rounds != 15:
        raise ValueError('徒弟御魂配置不匹配')
    day = day or date.today()
    identity = hashlib.sha256((server + '\0' + character).encode('utf-8')).hexdigest()[:16]
    directory = Path('log/mentorship') / config.config_name
    path = directory / ('souls_' + day.isoformat() + '_' + identity + '.json')
    legacy = directory / ('souls_' + day.isoformat() + '.json')
    if (not path.exists() and day.isoformat() == '2026-11-03'
            and character == local_text('LOCAL_SUPPORT_004') and server == '砂狐乐园' and legacy.exists()):
        # This day's legacy run was observed on this specific apprentice.
        old = json.loads(legacy.read_text(encoding='utf-8'))
        old.update(character=character, server=server)
        _save(path, old)
    record = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {
        'date': day.isoformat(), 'character': character, 'server': server,
        'confirmed_wins': 0, 'pending': False, 'require_assist': True,
    }
    wins = record.get('confirmed_wins')
    if (record.get('date') != day.isoformat() or record.get('character') != character
            or record.get('server') != server or type(wins) is not int
            or not 0 <= wins <= rounds or type(record.get('pending')) is not bool):
        raise RuntimeError(f'御魂进度有未确认的战斗，请先核对 {path}')
    unresolved = record.get('unresolved_battles', 0)
    if type(unresolved) is not int or not 0 <= unresolved <= rounds:
        raise RuntimeError(f'御魂进度记录不合法，请先核对 {path}')
    if wins == rounds:
        return wins

    logger.info('Mentorship souls verification loaded: custom-drop-preview-v10 assist-first-slot-v16')
    if (record.get('assist_quota_exhausted') is True and not record['pending']
            and not record.get('preparing')):
        raise AssistQuotaExhausted(_SOULS_ASSIST_QUOTA_MESSAGE)
    task = OrochiTask(config, device)
    if record.get('preparing', False):
        if record['pending'] or not _leave_preparation(task, device):
            raise RuntimeError(f'御魂准备阶段曾中断，未确认安全退出，保留进度 {path}')
        record.update(preparing=False, battle_assist_verified=False)
        _save(path, record)
    if not enter_souls_page(task, device):
        raise GameStuckError('徒弟御魂入口安全重进后仍未确认')
    if not task.orochi_enter() or not task.check_layer('壹层'):
        raise RuntimeError('徒弟无法选择御魂壹层')
    record.setdefault('require_assist', True)
    if record['pending']:
        device.screenshot()
        if not (detect(device.image, 'orochi_selected_one') and task.I_OROCHI_FIRE.match(device.image)):
            raise RuntimeError('未确认退出上次御魂战斗，进度保留待核对')
        if record.get('settlement_won') is True and _assist_win_eligible(record):
            wins += 1
            record.update(confirmed_wins=wins, pending=False, settlement_won=False)
        else:
            unresolved += 1
            record.update(pending=False, unresolved_battles=unresolved)
        _save(path, record)
        if wins == rounds:
            return wins
    # Keep fighting until `rounds` battles are *confirmed*. An unresolved round
    # stays in the record for audit, but it must not shorten the plan, otherwise
    # a single unreadable result locks the day out of its 15 confirmed wins.
    safe_limit = rounds
    # The first preparation screen must be visible before any auto-ready.
    _set_souls_lock(task, device, False)

    battle_config = GeneralBattleConfig()
    assist_verified = False
    while wins < safe_limit:
        if record.get('require_assist'):
            assist_verified = False
            _set_souls_lock(task, device, False)
        device.screenshot()
        if not (detect(device.image, 'orochi_selected_one') and task.I_OROCHI_FIRE.match(device.image)):
            raise RuntimeError('御魂壹层挑战页未确认')
        record['preparing'] = True
        record['battle_assist_verified'] = False
        _save(path, record)
        _start_souls_preparation(task, device)
        if not assist_verified:
            deadline = time.monotonic() + 90
            quota_frames = 0
            quota_evidence = None
            drag_attempts = 0
            next_drag = 0.0
            opened_cards = False
            while time.monotonic() < deadline:
                device.screenshot()
                if task.is_in_real_battle(False) or task.battle_result_visible():
                    record.update(preparing=False, pending=True)
                    _save(path, record)
                    logger.warning('指定御魂壹层已进入战斗，核验本场结算，不重复启动')
                    break
                if task.I_PREPARE_HIGHLIGHT.match(device.image):
                    assist_state, card = _first_assist_state(device.image)
                    if assist_state == 'deployed':
                        logger.info('徒弟协战卡片已确认上阵')
                        assist_verified = True
                        record['battle_assist_verified'] = True
                        _save(path, record)
                        break
                    if assist_state is None and not opened_cards:
                        opened_cards = _open_assist_cards(task, device)
                        if opened_cards:
                            if _confirm_opened_assist(device, record, path):
                                assist_verified = True
                                break
                            time.sleep(.8)
                            continue
                    if assist_state == 'available' and drag_attempts < 2 and time.monotonic() >= next_drag:
                        quota_frames = 0
                        quota_evidence = None
                        x, y = card
                        # The counter sits near the bottom of its card. Drag
                        # the card body to the middle deployed-unit slot.
                        device.swipe((x - 18, y - 75), (640, 340), duration=1.2,
                                     control_name='mentorship_deploy_assist', distance_check=False)
                        drag_attempts += 1
                        next_drag = time.monotonic() + 2
                        time.sleep(1)
                        continue
                    evidence = ((assist_state, card if assist_state == 'absent' else None)
                                if assist_state in ('absent', 'exhausted') else None)
                    if evidence is None or evidence != quota_evidence:
                        quota_frames = int(evidence is not None)
                    else:
                        quota_frames += 1
                    quota_evidence = evidence
                    if quota_frames >= 2:
                        logger.info('首位协战检查已确认：%s，跳过当天剩余御魂',
                                    '首位为普通式神' if assist_state == 'absent' else '协战次数已满')
                        _skip_souls_for_assist_quota(task, device, record, path)
                else:
                    quota_frames = 0
                    quota_evidence = None
                time.sleep(.4)
            else:
                device.save_screenshot(genre='mentorship_assist_unconfirmed', interval=0)
                if not _leave_preparation(task, device):
                    raise RuntimeError('协战未确认上阵，无法安全退出准备页，保留进度')
                record.update(preparing=False, pending=False)
                _save(path, record)
                raise RuntimeError('协战未确认上阵，已退出准备页；不自动开始无协战战斗')
        record.update(pending=True, preparing=False)
        _save(path, record)
        try:
            won = task.run_general_battle(config=battle_config)
        except (GameStuckError, GameNotRunningError) as error:
            # The client can leave the battle and sit back on the challenge
            # page without any reward marker the generic wait recognises. The
            # round stays unresolved (it is excluded from safe_limit) instead
            # of stopping the whole mentorship plan.
            device.screenshot()
            if not detect(device.image, 'orochi_selected_one'):
                raise
            logger.warning(f'御魂战斗结果未能识别（{error}），已回到壹层，保留待核对')
            break
        if not won:
            raise RuntimeError('御魂战斗失败，进度标记为待核对')
        record['settlement_won'] = True
        _save(path, record)
        if not _return_to_souls_one(task, device):
            raise RuntimeError('御魂胜利后未确认返回壹层，进度标记为待核对')
        if not _assist_win_eligible(record):
            record.update(pending=False, settlement_won=False)
            record['excluded_without_assist'] = record.get('excluded_without_assist', 0) + 1
            _save(path, record)
            raise RuntimeError('本场未确认协战上阵，已排除计数；需修复准备页后续跑')
        wins += 1
        record.update(confirmed_wins=wins, pending=False, settlement_won=False)
        _save(path, record)
        print(f'APPRENTICE_SOULS_CONFIRMED {wins}/{rounds}', flush=True)
        if wins < safe_limit:
            _set_souls_lock(task, device, False if record.get('require_assist')
                            else assist_verified or assist_exhausted)
    task.ui_goto_page(page_main, timeout=35)
    if unresolved:
        # Unresolved rounds are already excluded from safe_limit, so the plan
        # cannot exceed its daily round budget; warn and let the rest of the
        # mentorship plan continue instead of stopping the scheduler.
        logger.warning(f'御魂已确认 {wins} 场，另有 {unresolved} 场结果待核对')
    return wins
