import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from tasks.Mentorship.daily_device import apply_mentor_soul_preset


class PresetConfirmationTests(unittest.TestCase):
    def test_shared_already_equipped_detector_is_used(self):
        device = Mock()
        task = Mock()
        task.I_SOU_SWITCH_3.file = 'tasks/Component/SwitchSoul/ss/ss_sou_switch_3.png'
        row = SimpleNamespace(ocr_text='师徒', box=np.array([[0,330],[50,330],[50,350],[0,350]]))
        reader = Mock()
        reader.detect_and_ocr.return_value = [row]
        with patch('tasks.Mentorship.daily_device.SoulTask', return_value=task), \
                patch('tasks.Mentorship.daily_device.GotoMain') as navigation, \
                patch('tasks.Mentorship.daily_device.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.daily_device.RuleImage') as image, \
                patch('tasks.Mentorship.daily_device.SwitchSoul.preset_already_equipped', return_value=True) as equipped, \
                patch('tasks.Mentorship.daily_device.time.sleep'):
            image.return_value.roi_front = (979,460,24,24)
            self.assertTrue(apply_mentor_soul_preset(Mock(), device))
        equipped.assert_called_once_with(task)
        navigation.return_value._cancel_exit_dialog.assert_called_once()
        task.preset_already_equipped.assert_not_called()
        device.click.assert_called_once_with(991,472,control_name='mentorship_apply_preset')
