"""Local, bounded failure handoff. No GUI actions, uploads or auto-repair."""
from collections import deque
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import time
import traceback
import uuid

from filelock import FileLock

ROOT = Path(__file__).resolve().parents[2]
REPORT_ROOT = ROOT / 'log' / 'repair'
COOLDOWN_SECONDS = 1800

# Readable Chinese names: the notification reader should not need task ids.
TASK_NAMES = {
    'SixRealms': '六道之门', 'Mentorship': '师徒', 'FindJade': '悬赏协作',
    'WantedQuests': '悬赏', 'KekkaiActivation': '结界卡激活',
    'KekkaiUtilize': '结界卡寄养', 'RyouToppa': '寮突破', 'AreaBoss': '地域鬼王',
    'Hunt': '狩猎战', 'BondlingFairyland': '契灵之境', 'GroupedAwakening': '集体觉醒',
    'GuildQuickParticipation': '寮任务', 'GotoMain': '回庭院', 'EyeAwakening': '觉醒',
    'SoulsTidy': '御魂整理', 'Restart': '重启游戏', 'NewbieLeveling': '新号升级',
    'TripleAwakening': '三重觉醒', 'GuildBanquet': '寮宴会',
    'Startup': '脚本启动',
}

ERROR_CAUSES = {
    'GameTooManyClickError': '同一按钮反复点击没有反应（页面卡住或识别错误）',
    'GameBlackScreenError': '截图全黑，模拟器画面没有正常输出',
    'GameClientUpdateRequired': '游戏客户端需要更新',
    'GameSessionExpiredError': '账号在其它设备登录，当前会话被顶掉',
    'GameNotRunningError': '游戏不在前台运行（被关闭或切到后台）',
    'GameStuckError': '页面在限定时间内没有出现预期变化（卡住或识别失败）',
    'GamePageUnknownError': '无法识别当前页面',
    'GameBugError': '游戏进入异常状态',
    'RequestHumanTakeover': '需要人工处理（配置或运行环境问题）',
    'ScriptError': '任务流程或配置错误',
    'EmulatorNotRunningError': '模拟器未运行',
    'TimeoutError': '等待超时，任务长时间没有进展',
    'ConnectionError': '网络或设备连接失败',
    'OSError': '系统或设备读写失败',
    'NameError': '代码错误：使用了未定义的名称',
    'AttributeError': '代码错误：对象缺少预期属性',
    'TypeError': '代码错误：参数类型或数量不匹配',
    'KeyError': '代码错误：缺少预期字段',
    'IndexError': '代码错误：数据越界',
    'ValueError': '数据或配置值不合法',
}

# Frequent concrete messages, translated once so the push says what broke.
MESSAGE_HINTS = (
    (r'Soul preset panel disappeared', '选御魂预设时面板消失，无法确认已选中预设'),
    (r'Login connection to server failed', '登录时连不上区服，需要重新切号'),
    (r'Login entry did not respond', '登录页“进入游戏”连续多次没有响应'),
    (r'Too many click for a button', '同一个按钮反复点击后页面没有变化'),
    (r'Wait too long', '页面等待过久仍没有出现预期变化'),
    (r'无法确认退出房间', '无法确认已经退出房间，可能残留准备界面'),
    (r'无法打开.*式神录', '无法打开式神录界面'),
)

REASON_ACTIONS = {
    'recovery_exhausted': '本轮已跳过，稍后自动重试；其他任务继续运行',
    'task_stopped': '该任务已中止并跳过本轮；其他任务继续运行',
    'protected_stop': '该任务已保护性停止；其他任务继续运行',
    'code_exception': '需要修改代码；已跳过本轮，其他任务继续运行',
    'watchdog_restart': '脚本长时间无响应，已重启脚本进程；游戏未关闭',
    'relogin_failed': '重新登录失败；已跳过该任务，其他任务继续运行',
    'scheduler_exhausted': '连续失败；已延后该任务，其他任务继续运行',
    'process_exit': '脚本进程异常退出，请检查错误包和日志',
    'startup_or_scheduler_exception': '脚本启动或调度异常，请检查错误包和日志',
}


def task_display_name(command):
    return TASK_NAMES.get(command or '', command or 'Startup')


def describe_error(error, message=None):
    """One Chinese sentence a non-developer can act on."""
    name = type(error).__name__
    message = str(error) if message is None else message
    cause = ERROR_CAUSES.get(name)
    for pattern, hint in MESSAGE_HINTS:
        if re.search(pattern, message, re.IGNORECASE):
            # The raw line below still carries the class name; keep this plain.
            return hint
    if name == 'GameTooManyClickError' and 'button:' in message:
        button = message.split('button:')[-1].strip()
        return '按钮 “' + button + '” 反复点击没有反应' + ('（' + cause + '）' if cause else '')
    return cause or '未归类的异常，具体见错误包里的 traceback'


