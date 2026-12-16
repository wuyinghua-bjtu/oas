import time

from cached_property import cached_property

from module.atom.animate import RuleAnimate
from module.atom.image import RuleImage
from module.atom.ocr import RuleOcr
from module.base.timer import Timer
from module.logger import logger
from module.exception import GameStuckError
from tasks.Exploration.base import BaseExploration, Scene
from tasks.Exploration.version import HighLight
from tasks.GameUi.page import page_exploration


class ExploreWantedBoss(Exception):
    # 出现一种情况，要求的怪是仅仅最后的Boss，其他小怪不是
    pass


class WQExplore(BaseExploration, HighLight):
    I_WQ_EXPLORE_SWORDS = RuleImage(roi_front=(1000,248,37,36), roi_back=(100,175,1170,375),
        threshold=0.9, method='Template matching', file='./tasks/WantedQuests/wq/wq_explore_swords.png')

    @cached_property
    def _match_end(self):
        return RuleAnimate(self.I_SWIPE_END)

    def _chapter_entrance_visible(self):
        """The chapter entrance sometimes misses the 探索 template match."""
        if self.appear(self.I_E_EXPLORATION_CLICK):
            return True
        box = (60, 0, 330, 150)
        reader = RuleOcr(roi=box, area=box, mode='Full', method='Default', keyword='',
                         name='findjade_chapter_entrance')
        words = ''.join(str(row.ocr_text).replace(' ', '')
                        for row in reader.detect_and_ocr(self.device.image))
        return '第' in words and '章' in words

    def _open_bounty_chapter(self, goto):
        """One navigation attempt may span several old detail and map frames."""
        deadline = time.monotonic() + 30
        clicks = 0
        next_click = 0
        map_frames = 0
        while time.monotonic() < deadline:
            self.screenshot()
            if self._chapter_entrance_visible():
                return True
            now = time.monotonic()
            if now >= deadline:
                break
            if clicks and now >= next_click and self.ui_page_appear(page_exploration) and not self.appear(goto):
                map_frames += 1
                if map_frames >= 3:
                    logger.warning('Bounty route returned to map; re-read progress before another attempt')
                    return False
            elif clicks < 3 and now >= next_click and self.appear_then_click(goto, interval=2):
                clicks += 1
                next_click = now + 7
                map_frames = 0
            else:
                map_frames = 0
            time.sleep(.3)
        raise GameStuckError('Bounty chapter not confirmed within 30s; preserve pending progress')

    def explore(self, goto: RuleImage, num: int):
        logger.info(f'Start exploring with number: {num}')
        explore_init = False
        explore_only_boss: bool = True
        search_swipes = 0
        search_fail_timer = Timer(3.2)  # 这里设置的时间一定要大于S_SWIPE_BACKGROUND_RIGHT滑动的时间
        # https://github.com/runhey/OnmyojiAutoScript/pull/1697 云景阆苑 皮肤
        from tasks.Component.Costume.config import MainType
        if self.config.model.global_game.costume_config.costume_main_type == MainType.COSTUME_MAIN_13:
            self.TEMPLATE_GIF.match = self.TEMPLATE_GIF.match_with_multi_scale
            logger.info("Costume '云景阆苑' detected, enable multi-scale matching for highlight")
        else:
            self.TEMPLATE_GIF.match = self.TEMPLATE_GIF.match_origin
        if not self._open_bounty_chapter(goto):
            return

        while 1:
            scene = self.get_current_scene(reuse_screenshot=False)
            # 进入探索
            if scene == Scene.ENTRANCE:
                if not explore_only_boss or num <= 0:
                    if not self.ui_click(self.I_UI_BACK_YELLOW, stop=self.I_CHECK_EXPLORATION,
                                         interval=4, timeout=15):
                        raise GameStuckError('Bounty map not confirmed after leaving chapter')
                    return
                if hasattr(self, 'support_account'):
                    self.device.save_screenshot(genre='findjade_explore_entrance', interval=0)
                if not self.ui_click(self.I_E_EXPLORATION_CLICK, stop=self.I_E_SETTINGS_BUTTON,
                                     interval=3, timeout=20):
                    raise GameStuckError('Bounty chapter start unconfirmed; do not retry battle')
                search_fail_timer.reset()
                continue
            # 探索大世界
            elif scene == Scene.WORLD:
                self.wait_until_stable(
                    self.I_CHECK_EXPLORATION,
                    timer=Timer(limit=0.5, count=2),
                    timeout=Timer(2, count=10)
                )
                curr_scene = self.get_current_scene(reuse_screenshot=False)
                if curr_scene == Scene.WORLD:
                    logger.info('Back on exploration map; recheck the bounty board')
                    return
                continue
            # 探索里面
            elif scene == Scene.MAIN:
                # if not explore_init:
                #     count = 0
                #     while count < 5:
                #         if self.appear(self.I_E_AUTO_ROTATE_ON):
                #             break
                #         if self.appear(self.I_E_AUTO_ROTATE_OFF, interval=1.5):
                #             self.click(self.I_E_AUTO_ROTATE_OFF)
                #             count += 1
                #     explore_init = True
                #     continue
                if hasattr(self, 'support_account') and not explore_init:
                    self.device.save_screenshot(genre='findjade_explore_map', interval=0)
                    explore_init = True
                # 小纸人
                if self.appear(self.I_BATTLE_REWARD):
                    if self.ui_get_reward(self.I_BATTLE_REWARD):
                        continue
                # Only the bounty highlight authorizes a fight. A generic
                # boss/sword icon proves challengeability, not target identity.
                if self.appear(self.TEMPLATE_GIF) and self.fire(self.TEMPLATE_GIF):
                    explore_only_boss = False
                    search_swipes = 0
                    logger.info(f'Fight highlighted bounty target, minions cnt {self.minions_cnt}')
                    continue
                # 向后拉,寻找怪
                if search_fail_timer.reached():
                    search_fail_timer.reset()
                    sweep_limit = 6
                    if search_swipes >= sweep_limit:
                        if not explore_only_boss:
                            self.quit_explore()
                            self.screenshot()
                            if self.appear(self.I_E_EXPLORATION_CLICK):
                                self.ui_click_until_disappear(self.I_UI_BACK_YELLOW)
                            self.ui_get_current_page(skip_first_screenshot=False)
                            if not self.ui_goto(page_exploration):
                                raise GameStuckError('Cannot verify world after bounty battles')
                            logger.info('探索战斗已结算，返回核对实际悬赏进度')
                            return
                        logger.warning('未识别到悬赏高亮目标，退出并排除此探索路线，已滑屏 %s 次', search_swipes)
                        self.device.save_screenshot(genre='findjade_highlight_missing', interval=0)
                        self.quit_explore()
                        raise ExploreWantedBoss
                    if hasattr(self, 'support_account'):
                        start, end = ((1080, 420), (400, 420)) if search_swipes < 3 else ((400, 420), (1080, 420))
                        self.device.swipe(start, end, 0.5)
                    else:
                        self.swipe(self.S_SWIPE_BACKGROUND_RIGHT)
                    search_swipes += 1
                    continue
                if not search_fail_timer.started():
                    search_fail_timer.start()
            elif scene == Scene.BATTLE_PREPARE:
                self.ui_click_until_disappear(self.I_PREPARE_HIGHLIGHT, interval=0.5)
            elif scene == Scene.UNKNOWN:
                continue


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device
    from tasks.WantedQuests.assets import WantedQuestsAssets

    config = Config('oas1')
    device = Device(config)
    t = WQExplore(config, device)
    t.explore(goto=WantedQuestsAssets.I_GOTO_1, num=2)
