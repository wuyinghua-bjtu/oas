
from module.logger import logger
from module.atom.ocr import RuleOcr
from module.exception import GameStuckError
import time
from tasks.SixRealms.moon_sea.skills import MoonSeaSkills


class MoonSeaL102(MoonSeaSkills):
    def confirm_imitation_prompt(self):
        box = (350, 230, 580, 280)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_imitation_confirm')
        rows = reader.detect_and_ocr(self.device.image)
        text = ''.join(row.ocr_text for row in rows).replace(' ', '')
        if '是否将技能' not in text or '仿造' not in text:
            return False
        buttons = [row for row in rows if row.ocr_text.replace(' ', '') in ('确定', '确认')]
        if len(buttons) != 1:
            return False
        points = buttons[0].box
        center_x = box[0] + sum(point[0] for point in points) / len(points)
        center_y = box[1] + sum(point[1] for point in points) / len(points)
        if not (640 <= center_x <= 880 and 350 <= center_y <= 490):
            return False
        self.device.click(int(center_x), int(center_y), control_name='six_realms_imitation_confirm')
        return True

    def run_l102(self):
        logger.hr('Start Island battle')
        logger.info('Island 102')
        is_imitation = None
        deadline = time.monotonic() + 30
        while 1:
            if time.monotonic() >= deadline:
                raise GameStuckError('六道神秘岛入口30秒内未确认')
            self.screenshot()
            if self.appear(self.I_COIN_RIGHT_TOP):
                is_imitation = False
                break
            if self.appear(self.I_IMITATE):
                is_imitation = True
                break
        if not is_imitation:
            logger.info('Transfer skill')
            logger.info('Do not transfer skill and exit')
            deadline = time.monotonic() + 30
            while 1:
                if time.monotonic() >= deadline:
                    raise GameStuckError('六道神秘岛退出超过30秒')
                self.screenshot()
                if self.in_main():
                    break
                if self.appear_then_click(self.I_UI_UNCHECK, interval=0.5):
                    continue
                if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1.5):
                    continue
                if self.appear_then_click(self.I_UI_CONFIRM, interval=1.5):
                    continue
                if self.appear_then_click(self.I_BACK_EXIT, interval=3):
                    continue
            logger.info('Finish Island 102')
            return
        self.imitate()

    def imitate(self):
        # 仿造
        logger.info('Imitate')
        cnt_imitate = 0
        imitation_succeeded = False
        selected = False
        next_submit = 0.0
        deadline = time.monotonic() + 60
        while 1:
            if time.monotonic() >= deadline:
                raise GameStuckError('六道仿造60秒内未返回地图，触发恢复')
            self.screenshot()
            if self.appear(self.I_IMITATE_SUCCESS):
                imitation_succeeded = True
            if self.in_main():
                break
            if self.confirm_imitation_prompt():
                continue
            if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                continue
            if cnt_imitate >= 3:
                logger.info('Finish Imitate Fail')
                logger.info('The most possible reason is that the skill is max level')
                exit_deadline = time.monotonic() + 20
                while 1:
                    if time.monotonic() >= exit_deadline:
                        raise GameStuckError('六道仿造重试后20秒内未退出')
                    self.screenshot()
                    if self.in_main():
                        break
                    if self.confirm_imitation_prompt():
                        continue
                    if self.appear_then_click(self.I_BACK_EXIT, interval=2):
                        continue
                break
            if not selected and self.appear_then_click(self.I_IMITATE_1, interval=2.5):
                selected = True
                next_submit = time.monotonic() + 1
                continue
            if selected and time.monotonic() >= next_submit and self.appear_then_click(self.I_IMITATE, interval=2):
                cnt_imitate += 1
                next_submit = time.monotonic() + 5
                continue
        if imitation_succeeded:
            self.cnt_skill101 = min(5, self.cnt_skill101 + 1)
        logger.info(f'Skill 101 level: {self.cnt_skill101}')
        logger.info('Finish Imitate')


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = MoonSeaL102(c, d)
    t.screenshot()

    t.run_l102()
