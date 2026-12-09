import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.Mentorship.daily_device import run_verified_daily
from tasks.Mentorship.guardian_device import (
    GuardianDevices, GuardianDailyExhausted, guardian_daily_exhausted)


class GuardianDailyExhaustedTests(unittest.TestCase):
    def read_toast(self, text, entry=True):
        with patch('tasks.Mentorship.guardian_device.detect', return_value=entry), \
                patch('tasks.Mentorship.guardian_device.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.return_value = [SimpleNamespace(ocr_text=text)]
            return guardian_daily_exhausted(object())

    def test_exact_exhausted_toast_on_activity_screen(self):
        self.assertTrue(self.read_toast(' 当天次数 已用完 '))

    def test_unknown_toast_or_screen_is_not_exhaustion(self):
        self.assertFalse(self.read_toast('连接失败'))
        self.assertFalse(self.read_toast('当天次数已用完', entry=False))
        self.assertFalse(self.read_toast('剩余挑战次数：5/5'))

    def test_entry_observes_exhaustion_without_repeated_clicks(self):
        mentor, apprentice = Mock(), Mock()
        pair = GuardianDevices(mentor, apprentice, 'apprentice')
        pair._capture = Mock(return_value=object())
        pair._leave_room = Mock(return_value=True)
        def detect_screen(image, kind):
            return kind == 'guard_entry'
        pair._wait = lambda device, predicate, timeout: predicate(object())
        with patch('tasks.Mentorship.guardian_device.detect', side_effect=detect_screen), \
                patch('tasks.Mentorship.guardian_device.time.sleep'), \
                patch('tasks.Mentorship.guardian_device.guardian_daily_exhausted', return_value=True):
            with self.assertRaises(GuardianDailyExhausted):
                pair.invite_and_lock()
        mentor.click.assert_called_once()
        apprentice.click.assert_not_called()
        pair._leave_room.assert_called_once()

    def test_daily_continues_normal_activities_without_fake_settlement(self):
        with ExitStack() as stack:
            mocks = {name: stack.enter_context(patch('tasks.Mentorship.daily_device.' + name))
                     for name in ('apply_mentor_soul_preset', 'GameUi', 'GeneralRoom',
                                  'NormalDevices', 'MasterBuffs', 'go_activity_menu',
                                  'read_remaining', 'GuardianDevices', 'PairBattle',
                                  'read_normal_remaining')}
            mocks['go_activity_menu'].return_value = True
            mocks['read_remaining'].return_value = 5
            mocks['read_normal_remaining'].return_value = 0
            guardian = mocks['GuardianDevices'].return_value
            guardian.invite_and_lock.side_effect = GuardianDailyExhausted('当天次数已用完')
            self.assertTrue(run_verified_daily(Mock(), Mock(), Mock(), 'apprentice',
                                              apprentice_config=Mock(config_name='oas_leveling'),
                                              activities=('guardian', 'experience', 'gold')))
            guardian.invite_and_lock.assert_called_once()
            guardian.start.assert_not_called()
            mocks['PairBattle'].assert_not_called()
            self.assertEqual(mocks['read_normal_remaining'].call_count, 2)


if __name__ == '__main__':
    unittest.main()
