import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GameStuckError
from tasks.SixRealms.script_task import ScriptTask


class SixGateTransitionTests(unittest.TestCase):
    def simulate(self, frames, expect_error=False):
        task = Mock()
        states = iter(frames)
        task.screenshot.side_effect = lambda: setattr(task, 'state', next(states))
        task.appear.side_effect = lambda key: (
            (key is task.I_CHECK_EXPLORATION and task.state == 'map')
            or (key is task.I_CHECK_SIX_GATES and task.state == 'gates'))
        label = SimpleNamespace(ocr_text='六道之门', box=[(850, 198), (936, 228)])
        with patch('tasks.SixRealms.script_task.RuleOcr') as factory, \
                patch('tasks.SixRealms.script_task.sleep'):
            factory.side_effect = lambda **kw: Mock(detect_and_ocr=Mock(
                return_value=[label] if kw['name'].endswith('label') else []))
            if expect_error:
                with self.assertRaises(GameStuckError):
                    ScriptTask.enter_six_gates_by_label(task)
            else:
                ScriptTask.enter_six_gates_by_label(task)
        return task.device.click.call_count

    def test_stale_map_then_loading_does_not_end_transition(self):
        self.assertEqual(self.simulate(['map', 'map', 'loading', 'gates']), 1)

    def test_flickering_map_does_not_repeat_entry(self):
        self.assertEqual(self.simulate(['map', 'map', 'map', 'loading', 'map', 'gates']), 1)

    def test_persistent_map_requires_new_checks_and_stops_after_three_taps(self):
        self.assertEqual(self.simulate(['map'] * 13, expect_error=True), 3)
