"""Shared cooperation dialog recognition and policy, without device or scheduler actions."""
from module.atom.ocr import RuleOcr
from module.exception import ScriptError
from tasks.GlobalGame.assets import GlobalGameAssets
from tasks.GlobalGame.config_emergency import FriendInvitation


class CooperationInvitation(GlobalGameAssets):
    def __init__(self, image, appear=None):
        self.image = image
        self.appear = appear or (lambda button: button.match(image))
        self.accept = next((button for button in (self.I_G_ACCEPT, self.I_G_ACCEPT_NEW)
                            if self.appear(button)), None)
        self.reject = self.I_G_REJECT_NEW if self.accept is self.I_G_ACCEPT_NEW else self.I_G_REJECT

    def choose(self, policy):
        """Return the configured button and reason. None means the reward is unknown."""
        match policy:
            case FriendInvitation.ACCEPT:
                return self.accept, 'accept all'
            case FriendInvitation.REJECT:
                return self.reject, 'reject all'
            case FriendInvitation.IGNORE:
                return self.I_G_IGNORE, 'ignore all'
            case FriendInvitation.ONLY_JADE:
                return (self.accept if self.appear(self.I_G_JADE) else self.I_G_IGNORE), 'jade only'
            case FriendInvitation.JADE_AND_FOOD | FriendInvitation.JADE_FOOD_AND_REALWORLD:
                return self._reward_button(policy == FriendInvitation.JADE_FOOD_AND_REALWORLD)
            case _:
                raise ScriptError(f'Unknown friend invitation type: {policy}')

    def _reward_button(self, include_realworld):
        # A blue share badge takes precedence over the ordinary reward icons.
        realworld = self.accept if include_realworld else self.I_G_IGNORE
        if self.appear(self.I_G_REALWORLD_SHARE):
            return realworld, 'real-world blue share badge recognized'
        if any(self.appear(asset) for asset in (self.I_G_JADE, self.I_G_CAT_FOOD, self.I_G_DOG_FOOD)):
            return self.accept, 'jade or food reward recognized'
        reader = RuleOcr(roi=(400,150,390,310), area=(400,150,390,310), mode='Single',
                         method='Default', keyword='', name='realworld_cooperation_invitation')
        text = ''.join((reader.ocr_single(self.image) or '').split())
        if '食材采集' in text:
            return self.accept, 'food cooperation title recognized'
        if '现世' in text:
            return realworld, 'real-world cooperation title recognized'
        if self.appear(self.I_G_SUSHI):
            return self.I_G_IGNORE, 'ordinary stamina cooperation ignored'
        if self.appear(self.I_G_GOLD):
            return self.I_G_IGNORE, 'ordinary gold cooperation ignored'
        return None, 'unrecognized reward'
