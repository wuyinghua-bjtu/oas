"""Bounded exit from a recognized team room, including the confirmation."""
import time
from module.atom.ocr import RuleOcr
from tasks.Component.GeneralInvite.assets import GeneralInviteAssets as Invite
from tasks.GameUi.assets import GameUiAssets as Game
from tasks.GameUi.courtyard_templates import CourtyardTemplateAssets

_PROMPT = RuleOcr(roi=(350, 230, 580, 260), area=(350, 230, 580, 260),
                  mode='Full', method='Default', keyword='', name='mentorship_room_exit')


def leave_team_room(device, timeout=30, returned=None):
    deadline = time.monotonic() + timeout
    back_clicks = cancellations = stable_return = 0
    last_click = 0
    while time.monotonic() < deadline:
        device.screenshot()
        frame = device.image
        now = time.monotonic()
        rows = _PROMPT.detect_and_ocr(frame)
        text = ''.join(''.join(row.ocr_text.split()) for row in rows)
        game_exit = '退出游戏' in text
        team_exit = '退出组队' in text
        if game_exit or team_exit:
            stable_return = 0
            labels = ('取消',) if game_exit else ('确认', '确定')
            buttons = [row for row in rows if ''.join(row.ocr_text.split()) in labels]
            if len(buttons) == 1 and now - last_click >= .8:
                if game_exit and cancellations >= 3:
                    return False
                points = buttons[0].box
                target_x = int(350 + sum(float(point[0]) for point in points) / len(points))
                target_y = int(230 + sum(float(point[1]) for point in points) / len(points))
                device.click(target_x, target_y, control_name=(
                    'mentorship_cancel_game_exit' if game_exit else 'mentorship_room_exit_confirm'))
                last_click = now
                if game_exit:
                    cancellations += 1
            time.sleep(.2)
            continue
        in_room = Invite.I_GI_IN_ROOM.match(frame)
        if (Game.I_CHECK_TEAM.match(frame) or Game.I_CHECK_MAIN.match(frame)
                or CourtyardTemplateAssets.menu_visible(frame)
                or (returned is not None and returned(frame))):
            stable_return += 1
            if stable_return >= 2:
                return True
            time.sleep(.2)
            continue
        stable_return = 0
        if in_room and back_clicks < 3 and (not back_clicks or now - last_click >= 3):
            device.click(46, 38, control_name='mentorship_room_exit')
            last_click = now
            back_clicks += 1
        time.sleep(.2)
    return False
