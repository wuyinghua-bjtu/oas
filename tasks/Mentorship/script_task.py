"""Daily two-device mentorship task for OAS1."""
from module.config.local_values import local_text
import json
import importlib
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import psutil
from module.config.config import Config
from module.device.app_control import AppControl
from module.exception import (ScriptEnd, TaskEnd, GameSessionExpiredError,
                             GameNotRunningError, GameStuckError, GamePageUnknownError)
from module.logger import logger
from module.atom.ocr import RuleOcr
from tasks.base_task import BaseTask
from tasks.TripleAwakening.device import TeamDevice
from tasks.TripleAwakening.script_task import MANAGER, Participant
from tasks.GroupedAwakening.session_guard import install_login_expiry_guard
from tasks.FindJade.script_task import ScriptTask as FindJade
from tasks.Mentorship import battle_pair, daily_device, vision, apprentice_souls
importlib.reload(vision)
importlib.reload(battle_pair)
importlib.reload(apprentice_souls)
importlib.reload(daily_device)
run_verified_daily = daily_device.run_verified_daily
logger.info('Mentorship souls reloaded: selected-floor-preview-v9')
logger.info('Mentorship settlement loaded: %s', battle_pair.FEATURE_RECOVERY_VERSION)
from tasks.Mentorship.apprentice_souls import AssistQuotaExhausted, NoAssistShikigami
from tasks.Mentorship.navigation import leave_activity_menu
from tasks.Mentorship.vision import detect
from tasks.GameUi.page import page_login
from tasks.Mentorship.battle_pair import clear_verified_statistics
from tasks.Mentorship.ownership import ApprenticeUnavailable, acquire_apprentice, resume_apprentice
from tasks.Restart.login import LoginHandler
from tasks.GotoMain.script_task import ScriptTask as GotoMain
from tasks.Mentorship.settlement import dismiss_souls_reward, dismiss_assistant_privacy, dismiss_phone_binding, dismiss_soul_fortune


def mentorship_courtyard_visible(image, navigation):
    if navigation._main_menu_visible():
        return True
    shape = getattr(image, 'shape', None)
    if not isinstance(shape, tuple) or shape[:2] != (720, 1280):
        return False
    profile_box = (0, 0, 340, 110)
    profile = RuleOcr(roi=profile_box, area=profile_box, mode='Full', method='Default',
                      keyword='', name='mentorship_collapsed_profile').detect_and_ocr(image)
    levels = [row for row in profile if row.ocr_text.strip().isdigit()
              and 1 <= int(row.ocr_text.strip()) <= 60
              and 0 <= sum(float(point[0]) for point in row.box) / len(row.box) <= 60
              and 15 <= sum(float(point[1]) for point in row.box) / len(row.box) <= 65]
    names = [row for row in profile if 2 <= len(''.join(row.ocr_text.split())) <= 12
             and not row.ocr_text.strip().isdigit()
             and 125 <= sum(float(point[0]) for point in row.box) / len(row.box) <= 245
             and 25 <= sum(float(point[1]) for point in row.box) / len(row.box) <= 57]
    if len(levels) != 1 or len(names) != 1:
        return False
    lantern_box = (650, 110, 630, 320)
    lanterns = RuleOcr(roi=lantern_box, area=lantern_box, mode='Full', method='Default',
                       keyword='', name='mentorship_courtyard_lanterns').detect_and_ocr(image)
    labels = {''.join(row.ocr_text.split()) for row in lanterns}
    return {'探索', '召唤'} <= labels


def wait_for_connection(device, wait=45):
    box = (350, 230, 580, 260)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_connection')
    deadline = time.monotonic() + wait
    while True:
        device.screenshot()
        text = ''.join(''.join(str(row.ocr_text).split())
                       for row in reader.detect_and_ocr(device.image))
        if '正在连接' not in text:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(2)


