"""Check the assigned Android window before a grouped account or battle action."""
import re
import time

from adbutils.errors import AdbError
from module.exception import GameStuckError, RequestHumanTakeover
from module.logger import logger
from tasks.GroupedAwakening.errors import BattleRecoveryUnsafe


READINESS_VERSION = 'group-device-readiness-v3'
PACKAGE = 'com.netease.onmyoji'
_DISPLAY = re.compile(r'\s*Display:\s+mDisplayId=(\d+)\b')
_FOCUS = re.compile(r'\s*mFocusedApp=(.*)')
_COMPONENT = re.compile(r'\bu\d+\s+([\w.]+)/[\w.$]+')
_LAUNCHERS = {'app.lawnchair', 'com.android.launcher', 'com.android.launcher3'}


class GroupDeviceNotReady(GameStuckError):
    def __init__(self, title, reason):
        self.title = title
        super().__init__(f'{title}：{reason}')


def _shell(device, title, args, service, timeout=5, *, retry_window_read=False):
    serial = device.serial if retry_window_read else None
    delays = (0.5, 1.0, None) if retry_window_read else (None,)
    for delay in delays:
        if retry_window_read and device.serial != serial:
            raise GroupDeviceNotReady(title, 'ADB 设备绑定在窗口核对时变化')
        try:
            return device.adb_shell(args, timeout=timeout)
        except (AdbError, OSError) as error:
            interrupted = isinstance(error, ConnectionResetError) or (
                isinstance(error, AdbError) and str(error).strip().casefold() in ('closed', 'device offline'))
            if delay is None or not interrupted:
                raise GroupDeviceNotReady(title, service + '未响应（' + type(error).__name__ + '）') from error
            logger.warning('%s %s 的 ADB 窗口读取中断，重读原设备', READINESS_VERSION, title)
            time.sleep(delay)


def group_game_display(device, title, *, launcher_ok=False):
    """Require the unique game display or an explicitly allowed launcher."""
    if device.package != PACKAGE:
        raise GroupDeviceNotReady(title, '分组觉醒游戏包名不匹配')
    output = _shell(device, title, ['dumpsys', '-t', '3', 'window', 'displays'],
                    'Android 窗口服务', retry_window_read=True)
    display = None
    focused_packages = set()
    matches = set()
    for line in output.splitlines():
        panel = _DISPLAY.match(line)
        if panel:
            display = int(panel[1])
        focus = _FOCUS.fullmatch(line)
        if display is None or focus is None:
            continue
        component = _COMPONENT.search(focus[1])
        if component:
            focused_packages.add(component[1])
            if component[1] == PACKAGE:
                matches.add(display)
    if len(matches) > 1:
        raise GroupDeviceNotReady(title, '多个 Android 显示同时聚焦同一游戏')
    if 'DUMP TIMEOUT' in output.upper():
        raise GroupDeviceNotReady(title, 'Android 窗口服务未响应')
    if not focused_packages:
        raise GroupDeviceNotReady(title, 'Android 窗口服务未返回可核实的前台应用')
    if matches:
        return next(iter(matches))
    if launcher_ok and focused_packages <= _LAUNCHERS:
        return None
    raise GroupDeviceNotReady(title, '没有已核实的游戏显示屏')


def verify_team_devices(titles, players, inventory):
    """Read all bindings before the first account switch or battle recovery."""
    if not (len(titles) == len(players) == len(inventory)):
        raise GroupDeviceNotReady('全队', '分组窗口、参与者和设备数不一致')
    serials = set()
    for title, player, info in zip(titles, players, inventory):
        device = player.device
        expected = f"{info['adb_host_ip']}:{info['adb_port']}"
        if (device.serial != expected or device.config.script.device.handle != title
                or expected in serials):
            raise GroupDeviceNotReady(title, '设备序列号或窗口与分组配置不一致')
        serials.add(expected)
        group_game_display(device, title, launcher_ok=True)


def bind_game_display(device, title):
    """Use a verified display for the task and restore the worker on exit."""
    attributes = vars(device)
    missing = object()
    previous = attributes.get('active_app_display_id', missing)

    def active_display():
        try:
            return group_game_display(device, title)
        except GroupDeviceNotReady as error:
            raise RequestHumanTakeover(str(error)) from error

    attributes.pop('_screencap_display_cache', None)
    device.active_app_display_id = active_display

    def restore():
        attributes.pop('_screencap_display_cache', None)
        if previous is missing:
            attributes.pop('active_app_display_id', None)
        else:
            device.active_app_display_id = previous

    return restore


def ensure_group_game(device, title):
    """Bring up only the verified game, and verify the window before proceeding."""
    if group_game_display(device, title, launcher_ok=True) is not None:
        return
    action = ['-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER']
    resolved = _shell(device, title, ['cmd', 'package', 'resolve-activity', '--brief', *action, PACKAGE],
                      'Android 应用管理服务')
    entries = {line.strip() for line in resolved.splitlines()
               if re.fullmatch(re.escape(PACKAGE) + r'/[A-Za-z0-9_.$]+', line.strip())}
    if len(entries) != 1:
        raise GroupDeviceNotReady(title, '无法唯一确认游戏启动入口')
    # Do not use -W or replay a command whose acknowledgement timed out.
    result = _shell(device, title, ['am', 'start', *action, '-n', entries.pop()], '游戏启动命令')
    if ('Error' in result or 'Exception' in result or not result.startswith('Starting: Intent')):
        raise GroupDeviceNotReady(title, 'Android 未接受游戏启动命令')
    for attempt in range(6):
        if group_game_display(device, title, launcher_ok=True) is not None:
            logger.info('%s 已核实指定窗口的游戏前台：%s', READINESS_VERSION, title)
            return
        if attempt < 5:
            time.sleep(2)
    raise GroupDeviceNotReady(title, '游戏启动后仍未进入指定窗口前台')


def verify_round_checkpoint(entry, windows=None):
    if not entry.get('battle_in_progress'):
        if any(key in entry for key in ('active_round', 'battle_phase', 'pending_round')):
            raise BattleRecoveryUnsafe('战斗状态与待结算场次不一致，保留战斗证据')
        return
    if entry.get('battle_phase') != 'fighting':
        raise BattleRecoveryUnsafe('挑战提交结果待核对，禁止再次挑战或切换账号')
    if type(entry.get('active_round')) is not int or entry['active_round'] != entry['completed'] + 1:
        raise BattleRecoveryUnsafe('中断场次与已完成场次不一致，保留战斗证据')
    if windows is None or 'pending_round' not in entry:
        return
    pending = entry['pending_round']
    if (not isinstance(pending, dict) or type(pending.get('round')) is not int
            or pending['round'] != entry['active_round']
            or any(not isinstance(pending.get(key), dict) or set(pending[key]) != set(windows)
                   or any(type(value) is not bool for value in pending[key].values())
                   for key in ('won', 'settled'))
            or any(pending['settled'][window] and not pending['won'][window] for window in windows)):
        raise BattleRecoveryUnsafe('待结算证据与本场或设备不符，保留战斗证据')
