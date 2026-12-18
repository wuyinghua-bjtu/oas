import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import ValidationError

from module.config.config_menu import ConfigMenu
from module.config.config_model import ConfigModel
from module.config.utils import convert_to_underscore
from module.exception import GameStuckError, TaskEnd
from module.server.i18n import I18n
from tasks.Tower300.battle_loop import BattleLoop
from tasks.Tower300.config import Tower300Settings
from tasks.Tower300.vision import Recognition


class BattleLoopTests(unittest.TestCase):
    point = (1167, 626)

    def settle(self, loop, now=10):
        loop.step(None, True, now)
        return loop.step(None, True, now + .5)

    def start(self, loop):
        self.assertIsNone(loop.step(self.point, False, 0))
        decision = loop.step(self.point, False, .5)
        self.assertEqual(decision, ('challenge', self.point))
        loop.confirm_action(decision[0], .5)

    def test_unknown_frames_never_click(self):
        loop = BattleLoop(430)
        for now in (0, 1, 3000, 9000):
            self.assertIsNone(loop.step(None, False, now))
        self.assertEqual(loop.completed, 0)

    def test_single_frame_does_not_click(self):
        loop = BattleLoop()
        self.assertIsNone(loop.step(self.point, False, 0))
        self.assertIsNone(loop.step(None, True, 1))

    def test_challenge_requires_successful_click_to_count(self):
        loop = BattleLoop(430)
        loop.step(self.point, False, 0)
        loop.step(self.point, False, 1)
        self.settle(loop)
        self.assertEqual(loop.completed, 0)

    def test_existing_settlement_not_counted(self):
        loop = BattleLoop(430)
        self.assertEqual(self.settle(loop), ('continue', (640, 680)))
        self.assertEqual(loop.completed, 0)

    def test_multiple_reward_pages_count_once(self):
        loop = BattleLoop(430)
        self.start(loop)
        self.settle(loop)
        for now in (11, 12, 13, 15):
            loop.step(None, True, now)
        self.assertEqual(loop.completed, 1)

    def test_limit_exits_settlement_before_stop(self):
        loop = BattleLoop(1)
        self.start(loop)
        self.assertEqual(self.settle(loop), ('continue', (640, 680)))
        loop.confirm_action('continue', 10.5)
        self.assertIsNone(loop.step(self.point, False, 11))
        self.assertEqual(loop.step(self.point, False, 11.5), ('stop', None))

    def test_zero_is_unlimited_without_time_cap(self):
        loop = BattleLoop(0)
        self.start(loop)
        self.settle(loop)
        loop.confirm_action('continue', 10.5)
        loop.step(self.point, False, 9000)
        self.assertEqual(loop.step(self.point, False, 9001), ('challenge', self.point))

    def test_click_intervals(self):
        loop = BattleLoop()
        self.start(loop)
        self.assertIsNone(loop.step(self.point, False, 1))
        self.assertEqual(loop.step(self.point, False, 5), ('challenge', self.point))

    def test_negative_rounds_rejected(self):
        with self.assertRaises(ValueError):
            BattleLoop(-1)
        with self.assertRaises(ValidationError):
            Tower300Settings(rounds=-1)


class RecognitionTests(unittest.TestCase):
    def detector(self, rows):
        vision = object.__new__(Recognition)
        vision.challenge = Mock()
        vision.challenge.detect_and_ocr.return_value = rows
        vision.footer = Mock()
        vision.footer.detect_and_ocr.return_value = []
        vision.templates = [Mock()]
        vision.templates[0].match.return_value = False
        return vision

    def row(self, text):
        return SimpleNamespace(ocr_text=text, box=((70, 80), (100, 80), (100, 100), (70, 100)))

    def test_only_exact_challenge_and_roi_offset(self):
        vision = self.detector([self.row(' 挑 战 ')])
        self.assertEqual(vision.find_challenge(None), (1165, 625))
        vision.challenge.detect_and_ocr.return_value = [self.row('挑战次数')]
        self.assertIsNone(vision.find_challenge(None))

    def test_ambiguous_challenge_does_not_click(self):
        vision = self.detector([self.row('挑战'), self.row('挑战')])
        self.assertIsNone(vision.find_challenge(None))

    def test_challenge_takes_priority_over_reward(self):
        vision = self.detector([self.row('挑战')])
        self.assertEqual(vision.observe(None), ((1165, 625), False))
        vision.templates[0].match.assert_not_called()

    def test_footer_requires_supported_continue_text(self):
        vision = self.detector([])
        vision.footer.detect_and_ocr.return_value = [self.row('点击空白处继续')]
        self.assertTrue(vision.battle_ended(None))
        vision.footer.detect_and_ocr.return_value = [self.row('继续挑战')]
        self.assertFalse(vision.battle_ended(None))


class IntegrationTests(unittest.TestCase):
    def test_manual_tower_selected_without_queue_or_other_task(self):
        from datetime import datetime
        from script import Script
        runner = object.__new__(Script)
        runner.config = Mock()
        tower = SimpleNamespace(command='Tower300', next_run=datetime(2023, 1, 1))
        runner.config.get_next.return_value = SimpleNamespace(command='WantedQuests')
        runner.config.pending_task = [tower]
        runner.state_queue = None
        runner._try_acquire_queue_token = Mock(side_effect=AssertionError('queue navigation'))
        self.assertEqual(runner.get_next_task(), 'Tower300')
        runner._try_acquire_queue_token.assert_not_called()

    def test_menu_schema_defaults_and_numeric_keys(self):
        self.assertIn('Tower300', ConfigMenu().menu['Activity Task'])
        model = ConfigModel()
        self.assertEqual(ConfigModel.type('tower_300'), 'Tower300')
        self.assertEqual(convert_to_underscore('Tower300'), 'tower_300')
        self.assertFalse(model.tower_300.scheduler.enable)
        self.assertEqual(model.tower_300.tower_300_settings.rounds, 200)
        self.assertTrue(json.loads(model.gui_args('Tower300')))
        self.assertTrue(model.script_task('Tower300'))
        self.assertEqual(I18n.trans_zh_cn('Tower300'), '爬塔300')

    @patch('tasks.Tower300.script_task.ScriptTask')
    def test_dispatch_never_constructs_generic_device_or_recovers(self, task_class):
        from script import Script
        runner = object.__new__(Script)
        runner.config = Mock()
        runner._try_acquire_queue_token = Mock(side_effect=AssertionError('queue navigation'))
        runner._handle_recoverable_failure = Mock(side_effect=AssertionError('automatic recovery'))
        runner._report_final_failure = Mock()
        task_class.return_value.run.side_effect = GameStuckError('capture unavailable')
        self.assertTrue(runner.run('Tower300'))
        task_class.assert_called_once_with(config=runner.config, device=None)
        self.assertTrue(runner._script_end_requested)
        self.assertNotIn('device', runner.__dict__)
        runner._handle_recoverable_failure.assert_not_called()
        runner._try_acquire_queue_token.assert_not_called()

    @patch('tasks.Tower300.script_task.ScriptTask')
    def test_normal_task_end_stops_scheduler(self, task_class):
        from script import Script
        runner = object.__new__(Script)
        runner.config = Mock()
        runner._report_final_failure = Mock()
        task_class.return_value.run.side_effect = TaskEnd
        self.assertTrue(runner.run('Tower300'))
        self.assertTrue(runner._script_end_requested)
        runner._report_final_failure.assert_not_called()


if __name__ == '__main__':
    unittest.main()
