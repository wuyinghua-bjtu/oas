from module.atom.ocr import RuleOcr
from tasks.Component.GeneralBattle.assets import GeneralBattleAssets


def dismiss_souls_reward(device):
    image = device.image
    if not (GeneralBattleAssets.I_REWARD.match(image)
            and GeneralBattleAssets.I_REWARD_GOLD.match(image)):
        return False
    box = (440, 640, 410, 75)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_souls_reward_continue')
    rows = reader.detect_and_ocr(image)
    matches = [row for row in rows if ''.join(row.ocr_text.split()) == '点击屏幕继续']
    if len(matches) != 1:
        return False
    device.click(640, 680, control_name='mentorship_souls_reward_continue')
    return True
