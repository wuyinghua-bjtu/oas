"""Explicit, one-use progress transfer after a graceful Tower300 stop."""
import hashlib
import json
from pathlib import Path
import re
import time

import psutil

from module.config.atomicwrites import atomic_write


def _binding(settings):
    raw = json.dumps(settings, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _path(profile):
    return Path('log') / f'tower300-{profile}.handoff.json'


def settled_count(log_text, rounds):
    """Only the last run and its final settled round can be transferred."""
    events = [line.rsplit('|', 1)[-1].strip() for line in log_text.splitlines()
              if re.match(r'^\d{4}-\d\d-\d\d .*?\|\s+INFO\s+\|', line)]
    last = None
    stopped = False
    for event in events:
        if event.startswith('爬塔300启动') or event == '点击挑战':
            last = None
            stopped = False
        elif event.startswith('爬塔300已结算 '):
            last = re.fullmatch(r'爬塔300已结算 (\d+)/(\d+|无限)', event)
            stopped = False
        elif event.startswith('爬塔300开关关闭'):
            stopped = True
    if not (stopped and last and last[2] == str(rounds or '无限')
            and 0 < int(last[1]) and (not rounds or int(last[1]) < rounds)):
        raise ValueError('未找到目标一致、已结算且未再挑战的正常停止记录')
    return int(last[1])


def prepare_handoff(profile, settings, rounds, previous_pid, log_text):
    """Called explicitly by maintenance after verifying the worker has exited."""
    if psutil.pid_exists(previous_pid):
        raise RuntimeError('原爬塔进程尚未退出')
    completed = settled_count(log_text, rounds)
    record = dict(profile=profile, binding=_binding(settings), rounds=rounds,
                  completed=completed, created=time.time(), previous_pid=previous_pid)
    with atomic_write(str(_path(profile)), overwrite=False, encoding='utf-8') as stream:
        json.dump(record, stream)
    return completed


def consume_handoff(profile, settings, rounds):
    """Caller holds the Tower300 lock. Ordinary manual starts still begin at zero."""
    path = _path(profile)
    if not path.exists():
        return 0
    record = json.loads(path.read_text(encoding='utf-8'))
    completed = record['completed']
    if not (record['profile'] == profile and record['binding'] == _binding(settings)
            and record['rounds'] == rounds and type(completed) is int and completed > 0
            and (not rounds or completed < rounds)
            and 0 <= time.time() - record['created'] <= 120
            and not psutil.pid_exists(record['previous_pid'])):
        raise RuntimeError('爬塔接续记录已过期或与当前进程、设备、局数不符，保留记录并停止')
    path.replace(path.with_suffix('.used.json'))
    return completed
