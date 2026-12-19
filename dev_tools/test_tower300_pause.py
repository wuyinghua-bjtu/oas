import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from filelock import Timeout

from tasks.Tower300.battle_loop import BattleLoop
from tasks.Tower300.device import TowerDevice
from tasks.Tower300.pause_control import PauseControl, StaleObservation
from tasks.Tower300.script_task import ScriptTask


class PauseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.owner = PauseControl('测试-1', self.root)
        self.panel = PauseControl('测试-1', self.root)

    def test_pause_is_instance_local_and_invalidates_even_a_fast_resume(self):
        other = PauseControl('test-2', self.root)
        with self.owner.run(), other.run():
            run = self.panel.state()['run']
            self.assertTrue(self.panel.set_paused(run, True)['paused'])
            with self.assertRaises(StaleObservation), self.owner.action(1):
                self.fail('paused input allowed')
            with other.action(0):
                pass
            resume = self.panel.set_paused(run, False)
            self.assertEqual(resume['generation'], 2)
            with self.assertRaises(StaleObservation), self.owner.action(0):
                self.fail('old frame allowed')
            with self.owner.action(2):
                pass
            self.assertEqual(self.panel.set_paused(run, False), resume)

    def test_old_client_cannot_pause_new_run_and_cannot_view_ended_run(self):
        with self.owner.run():
            run = self.panel.state()['run']
            with self.assertRaises(Timeout), self.panel.run():
                self.fail('duplicate owner')
        self.assertIsNone(self.panel.state())
        with self.owner.run(), self.assertRaises(ValueError):
            self.panel.set_paused(run, True)

    def test_pause_crosses_process_boundary(self):
        with self.owner.run():
            run = self.owner.state()['run']
            subprocess.run([sys.executable, '-c',
                            'from pathlib import Path; import sys; '
                            'from tasks.Tower300.pause_control import PauseControl; '
                            'PauseControl(sys.argv[1], Path(sys.argv[2])).set_paused(sys.argv[3], True)',
                            self.owner.profile, str(self.root), run], check=True, timeout=10)
            self.assertTrue(self.owner.state()['paused'])

    def device(self):
        device = TowerDevice.__new__(TowerDevice)
        device.adb = Path('adb.exe')
        device.serial = 'test-device'
        device.display = 8
        device.verify_device = Mock()
        device.require_exclusive = Mock()
        device.active_display = Mock(return_value=8)
        return device

    @patch('tasks.Tower300.device.subprocess.Popen')
    def test_pause_after_focus_check_drops_click_even_after_quick_resume(self, popen):
        with self.owner.run():
            run = self.owner.state()['run']
            device = self.device()

            def focus():
                self.panel.set_paused(run, True)
                self.panel.set_paused(run, False)
                return 8

            device.active_display.side_effect = focus
            with self.assertRaises(StaleObservation):
                device.click((15, 30), pause=self.owner, generation=0)
            popen.assert_not_called()

    @patch('tasks.Tower300.device.subprocess.Popen')
    def test_pause_can_finish_before_already_dispatched_input_returns(self, popen):
        popen.return_value.__exit__.return_value = False
        with self.owner.run():
            run = self.owner.state()['run']

            def reply(timeout):
                self.assertTrue(self.panel.set_paused(run, True)['paused'])
                return b'', b''

            popen.return_value.communicate.side_effect = reply
            popen.return_value.returncode = 0
            self.device().click((15, 30), pause=self.owner, generation=0)
            popen.assert_called_once()
            self.assertTrue(self.owner.state()['paused'])

    @patch('tasks.Tower300.device.subprocess.Popen')
    def test_dispatched_input_timeout_is_never_retried(self, popen):
        child = popen.return_value
        child.communicate.side_effect = [subprocess.TimeoutExpired('adb', 15), (b'', b'')]
        with self.owner.run(), self.assertRaises(subprocess.TimeoutExpired):
            self.device().click((15, 30), pause=self.owner, generation=0)
        popen.assert_called_once()
        child.kill.assert_called_once()

    def test_resume_after_manual_screen_change_does_not_replay_challenge(self):
        loop = BattleLoop(5)
        loop.completed = 3
        loop.confirm_action('challenge', 1)
        loop.step(None, True, 2)
        loop.after_pause()
        for now in (40, 41, 42):
            self.assertIsNone(loop.step((100, 20), False, now))
        self.assertTrue(loop.settlement_missing)
        self.assertEqual(loop.completed, 3)
        self.assertIsNone(loop.step(None, True, 50))
        self.assertEqual(loop.step(None, True, 51)[0], 'continue')
        loop.step(None, True, 52)
        self.assertEqual(loop.completed, 4)
        self.assertFalse(loop.settlement_missing)

    def test_real_task_loop_requires_two_new_frames_after_pause(self):
        task = ScriptTask(Mock(), None)
        task.config.config_name = 'test-worker'
        task.config.tower_300.tower_300_settings.rounds = 5
        device = Mock()
        with self.owner.run():
            run = self.owner.state()['run']
            frames = iter(('old', 'stale', 'new', 'new'))

            def screenshot():
                frame = next(frames)
                if frame == 'stale':
                    self.panel.set_paused(run, True)
                return frame

            def delay(seconds):
                if self.panel.state()['paused']:
                    self.panel.set_paused(run, False)

            device.screenshot.side_effect = screenshot
            with (patch('tasks.Tower300.script_task.TowerDevice', return_value=device),
                  patch('tasks.Tower300.script_task.Recognition') as vision,
                  patch('tasks.Tower300.script_task.TowerInvitations') as invitations,
                  patch('tasks.Tower300.script_task.consume_handoff', return_value=0),
                  patch('tasks.Tower300.script_task.time.sleep', side_effect=delay)):
                config_path = Path('config') / 'test-worker.json'
                read_text = Path.read_text

                def read(path, *args, **kwargs):
                    if path == config_path:
                        return '{"tower_300":{"scheduler":{"enable":true}}}'
                    return read_text(path, *args, **kwargs)

                invitations.return_value.step.return_value = None
                vision.return_value.observe.side_effect = lambda frame: (
                    (101, 202) if frame == 'new' else (3, 4), False)
                with patch.object(Path, 'read_text', read), self.assertRaises(StopIteration):
                    task._run(self.owner)
            device.click.assert_called_once_with((101, 202), pause=self.owner, generation=2)
            self.assertEqual(vision.return_value.observe.call_count, 3)
            self.assertEqual(task.current_count, 0)


if __name__ == '__main__':
    unittest.main()
