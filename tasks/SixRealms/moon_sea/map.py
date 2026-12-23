import cv2
import re
import time
import numpy as np
from numpy import uint8, fromfile
from module.logger import logger
from module.exception import GameStuckError
from module.atom.ocr import RuleOcr

from tasks.base_task import BaseTask
from tasks.SixRealms.moon_sea.skills import MoonSeaSkills
from tasks.SixRealms.assets import SixRealmsAssets
from tasks.SixRealms.common import MoonSeaType
from tasks.SixRealms.oas_ocr import StoneOcr, VerticalText


def island_label(text):
    normalized = ''.join(text.split())
    if normalized == '远宁息':
        return '宁息'
    if normalized in ('嫩鏖战', '嫩塵战'):
        return '鏖战'
    if normalized == '塵战之屿':
        return '鏖战之屿'
    return normalized


class MoonSeaMap(MoonSeaSkills):
    map_ocr = StoneOcr(
        roi=(0, 0, 1280, 720),
        area=(0, 0, 1280, 720),
        mode="Full",
        method="Default",
        keyword="",
        name="map_ocr")

    @staticmethod
    def contains_any_char(string, chars):
        return not set(string).isdisjoint(set(chars))

    def decide(self) -> tuple:
        """
        这个玩意，检测不是很准
        @return: 岛屿的类型，剩余多少回合, (x，y, w, h)
        """
        self.screenshot()
        if self.boss_challenge_visible() is True:
            # 最后的boss
            return MoonSeaType.island106, 0, (0, 0, 0, 0)
        isl_type = MoonSeaType.island100
        isl_roi = (0, 0, 0, 0)
        isl_num = 0
        results = self.map_ocr.detect_and_ocr(image=self.device.image)
        rx1, ry1, rw, rh = self.O_OCR_MAP.roi
        rx2, ry2 = rx1 + rw, ry1 + rh
        for result in results:
            # box 是四个点坐标 左上， 右上， 右下， 左下
            x1, y1, x2, y2 = result.box[0][0], result.box[0][1], result.box[2][0], result.box[2][1]
            w, h = x2 - x1, y2 - y1
            text = island_label(result.ocr_text)

            if self.contains_any_char(result.ocr_text, chars='回合国') and \
                    (x1 > 1000 and y1 + h < 300):
                # if text[1].isdigit():
                #     isl_num = int(text[:2])
                # elif text[0].isdigit():
                #     isl_num = int(text[0])
                match = re.search(r'\d{1,2}', text)
                if match:
                    isl_num = int(match.group())
            if x1 < rx1 or x2 > rx2 or y1 < ry1 or y2 > ry2:
                continue
            if isl_type == MoonSeaType.island100 and self.contains_any_char(text, chars='宁息'):
                # 如果身上没有达到300块钱就不去了
                if self.appear(self.I_M_STORE):
                    continue
                isl_type = MoonSeaType.island101
                isl_roi = x1, y1, w, h
            elif isl_type == MoonSeaType.island100 and self.contains_any_char(text, chars='神秘'):
                isl_type = MoonSeaType.island102
                isl_roi = x1, y1, w, h
            elif isl_type == MoonSeaType.island100 and self.contains_any_char(text, chars='回混范'):
                isl_type = MoonSeaType.island103
                isl_roi = x1, y1, w, h
            elif isl_type == MoonSeaType.island100 and self.contains_any_char(text, chars='蜜馨屡战'):
                isl_type = MoonSeaType.island104
                isl_roi = x1, y1, w, h
            elif isl_type == MoonSeaType.island100 and self.contains_any_char(text, chars='星之'):
                isl_type = MoonSeaType.island105
                isl_roi = x1, y1, w, h
        logger.info('Island type: {}, Residue: {}, ROI: {}'.format(isl_type, isl_num, isl_roi))
        return isl_type, isl_num, isl_roi

    def enter_island(self, isl_type, isl_roi):
        if isl_type == MoonSeaType.island100:
            logger.warning('The island type was not recognized')
            logger.warning('Pick one at random, starting from the right')
            positions = (self.C_ISLAND_ENTER_1, self.C_ISLAND_ENTER_2, self.C_ISLAND_ENTER_3,
                         self.C_ISLAND_ENTER_4, self.C_ISLAND_ENTER_5, self.C_ISLAND_ENTER_6)
            deadline = time.monotonic() + 35
            attempt = 0
            while time.monotonic() < deadline:
                self.screenshot()
                if self.in_active_battle():
                    self.resume_active_battle()
                    return
                if self.island_encounter_visible() is True:
                    break
                if not self.in_main() and self.appear(self.I_BACK_EXIT):
                    break
                if self.appear_then_click(self.I_UI_CANCEL, interval=1):
                    continue
                if self.click_visible_island_label():
                    time.sleep(2)
                    continue
                self.click(positions[attempt % len(positions)], interval=2)
                attempt += 1
                time.sleep(1)
            else:
                raise GameStuckError('六道六个选岛位置重试后未确认进入，保留进度')
            logger.info('Entering island randomly')
            return
        label_x, label_y, label_width, label_height = isl_roi
        center_x = label_x + label_width / 2
        center_y = label_y + label_height / 2
        entry_y = center_y if label_height >= 60 else center_y + 70
        isl_roi = [int(center_x - 12), int(entry_y - 12), 24, 24]
        self.C_ISLAND_ENTER.roi_front = isl_roi
        deadline = time.monotonic() + 35
        while 1:
            if time.monotonic() >= deadline:
                raise GameStuckError('六道已识别岛屿35秒内未确认进入，保留进度')
            self.screenshot()
            if self.in_active_battle():
                self.resume_active_battle()
                return
            if self.island_encounter_visible() is True:
                break
            if not self.in_main() and self.appear(self.I_BACK_EXIT):
                break
            if self.click(self.C_ISLAND_ENTER, interval=2.5):
                continue
        logger.info('Entering island')
        return

    def island_encounter_visible(self):
        # Keep the full title banner in frame for the text detector.
        box = (0, 0, 450, 125)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_entered_island')
        titles = {'鏖战之屿', '鏖战之岛', '战之屿', '战之岛', '星之屿', '星之岛',
                  '神秘之屿', '神秘之岛', '宁息之屿', '宁息之岛', '混沌之屿', '混沌之岛',
                  '混池之屿', '混之屿'}
        return any(island_label(row.ocr_text) in titles
                   for row in reader.detect_and_ocr(self.device.image))

    def click_center_island_label(self):
        if self._moon_map_title_visible() is not True:
            return False
        box = (580, 350, 145, 155)
        names = {'混沌', '混沌之屿', '混沌之岛', '神秘', '神秘之屿', '神秘之岛'}
        # The animated map can obscure a label in either color rendition.
        for reader_type in (StoneOcr, VerticalText):
            reader = reader_type(roi=box, area=box, mode='Full', method='Default',
                                 keyword='', name='six_realms_center_island_label')
            candidates = [row for row in reader.detect_and_ocr(self.device.image)
                          if island_label(row.ocr_text) in names and row.score >= 0.70
                          and np.ptp(row.box[:, 1]) >= 60]
            if len(candidates) != 1:
                continue
            row = candidates[0]
            x, y = row.box.mean(axis=0) + box[:2]
            self.device.click(int(x), int(y), control_name='six_realms_verified_center_island')
            logger.info('SixRealms center island label confirmed: %s', island_label(row.ocr_text))
            return True
        return False

    def click_visible_island_label(self):
        box = (150, 150, 1000, 430)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                         keyword='', name='six_realms_island_label_fallback')
        rows = reader.detect_and_ocr(self.device.image)
        text = ''.join(row.ocr_text for row in rows)
        if '是否消耗300万相铃召唤宁息之屿' in text:
            buttons = [row for row in rows if row.ocr_text.strip() == '取消']
            if len(buttons) == 1:
                points = buttons[0].box
                self.device.click(int(box[0] + points[:, 0].mean()),
                                  int(box[1] + points[:, 1].mean()),
                                  control_name='six_realms_cancel_unexpected_summon')
            return True
        island_labels = ('战', '鏖战', '魔战', '蜜战', '混沌', '神秘', '宁息', '星',
                         '鏖战之屿', '鏖战之岛', '战之屿', '混沌之屿', '混沌之岛',
                         '神秘之屿', '神秘之岛', '宁息之屿', '宁息之岛', '星之屿', '星之岛')
        if not any(island_label(row.ocr_text) in island_labels for row in rows):
            vertical = VerticalText(roi=box, area=box, mode='Full', method='Default',
                                    keyword='', name='six_realms_vertical_island_fallback')
            rows = vertical.detect_and_ocr(self.device.image)
        if not any(island_label(row.ocr_text) in island_labels for row in rows):
            box = (0, 0, 1280, 720)
            full = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                           keyword='', name='six_realms_full_island_fallback')
            rows = full.detect_and_ocr(self.device.image)
        labels = [row for row in rows
                  if island_label(row.ocr_text) in island_labels]
        for row in sorted(labels, key=lambda item: item.box[:, 0].mean(), reverse=True):
            center_x = box[0] + row.box[:, 0].mean()
            center_y = box[1] + row.box[:, 1].mean()
            label_height = row.box[:, 1].max() - row.box[:, 1].min()
            entry_y = center_y if label_height >= 60 else center_y + 70
            if 200 <= center_x <= 1120 and 250 <= entry_y <= 550:
                self.device.click(int(center_x), int(entry_y),
                                  control_name='six_realms_visible_island_entry')
                return True
        return MoonSeaMap.click_center_island_label(self)

    def activate_store(self) -> bool:
        """
        最后打boss前面激活一次商店买东西
        @return: 有钱够就是True
        """
        logger.info('Activating store')
        self.screenshot()
        if self.appear(self.I_M_STORE) and not self.appear(self.I_M_STORE_ACTIVITY):
            logger.warning('Now you have not money to buy items')
            logger.warning('Store is not active')
            return False
        cnt_act = 0
        deadline = time.monotonic() + 30
        while 1:
            self.screenshot()
            if time.monotonic() >= deadline:
                raise GameStuckError('六道召唤宁息30秒内未确认，保留进度')
            if self.appear(self.I_UI_CONFIRM):
                self.ui_click_until_disappear(self.I_UI_CONFIRM, interval=2)
                break
            if cnt_act >= 3:
                logger.warning('Store is not active')
                return False
            if self.appear_then_click(self.I_M_STORE_ACTIVITY, interval=1.5):
                cnt_act += 1
                continue

    def entry_island_random(self, area: list = None):
        """

        :param area: 搁置
        :return:
        """
        # if not isinstance(area, list):
        #     area = list(area)
        logger.info('Entry island randomly')
        return self.enter_island(MoonSeaType.island100, (0, 0, 0, 0))


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device
    from module.base.utils import load_image

    c = Config('oas1')
    d = Device(c)
    t = MoonSeaMap(c, d)
    t.device.image = load_image(r'C:\Users\Ryland\Desktop\Desktop\34.png')

    match = re.search(r'\d{1,2}', '<17回合后迎战月读')
    if match:
        isl_num = int(match.group())
        print(isl_num)

