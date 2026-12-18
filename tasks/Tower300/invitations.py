"""Handle cooperation overlays without leaving Tower300 or advancing battle state."""
from module.logger import logger
from tasks.GlobalGame.cooperation import CooperationInvitation


class TowerInvitations:
    WAIT = ('wait', None)

    def __init__(self):
        self._clear()

    def _clear(self):
        self.active = False
        self.submitted = False
        self.closes = 0
        self.frames = 0
        self.reset_observation()

    def reset_observation(self):
        self.missing = 0
        self.previous = None
        self.stable = 0

    def confirm_action(self, action):
        # An acknowledged tap does not prove acceptance. Never resubmit it.
        self.submitted = True
        if action == 'invite_close':
            self.closes += 1
        self.frames = 0
        self.reset_observation()

    def step(self, image, policy):
        """None allows battle recognition. Every other result consumes this frame."""
        dialog = CooperationInvitation(image)
        close = dialog.appear(dialog.I_G_IGNORE)
        # A fading/obscured green button must not expose the battle below.
        partial = dialog.accept is None and close and (
            dialog.appear(dialog.I_G_REJECT_NEW) or dialog.appear(dialog.I_G_REJECT))
        if dialog.accept is None and not partial:
            if not self.active:
                return None
            self.previous = None
            self.stable = 0
            self.missing += 1
            if self.missing < 3:
                return self.WAIT
            logger.info('爬塔300协作弹窗已消失，重新确认战斗画面')
            self._clear()
            return None

        self.active = True
        self.missing = 0
        self.frames += 1
        reject = not partial and dialog.appear(dialog.reject)
        if self.frames > 12:
            raise RuntimeError('爬塔300协作弹窗持续遮挡，无法安全关闭，停止点击')
        if not (reject or close):
            self.reset_observation()
            return self.WAIT

        if self.submitted:
            # Give the transition time to finish. The only permitted retry
            # on a lingering dialog is a fresh match of its non-submit X.
            if self.frames < 4 or self.closes >= 2:
                return self.WAIT
            target = dialog.I_G_IGNORE
            reason = '上次操作后弹窗仍在'
        elif partial:
            target, reason = None, '仅能确认协作弹窗和关闭按钮'
        else:
            target, reason = dialog.choose(policy)

        key = (dialog.accept, target, reject, close)
        self.stable = self.stable + 1 if key == self.previous else 1
        self.previous = key
        if self.stable < (3 if target is None else 2):
            return self.WAIT
        if target is not None and target is dialog.accept:
            return 'invite_accept', target.front_center()
        if target is dialog.reject and reject:
            return 'invite_reject', target.front_center()
        if close:
            logger.info('爬塔300关闭协作邀请，原因 %s', reason)
            return 'invite_close', dialog.I_G_IGNORE.front_center()
        return self.WAIT
