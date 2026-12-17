import cv2
import numpy as np

from module.atom.ocr import RuleOcr
from tasks.Component.GeneralBattle.assets import GeneralBattleAssets


class Recognition:
    def __init__(self):
        self.templates = [getattr(GeneralBattleAssets, name) for name in
                          ('I_WIN', 'I_DE_WIN', 'I_FALSE', 'I_REWARD', 'I_REWARD_STATISTICS')]
        self.challenge = RuleOcr(roi=(1080, 535, 200, 160), area=(1080, 535, 200, 160),
                                 mode='Full', method='Default', keyword='', name='tower300_challenge')
        self.footer = RuleOcr(roi=(300, 610, 680, 110), area=(300, 610, 680, 110),
                              mode='Full', method='Default', keyword='', name='tower300_continue')
        self.summary = RuleOcr(roi=(580, 150, 530, 380), area=(580, 150, 530, 380),
                               mode='Full', method='Default', keyword='', name='tower300_damage_summary')

    def find_summary_close(self, image):
        if image is None or image.shape[:2] != (720, 1280):
            return None
        texts = [''.join(row.ocr_text.split()) for row in
                 self.summary.detect_and_ocr(image, logDisplay=False)]
        if not all(any(label in text for text in texts)
                   for label in ('耗时', '本次伤害', '挑战阵容')):
            return None
        crop = image[35:110, 1135:1230].astype(np.int16)
        mask = ((crop[:, :, 0] > 150) & (crop[:, :, 2] > 100)
                & (crop[:, :, 0] > crop[:, :, 1] * 1.25)).astype(np.uint8)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
        matches = []
        for index in range(1, count):
            left, top, width, height, area = stats[index]
            if not (24 <= width <= 55 and 24 <= height <= 55 and 150 <= area <= 1400):
                continue
            component = labels[top:top + height, left:left + width] == index
            diagonal = np.arange(min(width, height))
            band = cv2.dilate(component.astype(np.uint8), np.ones((7, 7), dtype=np.uint8))
            if (band[diagonal, diagonal].mean() < .65
                    or band[diagonal, width - 1 - diagonal].mean() < .65):
                continue
            matches.append((1135 + int(left + width / 2), 35 + int(top + height / 2)))
        return matches[0] if len(matches) == 1 else None

    def find_challenge(self, image):
        matches = [row for row in self.challenge.detect_and_ocr(image, logDisplay=False)
                   if ''.join(row.ocr_text.split()) == '挑战']
        if len(matches) != 1:
            return None
        try:
            points = np.asarray(matches[0].box, dtype=float)
        except (TypeError, ValueError):
            return None
        if (points.shape != (4, 2)
                or not np.isfinite(points).all() or (points < 0).any()
                or (points[:, 0] > 200).any() or (points[:, 1] > 160).any()
                or np.ptp(points[:, 0]) == 0 or np.ptp(points[:, 1]) == 0):
            return None
        return (1080 + int(sum(point[0] for point in points) / len(points)),
                535 + int(sum(point[1] for point in points) / len(points)))

    def battle_ended(self, image):
        if any(template.match(image) for template in self.templates):
            return True
        texts = [''.join(row.ocr_text.split()) for row in
                 self.footer.detect_and_ocr(image, logDisplay=False)]
        return any(label in text for text in texts for label in
                   ('点击屏幕继续', '点击空白区域继续', '点击空白处继续'))

    def observe(self, image):
        challenge = self.find_challenge(image)
        if challenge is not None:
            return challenge, False
        close = self.find_summary_close(image)
        return None, close if close is not None else self.battle_ended(image)
