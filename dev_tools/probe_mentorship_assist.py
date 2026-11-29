import asyncio
import json
import subprocess
import psutil
import time
from pathlib import Path

import numpy as np
from PIL import Image

from module.config.config import Config
from module.atom.ocr import RuleOcr
from tasks.TripleAwakening.device import TeamDevice
from tasks.TripleAwakening.script_task import MANAGER
from tasks.Mentorship.ownership import worker_state, verify_apprentice_idle


def connect():
    assert asyncio.run(worker_state(22288, 'oas1')) == 0
    verify_apprentice_idle('oas_leveling', 'oas1')
    config = Config('oas_leveling')
    settings = config.model.script.device
    inventory = json.loads(subprocess.check_output(
        [str(MANAGER), 'info', '-v', 'all'], creationflags=subprocess.CREATE_NO_WINDOW))
    matches = [item for item in inventory.values()
               if item.get('name') == settings.handle and item.get('is_android_started')]
    assert len(matches) == 1
    info = matches[0]
    settings.serial = str(info['adb_host_ip']) + ':' + str(info['adb_port'])
    arguments = psutil.Process(info['pid']).cmdline()
    settings.emulatorinfo_name = arguments[arguments.index('--vm') + 1]
    settings.screenshot_method = 'ADB'
    settings.control_method = 'ADB'
    settings.adb_restart = False
    settings.emulator_window_minimize = False
    return config, TeamDevice(config, info)


def capture(device, name):
    time.sleep(.8)
    device.screenshot()
    Image.fromarray(device.image).save(Path('log/screenshots') / (name + '.png'))


if __name__ == '__main__':
    config, device = connect()
    device.screenshot()
    box = (950, 480, 210, 240)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_adjust_souls_mode')
    rows = reader.detect_and_ocr(device.image)
    labels = [row for row in rows if ''.join(row.ocr_text.split()) in ('调整', '御魂', '调整御魂')]
    assert ''.join(row.ocr_text for row in labels) == '调整御魂'
    points = np.concatenate([row.box for row in labels])
    position = (950 + int(points[:, 0].mean()), 480 + int(points[:, 1].mean()))
    device.click(*position, control_name='mentorship_toggle_souls_mode')
    capture(device, 'mentorship_toggle_verified')
