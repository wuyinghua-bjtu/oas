import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.Mentorship.room_exit import leave_team_room


class RoomExitTests(unittest.TestCase):
    def run_exit(self, frames, labels):
        device = Mock(image=0)
        device.screenshot.side_effect = lambda: setattr(device, 'image', next(frames))
        def rows(image):
            return [SimpleNamespace(ocr_text=text, box=((350, 190), (450, 190),
                                                       (450, 210), (350, 210)))
                    for text in labels.get(image, ())]
        with patch('tasks.Mentorship.room_exit._PROMPT') as reader, \
                patch('tasks.Mentorship.room_exit.Invite.I_GI_IN_ROOM.match',
                      side_effect=lambda image: image in ('room', 'stale_main')), \
                patch('tasks.Mentorship.room_exit.Game.I_CHECK_MAIN.match',
                      side_effect=lambda image: image in ('main', 'stale_main')), \
                patch('tasks.Mentorship.room_exit.Game.I_CHECK_TEAM.match', return_value=False), \
                patch('tasks.Mentorship.room_exit.CourtyardTemplateAssets.menu_visible', return_value=False), \
                patch('tasks.Mentorship.room_exit.time.sleep'), \
                patch('tasks.Mentorship.room_exit.time.monotonic', side_effect=range(100)):
            reader.detect_and_ocr.side_effect = rows
            result = leave_team_room(device, timeout=18)
        return result, device

    def test_already_returned_does_not_click_back(self):
        result, device = self.run_exit(iter(('main', 'main')), {})
        self.assertTrue(result)
        device.click.assert_not_called()

    def test_stale_room_match_does_not_back_out_of_courtyard(self):
        result, device = self.run_exit(iter(('stale_main', 'stale_main')), {})
        self.assertTrue(result)
        device.click.assert_not_called()

    def test_existing_game_exit_is_cancelled_never_confirmed(self):
        result, device = self.run_exit(iter(('dialog', 'main', 'main')),
                                      {'dialog': ('退出游戏', '取消', '确认')})
        self.assertTrue(result)
        device.click.assert_called_once_with(750, 430, control_name='mentorship_cancel_game_exit')

    def test_existing_team_confirmation_is_handled(self):
        result, device = self.run_exit(iter(('dialog', 'main', 'main')),
                                      {'dialog': ('确认退出组队面板吗？', '取消', '确定')})
        self.assertTrue(result)
        device.click.assert_called_once_with(750, 430, control_name='mentorship_room_exit_confirm')

    def test_room_back_is_retried_after_no_effect(self):
        result, device = self.run_exit(iter(('room', 'room', 'room', 'room', 'dialog', 'main', 'main')),
                                      {'dialog': ('退出组队', '确认')})
        self.assertTrue(result)
        self.assertEqual(device.click.call_count, 3)

    def test_unknown_page_times_out_without_clicking(self):
        result, device = self.run_exit(iter(('unknown',) * 20), {})
        self.assertFalse(result)
        device.click.assert_not_called()


if __name__ == '__main__':
    unittest.main()