def build_notification(command, stage, error, *, reason, attempts, recoveries=(),
                       retry_at=None, disposition='', folder_name='', message=None):
    """Markdown-friendly message: one fact per bullet, no internal ids only."""
    display = task_display_name(command)
    restarts = [r for r in recoveries
                if isinstance(r, dict) and r.get('kind') == 'game_restart']
    recovered = any(r.get('recovered') for r in restarts)
    message = str(error) if message is None else message
    raw = ' '.join(message.split())[:200]
    lines = ['**' + display + ' 本轮失败，已跳过**', '']
    if stage and stage not in (command, ''):
        lines.append('- 卡在哪：' + display + ' · ' + stage)
    else:
        lines.append('- 卡在哪：' + display)
    lines.append('- 什么问题：' + describe_error(error, message))
    lines.append('- 原始错误：' + type(error).__name__ + ': ' + raw)
    if restarts:
        lines.append('- 已尝试：重启游戏 ' + str(len(restarts)) + ' 次' +
                     ('，仍未恢复' if not recovered else '，曾短暂恢复'))
    lines.append('- 后续处理：' + (disposition or REASON_ACTIONS.get(
        reason, '已跳过本轮；其他任务继续运行')))
    if retry_at is not None:
        lines.append('- 下次重试：' + retry_at.strftime('%m-%d %H:%M'))
    if folder_name:
        lines.append('- 错误包：Backend/log/repair/' + folder_name)
    lines.append('- 排错：回到豆包说“处理最新错误”')
    return display + ' 失败，已跳过', '\n'.join(lines)


def atomic_json(path, data):
    path = Path(path)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def secrets_from_config(config_name, root=ROOT):
    """Read credentials only to remove them; never include raw config in reports."""
    secrets = []
    try:
        data = json.loads((Path(root) / 'config' / (config_name + '.json')).read_text(encoding='utf-8'))
        def walk(value, key=''):
            if isinstance(value, dict):
                for k, v in value.items():
                    walk(v, str(k))
            elif isinstance(value, list):
                for v in value:
                    walk(v, key)
            elif isinstance(value, str):
                if re.search(r'token|password|secret|api.?key|cookie|authorization', key, re.I):
                    if value:
                        secrets.append(value)
                if key == 'notify_config':
                    import yaml
                    for item in yaml.safe_load_all(value):
                        if isinstance(item, dict):
                            walk(item)
        walk(data)
    except Exception:
        pass
    return secrets


def redact(text, secrets=()):
    text = str(text)
    for secret in sorted(set(secrets), key=len, reverse=True):
        if secret:
            text = text.replace(secret, '[REDACTED]')
    # Also covers rich tracebacks and one-line YAML/JSON representations.
    return re.sub(
        r"(?i)(\b(?:token|password|secret|api[_-]?key|cookie|authorization)\b[\"']?\s*[:=]\s*[\"']?)([^\s,;\"'\\}\]]+)",
        r'\1[REDACTED]', text)


def log_tail(path, max_bytes=192 * 1024):
    """Bound the read even when a daily log is hundreds of MB."""
    try:
        with Path(path).open('rb') as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read(max_bytes)
        if size > max_bytes:
            data = data.partition(b'\n')[2]
        return data.decode('utf-8', errors='replace')
    except (OSError, TypeError):
        return ''


