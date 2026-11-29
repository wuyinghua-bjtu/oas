from module.atom.ocr import RuleOcr
from tasks.Component.GeneralBattle.assets import GeneralBattleAssets
from tasks.GlobalGame.assets import GlobalGameAssets


def dismiss_phone_binding(device):
    box = (200, 110, 890, 510)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_phone_binding')
    text = ''.join(''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(device.image))
    if not all(label in text for label in ('关联手机', '账号安全', '绑定奖励', '前往绑定')):
        return False
    device.adb_shell(['input', '-d', str(device.active_app_display_id()), 'keyevent', '4'])
    return True


def dismiss_soul_fortune(device):
    box = (440, 80, 790, 560)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_soul_fortune')
    text = ''.join(''.join(row.ocr_text.split()) for row in reader.detect_and_ocr(device.image))
    if not all(label in text for label in ('御魂掉落种类', '选定御魂', '活动期间记住我的选择')):
        return False
    button = GlobalGameAssets.I_UI_BACK_RED
    if not button.match(device.image):
        return False
    device.click(*button.coord(), control_name='mentorship_close_soul_fortune')
    return True


def dismiss_assistant_privacy(device):
    box = (310, 150, 660, 400)
    reader = RuleOcr(roi=box, area=box, mode='Full', method='Default',
                     keyword='', name='mentorship_assistant_privacy')
    rows = reader.detect_and_ocr(device.image)
    text = ''.join(''.join(row.ocr_text.split()) for row in rows)
    if not ('个人信息收集提示' in text and '网易精灵' in text):
        return False
    matches = [row for row in rows if ''.join(row.ocr_text.split()) == '暂不使用']
    if len(matches) != 1:
        return False
    row = matches[0]
    position = (box[0] + int(sum(point[0] for point in row.box) / len(row.box)),
                box[1] + int(sum(point[1] for point in row.box) / len(row.box)))
    device.click(*position, control_name='mentorship_decline_assistant')
    return True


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
