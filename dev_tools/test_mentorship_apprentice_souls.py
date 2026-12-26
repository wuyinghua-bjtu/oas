import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.Mentorship.apprentice_souls import AssistQuotaExhausted, run_apprentice_souls
from module.config.local_values import local_text


class ApprenticeSoulsTests(unittest.TestCase):
    def test_confirmed_ordinary_first_slot_skips_without_swiping_or_battling(self):
        module = 'tasks.Mentorship.apprentice_souls.'
        device = Mock()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'souls.json'
            with patch(module + 'Path', side_effect=lambda value: path.parent if value == 'log/mentorship' else Path(value)), \
                    patch(module + 'OrochiTask') as task, \
                    patch(module + 'enter_souls_page', return_value=True), \
                    patch(module + 'detect', return_value=True), \
                    patch(module + '_set_souls_lock'), \
                    patch(module + '_start_souls_preparation'), \
                    patch(module + '_leave_preparation', return_value=True), \
                    patch(module + 'time.sleep'), \
                    patch(module + '_first_assist_state', return_value=('absent', (0, 85))) as first:
                task.return_value.is_in_real_battle.return_value = False
                task.return_value.battle_result_visible.return_value = False
                with self.assertRaises(AssistQuotaExhausted):
                    run_apprentice_souls(SimpleNamespace(config_name='oas_leveling'), device,
                                         day=date(2026, 10, 31))
            self.assertEqual(first.call_count, 2)
            task.return_value.run_general_battle.assert_not_called()
            device.swipe.assert_not_called()
            (ledger,) = (path.parent / 'oas_leveling').glob('souls_*.json')
            record = json.loads(ledger.read_text(encoding='utf-8'))
            self.assertTrue(record['assist_quota_exhausted'])
            self.assertEqual(record['confirmed_wins'], 0)
            self.assertFalse(record['pending'])

    def test_already_skipped_for_the_day_returns_without_device_access(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'souls.json'
            path.write_text(json.dumps({'date': '2026-10-31', 'confirmed_wins': 4, 'pending': False,
                                        'assist_quota_exhausted': True,
                                        'character': local_text('LOCAL_SUPPORT_004'), 'server': '砂狐乐园'}),
                            encoding='utf-8')
            with patch('tasks.Mentorship.apprentice_souls.Path') as mocked_path:
                mocked_path.return_value.__truediv__.return_value.__truediv__.return_value = path
                with patch('tasks.Mentorship.apprentice_souls.OrochiTask') as task:
                    with self.assertRaises(AssistQuotaExhausted):
                        run_apprentice_souls(SimpleNamespace(config_name='oas_leveling'), object(),
                                             day=date(2026, 10, 31))
                    task.assert_not_called()

    def test_pending_result_stops_before_device_access(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'souls.json'
            path.write_text(json.dumps({'date': '2026-10-31', 'confirmed_wins': 3, 'pending': True}),
                            encoding='utf-8')
            with patch('tasks.Mentorship.apprentice_souls.Path') as mocked_path:
                mocked_path.return_value.__truediv__.return_value.__truediv__.return_value = path
                with patch('tasks.Mentorship.apprentice_souls.OrochiTask') as task:
                    with self.assertRaisesRegex(RuntimeError, '未确认'):
                        run_apprentice_souls(SimpleNamespace(config_name='oas_leveling'), object(),
                                             day=date(2026, 10, 31))
                    task.assert_not_called()

    def test_completed_count_does_not_repeat(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'souls.json'
            path.write_text(json.dumps({'date': '2026-10-31', 'confirmed_wins': 15, 'pending': False,
                                        'character': local_text('LOCAL_SUPPORT_004'), 'server': '砂狐乐园'}),
                            encoding='utf-8')
            with patch('tasks.Mentorship.apprentice_souls.Path') as mocked_path:
                mocked_path.return_value.__truediv__.return_value.__truediv__.return_value = path
                with patch('tasks.Mentorship.apprentice_souls.OrochiTask') as task:
                    self.assertEqual(run_apprentice_souls(SimpleNamespace(config_name='oas_leveling'), object(),
                                                           day=date(2026, 10, 31)), 15)
                    task.assert_not_called()


if __name__ == '__main__':
    unittest.main()
