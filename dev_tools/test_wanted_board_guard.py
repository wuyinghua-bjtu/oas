import unittest
from unittest.mock import Mock, patch

import numpy as np

from module.exception import GameStuckError
from tasks.WantedQuests import board_guard as guard, board_state
from tasks.WantedQuests.assets import WantedQuestsAssets as Assets
from tasks.WantedQuests.script_task import ScriptTask, RewardUnconfirmed


def frame(dim=False, picker=False):
    result = np.zeros((720, 1280, 3), dtype=np.uint8)
    title = board_state._template('wq_board_header_sealed.png')[:, :, ::-1]
    h, w = title.shape[:2]
    result[52:52+h, 579:579+w] = title // 4 if dim else title
    if picker:
        for asset in (Assets.I_WQ_INVITE_CANCEL, Assets.I_WQ_INVITE_ENSURE):
            x, y = asset.roi_back[:2]
            h, w = asset.image.shape[:2]
            result[y:y+h, x:x+w] = asset.image
    return result


class BoardGuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = guard.BoardGuard()
        self.task = Mock()
        self.task.device.image = frame()
        self.task.appear.return_value = False
        self.task.ui_reward_appear_click.return_value = False
        for module in (guard, 'tasks.WantedQuests.script_task'):
            target = module if isinstance(module, str) else module.__name__
            p = patch(target + '.sleep')
            p.start()
            self.addCleanup(p.stop)

    def test_courtyard_icons_share_cooldown(self):
        task = self.task
        task.device.image = np.zeros_like(frame())
        task.appear_then_click.return_value = False
        task.appear_then_click_multi_scale.return_value = True
        with patch.object(guard, 'monotonic', return_value=1):
            self.assertTrue(self.guard.enter(task))
            task.appear_then_click.return_value = True
            self.assertTrue(self.guard.enter(task))
            task.device.image = frame()
            self.assertFalse(self.guard.enter(task))
        task.appear_then_click.assert_called_once()
        task.appear_then_click_multi_scale.assert_called_once()

    def test_picker_cancel_only_then_detail_return(self):
        task = self.task
        task.device.image = frame(picker=True)
        self.assertTrue(self.guard.recover(task))
        task.device.click.assert_called_once_with(*Assets.I_WQ_INVITE_CANCEL.front_center(),
                                                  control_name='wanted_cancel_unexpected_picker')
        task.device.image = frame(dim=True)
        with patch.object(guard, 'RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = [
                Mock(ocr_text='自己击败青蛙瓷器'), Mock(ocr_text='好友击败雨女')]
            self.assertTrue(self.guard.recover(task))
            task.appear_then_click.assert_called_once_with(task.I_UI_BACK_RED, interval=2)
            task.device.image = frame()
            self.assertFalse(self.guard.recover(task))
        self.assertEqual(task.device.click.call_count, 1)

    def test_partial_picker_and_changing_frame_not_clicked(self):
        task = self.task
        task.device.image = frame(picker=True)
        task.device.image[530:615, 490:655] = 0
        self.assertFalse(self.guard.recover(task))
        task.device.image = frame(picker=True)
        task.screenshot.side_effect = lambda: setattr(task.device, 'image', frame())
        self.assertTrue(self.guard.recover(task))
        task.device.click.assert_not_called()

    def test_unknown_dim_overlay_never_closed(self):
        self.task.device.image = frame(dim=True)
        with patch.object(guard, 'RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = [Mock(ocr_text='自己击败')]
            self.assertFalse(self.guard.recover(self.task))
        self.task.appear_then_click.assert_not_called()

    def test_stuck_overlay_bounded(self):
        self.task.device.image = frame(picker=True)
        for _ in range(4):
            self.guard.recover(self.task)
        with self.assertRaises(GameStuckError):
            self.guard.recover(self.task)
        self.assertEqual(self.task.device.click.call_count, 4)

    def test_transient_claim_discarded(self):
        task = self.task
        task.appear.side_effect = lambda asset: asset is task.I_TRACE_DISABLE
        with patch('tasks.WantedQuests.script_task.completed_reward_button',
                   side_effect=[(778, 417), None, None]), patch.object(
                   board_state, 'board_only_realworld_or_sealed', return_value=False, create=True):
            self.assertTrue(ScriptTask.pre_work(task))
        task.device.click.assert_not_called()

    def test_unchanged_reward_is_not_submitted_twice(self):
        task = self.task
        with patch('tasks.WantedQuests.script_task.completed_reward_button', return_value=(778, 417)), \
                patch.object(board_state, 'board_only_realworld_or_sealed', return_value=False, create=True), \
                patch('tasks.WantedQuests.script_task.monotonic', side_effect=[1, 12]):
            with self.assertRaises(RewardUnconfirmed):
                ScriptTask.pre_work(task)
        task.device.click.assert_called_once_with(778, 417, control_name='wanted_completed_reward')

    def run_sidebar(self, titles, quantities, on_map=True, *, banners=(), already_open=False):
        task = self.task
        task.appear.side_effect = lambda asset: asset is task.I_CHECK_EXPLORATION and on_map
        task.appear_then_click.return_value = True
        with patch.object(guard, 'RuleOcr') as reader, patch.object(
                board_state, 'current_reward_banner_visible', side_effect=banners or None,
                return_value=False), patch.object(
                board_state, 'reward_quantity_visible', side_effect=quantities):
            reader.return_value.detect_and_ocr.side_effect = [
                [Mock(ocr_text='获得奖励')] if value else [] for value in titles]
            if already_open:
                return guard.finish_sidebar_reward(task, already_open=True)
            return guard.sidebar_reward(task)

    def test_brief_map_reward_disappears_without_another_click(self):
        self.assertTrue(self.run_sidebar([True, False, False], [True]))
        self.task.appear_then_click.assert_called_once_with(self.task.I_WQ_BOX)
        self.task.device.click.assert_not_called()

    def test_persistent_map_reward_requires_two_confirmations(self):
        self.assertTrue(self.run_sidebar([True] * 5 + [False, False], [True, False, True, True]))
        self.task.appear_then_click.assert_called_once()
        self.task.device.click.assert_called_once_with(950, 350, control_name='wanted_map_reward_close')

    def test_current_map_reward_needs_no_quantity_and_closes_once(self):
        self.assertTrue(self.run_sidebar([False, False], [], banners=[True, True, True, False, False]))
        self.task.appear_then_click.assert_called_once_with(self.task.I_WQ_BOX)
        self.task.device.click.assert_called_once_with(950, 350, control_name='wanted_map_reward_close')

    def test_already_open_map_reward_does_not_submit_again(self):
        self.assertTrue(self.run_sidebar([False, False], [], banners=[True, True, False, False], already_open=True))
        self.task.appear_then_click.assert_not_called()
        self.task.device.click.assert_called_once_with(950, 350, control_name='wanted_map_reward_close')

    def test_confirmed_overlay_without_map_is_never_clicked(self):
        with patch.object(guard, 'monotonic', side_effect=[0, 1, 2, 20]):
            self.assertFalse(self.run_sidebar([], [], on_map=False, banners=[True, True], already_open=True))
        self.task.device.click.assert_not_called()

    def test_does_not_confirm_return_while_banner_remains(self):
        with patch.object(guard, 'monotonic', side_effect=[0, 1, 2, 3, 20]):
            self.assertFalse(self.run_sidebar([], [], banners=[True, True, True]))
        self.task.appear_then_click.assert_called_once()
        self.task.device.click.assert_called_once()

    def test_current_banner_match_is_localized(self):
        template = board_state._template('wq_reward_banner_current.png')[:, :, ::-1]
        h, w = template.shape[:2]
        image = frame()
        image[218:218+h, 523:523+w] = template
        self.assertTrue(board_state.current_reward_banner_visible(image))
        self.assertFalse(board_state.current_reward_banner_visible(frame()))
        self.assertFalse(board_state.current_reward_banner_visible(image[:, ::-1].copy()[:400]))

    def test_sidebar_requires_map_and_does_not_replay_unknown_click(self):
        self.assertFalse(self.run_sidebar([], [], on_map=False))
        self.task.appear_then_click.assert_not_called()
        with patch.object(guard, 'monotonic', side_effect=[0, 1, 20]):
            self.assertFalse(self.run_sidebar([True], [False]))
        self.task.appear_then_click.assert_called_once()
        self.task.device.click.assert_not_called()
        self.task.device.save_screenshot.assert_called_once()
