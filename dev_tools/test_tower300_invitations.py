import json
import unittest
from unittest.mock import Mock, patch

import numpy as np

from module.exception import RequestHumanTakeover, TaskEnd
from tasks.base_task import BaseTask
from tasks.GlobalGame.assets import GlobalGameAssets as G
from tasks.GlobalGame.config_emergency import FriendInvitation as Policy
from tasks.Tower300.device import DisplayUnavailable
from tasks.Tower300.invitations import TowerInvitations
from tasks.Tower300.script_task import ScriptTask


def screen(*buttons):
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    for button in buttons:
        x, y, w, h = button.roi_back
        template = button.image
        height, width = template.shape[:2]
        x += (w - width) // 2
        y += (h - height) // 2
        image[y:y + height, x:x + width] = template
    return image


def dialog(*rewards):
    return screen(G.I_G_ACCEPT_NEW, G.I_G_REJECT_NEW, G.I_G_IGNORE, *rewards)


class InvitationTests(unittest.TestCase):
    def setUp(self):
        self.state = TowerInvitations()
        self.invite = dialog(G.I_G_JADE)
        self.blank = screen()

    def action(self, image, policy, expected, button):
        state = TowerInvitations()
        self.assertEqual(state.step(image, policy), state.WAIT)
        self.assertEqual(state.step(image, policy), (expected, button.front_center()))

    def test_layouts_and_explicit_actions(self):
        for accept, reject in ((G.I_G_ACCEPT, G.I_G_REJECT), (G.I_G_ACCEPT_NEW, G.I_G_REJECT_NEW)):
            image = screen(accept, reject, G.I_G_IGNORE)
            self.action(image, 'accept', 'invite_accept', accept)
            self.action(image, 'reject', 'invite_reject', reject)
            self.action(image, 'ignore', 'invite_close', G.I_G_IGNORE)

    def test_filters_and_share_priority(self):
        self.action(self.invite, Policy.ONLY_JADE, 'invite_accept', G.I_G_ACCEPT_NEW)
        for reward in (G.I_G_CAT_FOOD, G.I_G_DOG_FOOD):
            self.action(dialog(reward), Policy.ONLY_JADE, 'invite_close', G.I_G_IGNORE)
            self.action(dialog(reward), Policy.JADE_AND_FOOD, 'invite_accept', G.I_G_ACCEPT_NEW)
        shared = dialog(G.I_G_REALWORLD_SHARE, G.I_G_JADE)
        self.action(shared, Policy.JADE_AND_FOOD, 'invite_close', G.I_G_IGNORE)
        self.action(shared, Policy.JADE_FOOD_AND_REALWORLD, 'invite_accept', G.I_G_ACCEPT_NEW)

    @patch('tasks.GlobalGame.cooperation.RuleOcr')
    def test_title_ordinary_and_unknown_rewards(self, reader):
        ocr = reader.return_value.ocr_single
        ocr.return_value = '食材 采集'
        self.action(dialog(), Policy.JADE_AND_FOOD, 'invite_accept', G.I_G_ACCEPT_NEW)
        ocr.return_value = '现 世'
        self.action(dialog(), Policy.JADE_FOOD_AND_REALWORLD, 'invite_accept', G.I_G_ACCEPT_NEW)
        ocr.return_value = ''
        for reward in (G.I_G_SUSHI, G.I_G_GOLD):
            self.action(dialog(reward), Policy.JADE_AND_FOOD, 'invite_close', G.I_G_IGNORE)
        for _ in range(2):
            self.assertEqual(self.state.step(dialog(), Policy.JADE_AND_FOOD), self.state.WAIT)
        self.assertEqual(self.state.step(dialog(), Policy.JADE_AND_FOOD),
                         ('invite_close', G.I_G_IGNORE.front_center()))

    def test_no_generic_cross_or_lone_accept_click(self):
        self.assertIsNone(self.state.step(screen(G.I_G_IGNORE), 'accept'))
        for _ in range(4):
            self.assertEqual(self.state.step(screen(G.I_G_ACCEPT_NEW), 'accept'), self.state.WAIT)

    def test_no_stale_close_coordinates(self):
        image = screen(G.I_G_ACCEPT_NEW, G.I_G_REJECT_NEW)
        for _ in range(12):
            self.assertEqual(self.state.step(image, 'ignore'), self.state.WAIT)
        with self.assertRaises(RuntimeError):
            self.state.step(image, 'ignore')

    def test_partial_panel_only_closes(self):
        partial = screen(G.I_G_REJECT_NEW, G.I_G_IGNORE)
        actions = [self.state.step(partial, 'accept')[0] for _ in range(3)]
        self.assertEqual(actions, ['wait', 'wait', 'invite_close'])

    def test_lingering_panel_never_resubmits_and_bounds_close_retries(self):
        actions = []
        with self.assertRaises(RuntimeError):
            for _ in range(40):
                action, _ = self.state.step(self.invite, 'accept')
                if action != 'wait':
                    self.state.confirm_action(action)
                    actions.append(action)
        self.assertEqual(actions, ['invite_accept', 'invite_close', 'invite_close'])

    def test_disappearance_requires_three_frames_even_across_focus_loss(self):
        state = self.state
        state.step(self.invite, 'accept')
        state.confirm_action(state.step(self.invite, 'accept')[0])
        self.assertEqual(state.step(self.blank, 'accept'), state.WAIT)
        self.assertEqual(state.step(self.invite, 'accept'), state.WAIT)
        self.assertEqual(state.step(self.blank, 'accept'), state.WAIT)
        state.reset_observation()
        for _ in range(2):
            self.assertEqual(state.step(self.blank, 'accept'), state.WAIT)
        self.assertIsNone(state.step(self.blank, 'accept'))
        self.assertEqual(state.step(self.invite, 'accept'), state.WAIT)
        self.assertEqual(state.step(self.invite, 'accept')[0], 'invite_accept')


