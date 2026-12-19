import asyncio
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.request import urlopen

import cv2
import numpy as np
import psutil
import websockets
import yaml
from module.server.worker_pause import require_generation


class DisplayUnavailable(RuntimeError):
    """The current frame has no unambiguous display. Never tap using the old one."""


class TowerDevice:
    def __init__(self, config):
        self.profile = config.config_name
        self.path = Path('config') / (self.profile + '.json')
        self.settings = json.loads(self.path.read_text(encoding='utf-8'))['script']['device']
        self.serial = self.settings['serial']
        self.package = self.settings['package_name']
        self.adb = Path('toolkit/Lib/site-packages/adbutils/binaries/adb.exe').resolve()
        self.display = None
        self.verify_device()
        if self.package == 'auto':
            output = self.run('shell', 'pm', 'list', 'packages').decode('utf-8')
            packages = [line.removeprefix('package:').strip() for line in output.splitlines()
                        if line.startswith('package:') and any(label in line for label in ('onmyoji', 'yys'))]
            if len(packages) != 1:
                raise RuntimeError('无法唯一识别游戏包名；请在设备配置明确指定')
            self.package = packages[0]

    def run(self, *arguments):
        attempts = 3 if arguments in (('get-state',), ('shell', 'pm', 'list', 'packages')) else 1
        for attempt in range(attempts):
            try:
                return subprocess.check_output([str(self.adb), '-s', self.serial, *arguments],
                                               timeout=15, stderr=subprocess.PIPE,
                                               creationflags=subprocess.CREATE_NO_WINDOW)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                if attempt == attempts - 1:
                    raise
                time.sleep(1)

    def verify_device(self):
        current = json.loads(self.path.read_text(encoding='utf-8'))['script']['device']
        if current != self.settings:
            raise RuntimeError('设备配置发生变化，停止点击')
        if self.run('get-state').strip() != b'device':
            raise RuntimeError('设备不在线；不会启动或重启模拟器')

    def active_display(self):
        output = self.run('shell', 'dumpsys', 'window', 'displays').decode('utf-8')
        matches = set()
        display = None
        for line in output.splitlines():
            if re.match(r'\s*Display:', line):
                found = re.search(r'\bmDisplayId\s*=\s*(\d+)\b', line)
                display = int(found.group(1)) if found else None
            elif display is not None and re.match(r'\s*mFocusedApp\s*=', line):
                component = re.search(r'\bu\d+\s+([^\s/]+)/[^\s}]+', line)
                if component and component.group(1) == self.package:
                    matches.add(display)
        if len(matches) != 1:
            raise DisplayUnavailable(f'游戏焦点画面数量为 {len(matches)}，未确认唯一显示器')
        return matches.pop()

    def screenshot(self):
        self.verify_device()
        display = self.active_display()
        if self.display is not None and display != self.display:
            raise RuntimeError('游戏显示器发生变化，停止操作')
        output = self.run('shell', 'dumpsys', 'display').decode('utf-8')
        physical = set()
        for viewport in re.findall(r'DisplayViewport\{([^}]*)\}', output):
            logical = re.search(r'\bdisplayId\s*=\s*(\d+)\b', viewport)
            identifier = re.search(r"""\buniqueId\s*=\s*['"]local:(\d+)['"]""", viewport)
            if logical and int(logical[1]) == display and identifier:
                physical.add(identifier[1])
        if len(physical) != 1:
            raise DisplayUnavailable('无法唯一确定游戏截图显示器')
        raw = self.run('exec-out', 'screencap', '-d', physical.pop(), '-p')
        if raw.startswith(b'[Warning] Multiple displays were found'):
            position = raw.find(b'\x89PNG\r\n\x1a\n')
            if position >= 0:
                raw = raw[position:]
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape[:2] != (720, 1280):
            raise RuntimeError('游戏截图必须为1280×720；不会调整模拟器窗口')
        self.display = display
        return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

    def click(self, point, *, pause=None, generation=None, worker_generation=0):
        self.verify_device()
        self.require_exclusive()
        if self.active_display() != self.display:
            raise RuntimeError('游戏显示器发生变化，取消本次点击')
        arguments = ('shell', 'input', '-d', str(self.display), 'tap', str(point[0]), str(point[1]))
        if pause is None:
            require_generation(worker_generation)
            self.run(*arguments)
            return
        command = [str(self.adb), '-s', self.serial, *arguments]
        with pause.action(generation):
            require_generation(worker_generation)
            child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
        with child:
            try:
                out, err = child.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
                raise
            if child.returncode:
                raise subprocess.CalledProcessError(child.returncode, command, out, err)

    def require_exclusive(self):
        for process in psutil.process_iter(['pid', 'name', 'cmdline']):
            if process.pid == psutil.Process().pid:
                continue
            if not (process.info['name'] or '').lower().startswith('python'):
                continue
            command = process.info['cmdline']
            if command is None:
                raise RuntimeError('无法核对其他Python进程占用，取消点击')
            if any(Path(argument).name == '爬塔300.py' for argument in command):
                raise RuntimeError('独立爬塔脚本仍在运行；请先停止，避免争抢设备')
        root = Path('config')
        port = int(yaml.safe_load((root / 'deploy.yaml').read_text(encoding='utf-8'))
                   ['Deploy']['Webui']['WebuiPort'])
        with urlopen(f'http://127.0.0.1:{port}/config_list', timeout=5) as response:
            profiles = json.load(response)
        owners = []
        for profile in profiles:
            if not isinstance(profile, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', profile):
                raise RuntimeError('配置列表无效，无法检查设备占用')
            if profile in (self.profile, 'template'):
                continue
            raw = json.loads((root / (profile + '.json')).read_text(encoding='utf-8'))
            other = raw.get('script', {}).get('device')
            if other is None:
                continue
            shared = any(self.settings.get(key) and self.settings[key] == other.get(key)
                         for key in ('serial', 'handle', 'emulatorinfo_name'))
            task = raw.get('running_task')
            paired = task == 'Mentorship'
            if task in ('TripleAwakening', 'GroupedAwakening'):
                from tasks.TripleAwakening.script_task import WINDOWS
                paired = self.settings.get('handle') in WINDOWS
            if shared or paired:
                owners.append(profile)

        async def check():
            for profile in owners:
                async with websockets.connect(f'ws://127.0.0.1:{port}/ws/{profile}', open_timeout=5) as socket:
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        message = json.loads(await asyncio.wait_for(socket.recv(), 5))
                        if 'state' in message:
                            if message['state'] != 0:
                                raise RuntimeError(profile + '仍在运行，取消点击')
                            break
                    else:
                        raise RuntimeError('无法确认脚本占用，取消点击')
        asyncio.run(check())
