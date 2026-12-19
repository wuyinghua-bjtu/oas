import unittest
from unittest.mock import Mock, patch

from tasks.Tower300.device import DisplayUnavailable, TowerDevice
from tasks.Tower300.battle_loop import BattleLoop
from tasks.Tower300.script_task import ScriptTask
from tasks.Tower300.vision import Recognition


class TowerDisplayTests(unittest.TestCase):
    def device(self, frames):
        device = TowerDevice.__new__(TowerDevice)
        device.package = 'example.game'
        device.display = 4
        device.verify_device = Mock()
        device.require_exclusive = Mock()
        device.run = Mock(side_effect=frames)
        return device

    def window(self, number):
        return (f'Display: mDisplayId={number}\n  mFocusedApp=ActivityRecord{{abc u0 '
                'example.game/.Main t42}\n').encode()

    def test_missing_multiple_and_malformed_displays_never_send_input(self):
        for response in (b'', self.window(4) + self.window(7),
                         b'Display: mDisplayId=4\nDisplay: unknown\nmFocusedApp=u0 example.game/.Main'):
            device = self.device([response])
            with self.assertRaises(DisplayUnavailable):
                device.click((10, 20))
            device.run.assert_called_once_with('shell', 'dumpsys', 'window', 'displays')

    def test_new_display_cannot_inherit_old_frame(self):
        device = self.device([self.window(7)])
        with self.assertRaisesRegex(RuntimeError, '显示器发生变化'):
            device.screenshot()
        self.assertEqual(device.display, 4)
        self.assertEqual(device.run.call_count, 1)

    def test_conflicting_physical_displays_never_capture(self):
        device = self.device([self.window(4), b"DisplayViewport{displayId=4, uniqueId='local:5'} "
                              b"DisplayViewport{uniqueId='local:6', displayId=4}"])
        with self.assertRaises(DisplayUnavailable):
            device.screenshot()
        self.assertEqual(device.run.call_count, 2)

    def run_frames(self, frames, click=None, error=StopIteration):
        task = ScriptTask(Mock(), None)
        task.config.config_name = 'offline'
        task.config.tower_300.tower_300_settings.rounds = 199
        device = Mock()
        device.screenshot.side_effect = frames
        device.click.side_effect = click
        def observe(frame):
            return ((100, 200), False) if frame == 'ready' else (None, True)
        with patch('tasks.Tower300.script_task.TowerDevice', return_value=device), \
                patch('tasks.Tower300.script_task.Recognition') as vision, \
                patch('tasks.Tower300.script_task.TowerInvitations') as invitations, \
                patch('tasks.Tower300.script_task.time.sleep'), \
                patch('pathlib.Path.read_text', return_value='{"tower_300":{"scheduler":{"enable":true}}}'):
            vision.return_value.observe.side_effect = observe
            invitations.return_value.step.return_value = None
            with self.assertRaises(error):
                task._run()
        return task, device

    def test_interruption_between_reward_frames_requires_two_new_frames(self):
        frames = ['ready', 'ready', 'reward', DisplayUnavailable(), 'reward']
        task, device = self.run_frames(frames)
        self.assertEqual(task.current_count, 0)
        device.click.assert_called_once_with((100, 200))
        task, device = self.run_frames(frames + ['reward', 'reward'])
        self.assertEqual(task.current_count, 1)
        device.click.assert_called_once_with((100, 200))

    def test_persistent_loss_stops_and_does_not_count_unverified_battle(self):
        task, device = self.run_frames(['ready', 'ready'] + [DisplayUnavailable()] * 9, error=RuntimeError)
        self.assertEqual(device.screenshot.call_count, 10)
        self.assertEqual(task.current_count, 0)
        device.click.assert_called_once_with((100, 200))
        task.config.save.assert_not_called()

    def test_no_stale_or_unconfirmed_click_is_repeated(self):
        task, device = self.run_frames(['ready', 'ready', 'ready'], click=DisplayUnavailable())
        self.assertEqual(task.current_count, 0)
        device.click.assert_called_once()
        task, device = self.run_frames(['ready'] * 6, click=TimeoutError(), error=TimeoutError)
        device.click.assert_called_once()

    def test_two_different_settlement_actions_do_not_confirm_each_other(self):
        loop = BattleLoop(199)
        loop.confirm_action('challenge', 0)
        self.assertIsNone(loop.step(None, True, 150))
        self.assertIsNone(loop.step(None, (1180, 64), 151))
        self.assertEqual(loop.completed, 0)
        self.assertEqual(loop.step(None, (1180, 64), 152), ('close_summary', (1180, 64)))
        self.assertEqual(loop.completed, 1)

    def test_malformed_challenge_coordinates_never_click(self):
        vision = Recognition.__new__(Recognition)
        vision.challenge = Mock()
        for box in ([], [(1, 2)] * 4, [(0, 0), (250, 0), (250, 10), (0, 10)],
                    [(0, 0), (10, 0), (10, 10), (0, float('nan'))]):
            vision.challenge.detect_and_ocr.return_value = [Mock(ocr_text='挑战', box=box)]
            self.assertIsNone(vision.find_challenge(None))