class ScriptTask(BaseTask):
    def run(self, activities=None):
        if self.config.config_name != 'oas1':
            raise ScriptEnd('师徒任务只支持 oas1')
        directory = Path('log/mentorship/oas1')
        directory.mkdir(parents=True, exist_ok=True)
        suffix = '_selected' if activities is not None else ''
        path = directory / (datetime.now().strftime('%Y-%m-%d') + suffix + '.json')
        state = {'status': '运行中', 'updated_at': datetime.now().isoformat(timespec='seconds')}
        if activities is not None:
            state['activities'] = list(activities)
        def save():
            temp = path.with_suffix('.tmp')
            temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(path)
        save()
        guarded = []
        apprentice_paused = False
        try:
            options = self.config.model.mentorship.mentorship_config
            apprentice_name = options.apprentice_name.strip()
            apprentice_server = options.apprentice_server.strip()
            if not apprentice_name or not apprentice_server:
                raise RuntimeError('请填写徒弟角色名和服务器')
            state.update(apprentice=apprentice_name, server=apprentice_server)
            save()
            try:
                apprentice_paused = acquire_apprentice('oas_leveling', self.config.config_name)
            except ApprenticeUnavailable as error:
                target = datetime.now() + timedelta(minutes=30)
                state.update(status='已延后', reason=str(error),
                             next_run=target.isoformat(timespec='seconds'),
                             updated_at=datetime.now().isoformat(timespec='seconds'))
                save()
                logger.warning(f'师徒设备不可用，延后30分钟，继续后续任务：{error}')
                self.set_next_run('Mentorship', server=False, finish=True, target=target)
                return
            inventory = json.loads(subprocess.check_output(
                [str(MANAGER), 'info', '-v', 'all'], creationflags=subprocess.CREATE_NO_WINDOW))
            configs, devices = [], []
            for profile in ('oas1', 'oas_leveling'):
                config = Config(profile)
                settings = config.model.script.device
                # Resolve the emulator from the profile's own handle. Hard-coding
                # the name once picked a clone instance that held the same
                # apprentice account, so the two clients kicked each other off.
                title = settings.handle
                matches = [item for item in inventory.values()
                           if item.get('name') == title and item.get('is_android_started')]
                if len(matches) != 1:
                    raise RuntimeError(title + ' 未开机或窗口不唯一')
                info = matches[0]
                settings.handle = title
                settings.serial = f"{info['adb_host_ip']}:{info['adb_port']}"
                args = psutil.Process(info['pid']).cmdline()
                settings.emulatorinfo_name = args[args.index('--vm') + 1]
                settings.screenshot_method, settings.control_method = 'ADB', 'ADB'
                settings.adb_restart = settings.emulator_window_minimize = False
                device = TeamDevice(config, info)
                guarded.append((device, install_login_expiry_guard(device, title)))
                configs.append(config)
                devices.append(device)
            accounts = [a for a in configs[1].find_jade.sup_account_list
                        if a.character == apprentice_name and a.svr == apprentice_server and a.is_valid()
                        and a.account and a.apple_or_android]
            if len(accounts) != 1:
                raise RuntimeError(f'{apprentice_server} 的 {apprentice_name} 必须在小号列表中有唯一有效的安卓账号')
            for device in devices:
                clear_verified_statistics(device, apprentice_name)
            for index, expected in enumerate((local_text('LOCAL_SUPPORT_'), apprentice_name)):
                player = Participant(configs[index], devices[index])
                player.step('师徒角色核对', 120)
                devices[index].stuck_record_clear()
                devices[index].click_record_clear()
                devices[index].screenshot()
                if detect(devices[index].image, 'guard_entry') and not leave_activity_menu(devices[index]):
                    raise RuntimeError('无法离开妖气探索')
                actual = self.read_identity(player, devices[index])
                if index == 0 and actual is None and player.ui_page_appear(page_login):
                    LoginHandler(configs[index], devices[index]).login_with_deadline(
                        timeout=120, label='mentorship')
                    actual = self.read_identity(player, devices[index], recover_game=False)
                if index == 1 and actual != expected:
                    player.step('切换指定徒弟', 300)
                    switched = self.switch_apprentice(player, devices[index], accounts[0])
                    if not switched:
                        raise RuntimeError('无法切换指定徒弟')
                    player.step('切号后核对徒弟', 150)
                    actual = self.read_identity(player, devices[index], recover_game=False)
                if actual != expected:
                    devices[index].save_screenshot(genre='mentorship_identity_unrecognized', interval=0)
                    if actual is None:
                        raise GameStuckError('师徒庭院身份尚未确认，不能判定角色不符')
                    raise RuntimeError(f'角色不符：预期 {expected}，实际 {actual}')
            run_verified_daily(configs[0], devices[0], devices[1], apprentice_name,
                               apprentice_config=configs[1], apprentice_server=apprentice_server,
                               activities=activities)
            state.update(status='完成', updated_at=datetime.now().isoformat(timespec='seconds'))
            save()
        except (GameNotRunningError, GameStuckError, GameSessionExpiredError,
                GamePageUnknownError) as error:
            target = datetime.now() + timedelta(minutes=30)
            state.update(status='已延后', reason=str(error),
                         next_run=target.isoformat(timespec='seconds'),
                         updated_at=datetime.now().isoformat(timespec='seconds'))
            save()
            logger.warning(f'师徒恢复仍未确认，延后30分钟并继续后续任务：{error}')
            self.set_next_run('Mentorship', server=False, finish=True, target=target)
            if activities is not None:
                raise TaskEnd('Mentorship')
            return
        except AssistQuotaExhausted as error:
            # In-game "assist uses exhausted" is a normal daily limit, not a
            # broken task: record it, do not alert, keep the scheduler alive.
            state.update(status='已跳过', reason=str(error),
                         updated_at=datetime.now().isoformat(timespec='seconds'))
            save()
            logger.warning('师徒：%s；继续后续任务', error)
        except NoAssistShikigami as error:
            state.update(status='已跳过', reason=str(error), updated_at=datetime.now().isoformat(timespec='seconds'))
            save()
            try:
                self.config.notifier.push(title='师徒任务已跳过',
                                          content=f'徒弟：{apprentice_name}\n原因：{error}\n将继续执行后续任务。')
            except Exception:
                logger.exception('师徒缺少协战通知发送失败')
        except Exception as error:
            state.update(status='出错', reason=str(error) or type(error).__name__, updated_at=datetime.now().isoformat(timespec='seconds'))
            save()
            logger.exception(error)
            raise ScriptEnd('师徒任务停止：' + str(error)) from error
        finally:
            for device, original in guarded:
                device.screenshot = original
            if apprentice_paused:
                resume_apprentice('oas_leveling')
        if activities is not None:
            raise TaskEnd('Mentorship')
        now = datetime.now()
        target = (now + timedelta(days=1)).replace(hour=0, minute=30, second=0, microsecond=0)
        self.set_next_run('Mentorship', server=False, finish=True, target=target)
        raise TaskEnd('Mentorship')

    def switch_apprentice(self, player, device, account):
        for attempt in range(3):
            try:
                device.screenshot()
                GotoMain(player.config, device)._cancel_exit_dialog()
                if FindJade.switch_support_account(player, account):
                    return True
            except (GameNotRunningError, GameStuckError, GameSessionExpiredError,
                    GamePageUnknownError) as error:
                logger.warning(f'徒弟切号失败（{error}），第 {attempt + 1}/3 次')
            if attempt < 2:
                device.stuck_record_clear()
                device.click_record_clear()
                player.step('切换指定徒弟重试', 300)
                actual = self.read_identity(player, device, recover_game=True, wait=60)
                if isinstance(account.character, str) and actual == account.character:
                    logger.info('徒弟切号重试前已核对目标角色，继续师徒任务')
                    return True
        return False

    def read_identity(self, player, device, recover_game=True, wait=120):
        """Read the courtyard nickname, recovering a closed client or login page.

        The emulator itself is never stopped: a closed client is only relaunched,
        and a client sitting on the login page is reported as unknown so the
        caller can switch to the configured account.
        """
        name = device.config.script.device.handle
        game_relaunches = 0
        for attempt in range(2):
            if not device.app_is_running():
                if not recover_game or game_relaunches >= 1:
                    logger.warning(f'{name}: 游戏未运行，无法核对角色')
                    return None
                logger.warning(f'{name}: 游戏未在前台，重新启动游戏')
                # TeamDevice forbids app_start as a team-task guard, but the
                # mentorship flow has to relaunch only the game client; the
                # emulator itself is never stopped.
                AppControl.app_start(device)
                game_relaunches += 1
                deadline = time.monotonic() + wait
                while time.monotonic() < deadline:
                    time.sleep(2)
                    try:
                        device.screenshot()
                    except GameStuckError:
                        pass
                    if device.app_is_running():
                        break
                else:
                    logger.warning(f'{name}: 启动游戏后仍未进入前台')
                    return None
                time.sleep(3)
            try:
                if not wait_for_connection(device, wait=min(wait, 45)):
                    if not recover_game or game_relaunches >= 1:
                        logger.warning(f'{name}: 网络连接超时，保留未确认身份')
                        return None
                    logger.warning(f'{name}: 连接等待超时，仅重启游戏后重新核对')
                    device.stuck_record_clear()
                    device.click_record_clear()
                    AppControl.app_stop(device)
                    AppControl.app_start(device)
                    game_relaunches += 1
                    LoginHandler(player.config, device).login_with_deadline(
                        timeout=120, label='mentorship')
                    continue
                device.screenshot()
                for reward_attempt in range(4):
                    if not (dismiss_phone_binding(device) or dismiss_soul_fortune(device) or dismiss_assistant_privacy(device)
                            or dismiss_souls_reward(device)):
                        break
                    time.sleep(.8)
                    device.screenshot()
                box = (400, 190, 480, 525)
                reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                                 keyword='', name='mentorship_new_feature')
                words = ''.join(row.ocr_text for row in reader.detect_and_ocr(device.image)).replace(' ', '')
                if battle_pair.FeatureNotice.visible(words):
                    battle_pair.FeatureNotice().dismiss(device, reader)
                if player.ui_page_appear(page_login):
                    logger.warning(f'{name}: 游戏停在登录页，交给切号处理')
                    return None
                navigation = GotoMain(player.config, device)
                shape = getattr(device.image, 'shape', None)
                if not (isinstance(shape, tuple) and shape[:2] == (720, 1280)
                        and mentorship_courtyard_visible(device.image, navigation)):
                    try:
                        navigation.run()
                    except TaskEnd:
                        pass
                device.screenshot()
                if not mentorship_courtyard_visible(device.image, navigation):
                    logger.warning(f'{name}: 未确认庭院，不读取角色名')
                    return None
                reader = RuleOcr(roi=(110, 20, 225, 45), area=(110, 20, 225, 45),
                                 mode='Full', method='Default', keyword='',
                                 name='mentorship_courtyard_nickname')
                previous = None
                deadline = time.monotonic() + min(wait, 30)
                while time.monotonic() < deadline:
                    player.screenshot()
                    if not mentorship_courtyard_visible(device.image, navigation):
                        previous = None
                        time.sleep(.4)
                        continue
                    rows = [''.join(str(row.ocr_text).split())
                            for row in reader.detect_and_ocr(device.image)]
                    names = [text for text in rows if 2 <= len(text) <= 12
                             and not text.isdigit()
                             and text not in {'活动总览', '活动', '探索', '组队', '阴阳寮',
                                              '商店', '好友', '式神录', '阴阳术', '设置'}]
                    current = names[0] if len(names) == 1 else None
                    if current is not None and current == previous:
                        return current
                    previous = current
                    time.sleep(.4)
                logger.warning(f'{name}: 庭院昵称未稳定核验')
                return None
            except GameNotRunningError as error:
                logger.warning(f'{name}: 读取角色名失败（游戏未运行）：{error}')
                recover_game = True
                continue
            except GameStuckError as error:
                logger.warning(f'{name}: 读取角色名失败：{error}')
                return None
        return None
