import unittest
from unittest.mock import Mock, patch

from tasks.Mentorship.apprentice_souls import _set_souls_lock


class MissingLockTests(unittest.TestCase):
    def test_unknown_lock_does_not_click_or_abort_verified_layer(self):
        task, device = Mock(), Mock()
        task.I_OROCHI_LOCK.match.return_value = False
        task.I_OROCHI_UNLOCK.match.return_value = False
        with patch('tasks.Mentorship.apprentice_souls.time.monotonic', side_effect=[0,1,11]), \
                patch('tasks.Mentorship.apprentice_souls.time.sleep'), \
                patch('tasks.Mentorship.apprentice_souls.detect', return_value=True):
            self.assertFalse(_set_souls_lock(task, device, True))
        device.click.assert_not_called()

    def test_unknown_layer_still_stops(self):
        with patch('tasks.Mentorship.apprentice_souls.detect', return_value=None):
            with self.assertRaisesRegex(RuntimeError, '壹层'):
                _set_souls_lock(Mock(), Mock(), False)
