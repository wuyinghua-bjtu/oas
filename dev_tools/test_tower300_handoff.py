import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from module.exception import TaskEnd
from tasks.Tower300.handoff import consume_handoff, prepare_handoff, settled_count
from tasks.Tower300.script_task import ScriptTask


def log(*events):
    return '\n'.join('2026-12-18 09:00:00.000 | script_task.py:0055 | INFO | ' + e for e in events)


class HandoffTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'transfer.json'
        paths = patch('tasks.Tower300.handoff._path', return_value=self.path)
        paths.start()
        self.addCleanup(paths.stop)
        pid = patch('tasks.Tower300.handoff.psutil.pid_exists', return_value=False)
        self.alive = pid.start()
        self.addCleanup(pid.stop)
        self.args = ('profile', {'serial': 'a'}, 200)
        self.events = ['爬塔300启动', '点击挑战', '爬塔300已结算 43/200', '点击结算空白处', '爬塔300开关关闭，停止']

    def prepare(self):
        return prepare_handoff(*self.args, 1234, log(*self.events))

    def test_single_use(self):
        self.assertEqual(consume_handoff(*self.args), 0)
        self.assertEqual(self.prepare(), 43)
        self.assertEqual(consume_handoff(*self.args), 43)
        self.assertEqual(consume_handoff(*self.args), 0)

    def test_reject_unsettled_or_wrong_run(self):
        for events in (self.events[:-1], self.events[:-1] + ['点击挑战', self.events[-1]],
                       self.events + ['爬塔300启动'], self.events + ['点击挑战'],
                       ['爬塔300已结算 200/200', self.events[-1]]):
            with self.assertRaises(ValueError):
                settled_count(log(*events), 200)
        with self.assertRaises(ValueError):
            settled_count(log(*self.events), 201)

    def test_live_owner_rejected(self):
        self.alive.return_value = True
        with self.assertRaises(RuntimeError):
            self.prepare()
        self.assertFalse(self.path.exists())

    def test_mismatch_expiry_and_pid_reuse_do_not_consume(self):
        self.prepare()
        for args in (('other', self.args[1], 200), ('profile', {}, 200), (*self.args[:2], 300)):
            with self.assertRaises(RuntimeError):
                consume_handoff(*args)
        with patch('tasks.Tower300.handoff.time.time', return_value=1e10), self.assertRaises(RuntimeError):
            consume_handoff(*self.args)
        self.alive.return_value = True
        with self.assertRaises(RuntimeError):
            consume_handoff(*self.args)
        self.assertTrue(self.path.exists())

    def test_already_counted_reward_then_one_more_battle(self):
        self.prepare()
        config = Mock(config_name='profile')
        config.tower_300.tower_300_settings.rounds = 200
        task = ScriptTask(config, None)
        challenge = ((1160, 620), False)
        ended = (None, True)
        with patch('tasks.Tower300.script_task.TowerDevice') as device, patch(
                'tasks.Tower300.script_task.Recognition') as vision, patch(
                'tasks.Tower300.script_task.TowerInvitations') as invites, patch(
                'tasks.Tower300.script_task.Path') as path, patch(
                'tasks.Tower300.script_task.time') as clock:
            device.return_value.settings = self.args[1]
            invites.return_value.step.return_value = None
            vision.return_value.observe.side_effect = [ended, ended, challenge, challenge, ended, ended]
            clock.monotonic.side_effect = range(0, 100, 5)
            (path.return_value / 'profile.json').read_text.side_effect = [
                '{"tower_300":{"scheduler":{"enable":true}}}'] * 6 + ['{}']
            with self.assertRaises(TaskEnd):
                task._run()
            self.assertEqual(task.current_count, 44)
            self.assertEqual(device.return_value.click.call_count, 3)
