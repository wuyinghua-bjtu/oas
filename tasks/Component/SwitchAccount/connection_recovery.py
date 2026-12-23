from module.atom.ocr import RuleOcr
from module.exception import GameStuckError


LOGIN_CONNECTION_RECOVERY_VERSION = 'switch-connection-return-v1'
_DIALOG_BOX = (415, 230, 450, 260)
_UNAVAILABLE = '无法访问服务器'


class AccountSwitchConnectionError(GameStuckError):
    def __init__(self, *, returned):
        self.returned = returned
        detail = '已安全返回登录界面' if returned else '未确认安全返回登录界面'
        super().__init__(f'切号时无法访问服务器，{detail}')


def connection_dialog(image, *, hinted=False):
    """Read a fresh frame; cached OCR can suggest a scan, never a click."""
    if getattr(image, 'shape', None) != (720, 1280, 3):
        return False, None
    if not hinted:
        panel = image[235:405:4, 425:855:4]
        if (panel.min(axis=2) > 225).mean() < .65:
            return False, None
    reader = RuleOcr(roi=_DIALOG_BOX, area=_DIALOG_BOX, mode='Full', method='Default',
                     keyword='', name='switch_connection_dialog')
    rows = reader.detect_and_ocr(image, logDisplay=False)
    labels = [''.join(row.ocr_text.split()) for row in rows]
    if _UNAVAILABLE not in ''.join(labels):
        return False, None

    buttons = [row for row, label in zip(rows, labels) if label == '确定']
    if len(buttons) != 1 or len(buttons[0].box) != 4:
        return True, None
    x = _DIALOG_BOX[0] + sum(float(point[0]) for point in buttons[0].box) / 4
    y = _DIALOG_BOX[1] + sum(float(point[1]) for point in buttons[0].box) / 4
    if not (495 <= x <= 785 and 350 <= y <= 475):
        return True, None
    return True, (int(x), int(y))