def build_report(config_name, command, error, *, stage='', reason='recovery_exhausted',
                 attempts=0, recoveries=(), images=(), log_path=None, notifier=None,
                 root=REPORT_ROOT, secret_values=(), now=None, retry_at=None,
                 disposition=''):
    """Always save evidence; deduplicate only accepted notifications for 30 min.

    PNGs are LOCAL originals and may contain game nicknames. They are never sent
    to the notification provider. No config file or credential is copied.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    now = time.time() if now is None else now
    stamp = datetime.fromtimestamp(now).strftime('%Y%m%d_%H%M%S')
    safe_config = re.sub(r'[^\w.-]', '_', config_name)[:80]
    safe_command = re.sub(r'[^\w.-]', '_', command or 'Startup')[:80]
    folder = root / (stamp + '_' + safe_config + '_' + safe_command + '_' + uuid.uuid4().hex[:8])
    folder.mkdir()
    message = redact(str(error), secret_values)
    trace = redact(''.join(traceback.format_exception(type(error), error, error.__traceback__)), secret_values)
    normalized = re.sub(r'0x[0-9a-fA-F]+', '0xADDR', message)
    fingerprint = hashlib.sha256((config_name + '\n' + command + '\n' + type(error).__name__ + '\n' + normalized).encode()).hexdigest()
    manifest = {
        'schema_version': 1, 'created_at': datetime.fromtimestamp(now).isoformat(timespec='seconds'),
        'config': config_name, 'task': command or 'Startup', 'stage': redact(stage, secret_values),
        'reason': reason, 'error_type': type(error).__name__, 'error': message,
        'failed_invocations': attempts, 'recoveries': list(recoveries),
        'retry_at': str(retry_at) if retry_at is not None else '',
        'disposition': disposition,
        'fingerprint': fingerprint, 'folder': str(folder.resolve()),
        'screenshots': [], 'evidence_errors': [],
        'notification': {'status': 'not_attempted'},
        'privacy': 'Logs redacted; original game screenshots stay local and may contain nicknames.',
        'repair_prompt': '处理最新错误' + ('（' + config_name + '）'),
    }
    (folder / 'traceback.txt').write_text(trace, encoding='utf-8')
    (folder / 'log_tail.txt').write_text(redact(log_tail(log_path), secret_values), encoding='utf-8')
    try:
        import cv2
        import numpy as np
        for i, image in enumerate(list(images)[-3:]):
            if not isinstance(image, np.ndarray) or image.size == 0:
                continue
            try:
                if image.ndim != 3 or image.shape[2] != 3:
                    raise ValueError('Expected RGB screenshot')
                ok, buffer = cv2.imencode('.png', cv2.cvtColor(image, cv2.COLOR_RGB2BGR))
                if not ok:
                    raise ValueError('PNG encoding failed')
                name = 'failure_' + str(i + 1) + '.png'
                buffer.tofile(str(folder / name))
                manifest['screenshots'].append(name)
            except Exception as exc:
                manifest['evidence_errors'].append('Screenshot: ' + type(exc).__name__)
    except ImportError:
        manifest['evidence_errors'].append('Screenshot dependencies unavailable')
    manifest_path = folder / 'report.json'
    atomic_json(manifest_path, manifest)
    with FileLock(str(root / '.notification.lock'), timeout=10):
        state_path = root / 'notification_state.json'
        try:
            state = json.loads(state_path.read_text(encoding='utf-8'))
            if not isinstance(state, dict):
                state = {}
        except (OSError, ValueError):
            state = {}
        accepted_at = state.get(fingerprint)
        if isinstance(accepted_at, (float, int)) and 0 <= now - accepted_at < COOLDOWN_SECONDS:
            manifest['notification'] = {'status': 'deduplicated', 'cooldown_seconds': COOLDOWN_SECONDS}
        elif notifier is None:
            manifest['notification'] = {'status': 'unavailable'}
        else:
            title, content = build_notification(
                command, manifest['stage'], error, reason=reason, attempts=attempts,
                recoveries=recoveries, retry_at=retry_at, disposition=disposition,
                folder_name=folder.name, message=message)
            try:
                accepted = notifier.push(title=title, content=content)
                manifest['notification'] = {'status': 'request_accepted' if accepted else 'failed_or_disabled',
                                            'delivery_confirmed': False}
                if accepted:
                    state = {k: v for k, v in state.items() if isinstance(v, (float, int)) and now - v < 86400}
                    state[fingerprint] = now
                    atomic_json(state_path, state)
            except Exception as exc:
                manifest['notification'] = {'status': 'failed', 'error_type': type(exc).__name__}
        atomic_json(manifest_path, manifest)
        pointer = {'report': str(manifest_path.resolve()), 'config': config_name, 'task': command or 'Startup',
                   'created_at': manifest['created_at'], 'notification': manifest['notification']}
        atomic_json(root / ('latest_' + safe_config + '.json'), pointer)
        atomic_json(root / 'latest.json', pointer)
    return manifest


def report_script_failure(script, command, error, *, reason='recovery_exhausted',
                          retry_at=None, disposition=''):
    """Best effort: do not instantiate a missing Device during failure handling."""
    from module.logger import logger
    values = vars(script)
    config_name = values.get('config_name', 'unknown')
    secret_values = secrets_from_config(config_name)
    config = values.get('config')
    notifier = None
    if config is not None:
        try:
            notifier = config.notifier
        except Exception:
            pass
    if notifier is None:
        try:
            from module.notify.notify import Notifier
            raw = json.loads((ROOT / 'config' / (config_name + '.json')).read_text(encoding='utf-8'))
            policy = raw.get('script', {}).get('error', {})
            notifier = Notifier(policy.get('notify_config', ''), enable=policy.get('notify_enable', False))
            notifier.config_name = config_name
        except Exception:
            pass
    images = list(values.get('_failure_images', {}).get(command, ()))
    device = values.get('device')
    if not images and device is not None:
        image = vars(device).get('image')
        if image is not None:
            images.append(image)
    failures = values.get('_task_failures', {}).get(command, {})
    try:
        result = build_report(config_name, command, error,
                              stage=failures.get('stage', values.get('_active_stage', command)),
                              reason=reason, attempts=failures.get('attempts', 1),
                              recoveries=failures.get('recoveries', []), images=images,
                              log_path=getattr(logger, 'log_file', None), notifier=notifier,
                              secret_values=secret_values, retry_at=retry_at,
                              disposition=disposition)
        logger.warning('Local repair report saved: %s; notification=%s', result['folder'], result['notification']['status'])
        return result
    except Exception as exc:
        # Do not let diagnostics replace the original failure.
        try:
            logger.error('Repair report could not be saved: %s', type(exc).__name__)
        except Exception:
            pass
        return None
