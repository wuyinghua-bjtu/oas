import json
from pathlib import Path
import time
from filelock import FileLock

from module.exception import TaskEnd
from module.logger import logger
from tasks.Tower300.battle_loop import BattleLoop
from tasks.Tower300.device import DisplayUnavailable, TowerDevice
from tasks.Tower300.handoff import consume_handoff
from tasks.Tower300.invitations import TowerInvitations
from tasks.Tower300.vision import Recognition


class ScriptTask:
    def __init__(self, config, device):
        self.config = config
        self.device = device
        self.current_count = 0
        self.stage = 'Tower300'

    def run(self):
        with FileLock('log/tower300-' + self.config.config_name + '.lock', timeout=0):
            self._run()

    def _run(self):
        rounds = self.config.tower_300.tower_300_settings.rounds
        loop = BattleLoop(rounds)
        invitations = TowerInvitations()
        vision = Recognition()
        self.device = TowerDevice(self.config)
        self.device.require_exclusive()
        loop.completed = consume_handoff(self.config.config_name, self.device.settings, rounds)
        self.current_count = loop.completed
        if loop.completed:
            logger.info('爬塔300接续已结算进度 %s/%s，等待重新确认页面', loop.completed, rounds or '无限')
        lost_frames = 0
        cancelled_clicks = 0
        logger.info(f'爬塔300启动，目标局数：{rounds or "无限"}，协作处理 tower-invite-v1')
        while True:
            raw = json.loads((Path('config') / (self.config.config_name + '.json')).read_text(encoding='utf-8'))
            if not raw.get('tower_300', {}).get('scheduler', {}).get('enable', False):
                logger.info('爬塔300开关关闭，停止；游戏和模拟器保持不变')
                raise TaskEnd
            try:
                image = self.device.screenshot()
            except DisplayUnavailable as error:
                lost_frames += 1
                loop.reset_observation()
                invitations.reset_observation()
                if lost_frames >= 8:
                    raise RuntimeError('连续 8 次无法确认爬塔画面，保留未确认场次，不自动重登') from error
                logger.warning('爬塔画面暂不可用（%s/8），仅重新截图：%s', lost_frames, error)
                time.sleep(1)
                continue
            if lost_frames:
                logger.info('爬塔画面已恢复，重新进行双帧确认')
                lost_frames = 0
            policy = raw.get('global_game', {}).get('emergency', {}).get(
                'friend_invitation', self.config.global_game.emergency.friend_invitation)
            invitation = invitations.step(image, policy)
            if invitation is not None:
                loop.reset_observation()
                decision = None if invitation == invitations.WAIT else invitation
            else:
                challenge, ended = vision.observe(image)
                decision = loop.step(challenge, ended, time.monotonic())
            if loop.completed != self.current_count:
                self.current_count = loop.completed
                logger.info(f'爬塔300已结算 {self.current_count}/{rounds or "无限"}')
            if decision is not None:
                action, point = decision
                self.stage = 'Tower300/' + action
                if action == 'stop':
                    self.config.tower_300.scheduler.enable = False
                    self.config.save()
                    logger.info(f'爬塔300完成 {self.current_count} 局，回到准备界面停止')
                    raise TaskEnd
                try:
                    self.device.click(point)
                except DisplayUnavailable as error:
                    # Only pre-input focus checks raise this exception. Never
                    # repeat an input command whose outcome is uncertain.
                    cancelled_clicks += 1
                    loop.reset_observation()
                    invitations.reset_observation()
                    if cancelled_clicks >= 3:
                        raise RuntimeError('爬塔点击前连续 3 次丢失焦点，停止操作') from error
                    logger.warning('点击前无法确认画面，丢弃旧坐标，重新截图')
                    time.sleep(1)
                    continue
                cancelled_clicks = 0
                if invitation is not None:
                    invitations.confirm_action(action)
                    logger.info('爬塔300已点击协作邀请按钮 %s，等待弹窗消失', action)
                else:
                    loop.confirm_action(action, time.monotonic())
                    logger.info('点击挑战' if action == 'challenge' else
                                '关闭伤害统计结算页叉号' if action == 'close_summary' else '点击结算空白处')
            time.sleep(.5)