class SharedPolicyTests(unittest.TestCase):
    def setUp(self):
        self.task = object.__new__(BaseTask)
        self.task.config = Mock()
        self.task.config.global_game.emergency.friend_invitation = Policy.JADE_AND_FOOD
        self.task.device = Mock()
        self.task.handle_remote_login_dialog = Mock()
        self.task.set_next_run = Mock()

    @patch('tasks.GlobalGame.cooperation.RuleOcr')
    def test_unknown_reward_outside_tower_still_preserved(self, reader):
        reader.return_value.ocr_single.return_value = ''
        self.task.device.image = dialog()
        self.assertFalse(self.task._burst(preserve_unknown=True))
        with self.assertRaises(RequestHumanTakeover):
            self.task._burst()
        self.task.device.click.assert_not_called()
        self.task.set_next_run.assert_not_called()

    @patch('tasks.base_task.sleep')
    def test_normal_task_still_schedules_wanted_quests_after_accept(self, sleep):
        device = self.task.device
        device.image = dialog(G.I_G_JADE)
        frames = iter([device.image, screen(), screen(), screen()])
        device.screenshot.side_effect = lambda: setattr(device, 'image', next(frames))
        self.assertTrue(self.task._burst())
        device.click.assert_called_once()
        self.assertEqual(self.task.set_next_run.call_args.kwargs['task'], 'WantedQuests')


class TowerRunTests(unittest.TestCase):
    def run_frames(self, frames, observations, click_errors=None):
        config = Mock(config_name='offline')
        config.tower_300.tower_300_settings.rounds = 1
        task = ScriptTask(config, None)
        device = Mock()
        device.screenshot.side_effect = frames
        taps = []

        def tap(point):
            taps.append((device.screenshot.call_count, point))
            if click_errors and len(taps) in click_errors:
                raise click_errors[len(taps)]

        device.click.side_effect = tap
        enabled = json.dumps({'tower_300': {'scheduler': {'enable': True}},
                              'global_game': {'emergency': {'friend_invitation': 'only_jade'}}})
        with patch('tasks.Tower300.script_task.TowerDevice', return_value=device), patch(
                'tasks.Tower300.script_task.Path') as path, patch(
                'tasks.Tower300.script_task.Recognition') as vision, patch(
                'tasks.Tower300.script_task.time') as clock:
            (path.return_value / 'offline.json').read_text.side_effect = [enabled] * len(frames) + ['{}']
            clock.monotonic.side_effect = lambda: device.screenshot.call_count * 5
            vision.return_value.observe.side_effect = observations
            with self.assertRaises(TaskEnd):
                task._run()
            self.assertEqual(vision.return_value.observe.call_count, len(observations))
            config.task_delay.assert_not_called()
        return task, taps

    def test_challenge_battle_summary_rewards_and_stop(self):
        normal, popup = screen(), dialog(G.I_G_JADE)
        challenge = ((1150, 620), False)
        summary = (None, (1184, 68))
        reward = (None, True)
        frames = ([normal, popup, popup] + [normal] * 5 +
                  [popup, popup] + [normal] * 4 + [popup, popup] + [normal] * 6)
        task, taps = self.run_frames(frames, [challenge] * 3 + [summary] * 3 +
                                     [reward] * 2 + [challenge] * 2)
        accept = G.I_G_ACCEPT_NEW.front_center()
        self.assertEqual(taps, [(3, accept), (7, challenge[0]), (10, accept),
                                (14, summary[1]), (16, accept), (20, (640, 680))])
        self.assertEqual(task.current_count, 1)
        task.config.save.assert_called_once()
        self.assertFalse(task.config.tower_300.scheduler.enable)

    def test_pre_input_loss_requires_fresh_frames_and_disable_stops(self):
        popup = dialog(G.I_G_JADE)
        task, taps = self.run_frames([popup, DisplayUnavailable(), popup, popup, popup, popup],
                                     [], {1: DisplayUnavailable()})
        self.assertEqual([frame for frame, _ in taps], [4, 6])
        self.assertEqual(task.current_count, 0)
        task.config.save.assert_not_called()

    def test_uncertain_tap_propagates_without_retry(self):
        popup = dialog(G.I_G_JADE)
        with self.assertRaisesRegex(RuntimeError, 'unknown tap'):
            self.run_frames([popup] * 5, [], {1: RuntimeError('unknown tap')})


if __name__ == '__main__':
    unittest.main()
