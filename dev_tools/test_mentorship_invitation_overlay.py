import time
import unittest
from unittest.mock import Mock, patch

import numpy as np

from tasks.Mentorship import invitation
from tasks.GlobalGame.assets import GlobalGameAssets


class InvitationOverlayTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    def test_sdk_needs_title_menu_and_close_icon(self):
        self.frame[99:111, 550:725] = 244
        self.frame[112:140, 1051:1081] = 244
        crop = self.frame[112:140, 1051:1081]
        for x, y in ((5, 6), (22, 6), (5, 19), (22, 19)):
            crop[y:y+2, x:x+2] = 160
        with patch.object(invitation, '_overlay_labels',
                          side_effect=[{'用户中心'}, {'登录管理', '隐私政策'}]):
            self.assertEqual(invitation._invitation_overlay(self.frame), ('sdk', (1065, 125)))
        with patch.object(invitation, '_overlay_labels',
                          side_effect=[{'用户中心'}, {'登录管理'}]):
            self.assertEqual(invitation._invitation_overlay(self.frame), ('sdk', None))
        crop[:] = 244
        with patch.object(invitation, '_overlay_labels',
                          side_effect=[{'用户中心'}, {'登录管理', '隐私政策'}]):
            self.assertEqual(invitation._invitation_overlay(self.frame), ('sdk', None))
        with patch.object(invitation, '_overlay_labels', return_value={'设置'}):
            self.assertIsNone(invitation._invitation_overlay(self.frame))

    def test_chat_requires_undimmed_arrow(self):
        rule = GlobalGameAssets.I_CHAT_CLOSE_BUTTON
        x, y, w, h = rule.roi_back
        self.frame[y:y+h, x:x+w] = rule.image
        self.assertEqual(invitation._invitation_overlay(self.frame), ('chat', (657, 406)))
        self.frame[:] //= 2
        self.assertIsNone(invitation._invitation_overlay(self.frame))

    def test_confirm_close_on_fresh_frame(self):
        device = Mock()
        with patch.object(invitation, '_invitation_overlay', side_effect=[('chat', (657, 406)), None]), \
                patch.object(invitation.time, 'sleep'):
            self.assertTrue(invitation._clear_invitation_overlays(device, time.monotonic() + 5))
        device.click.assert_called_once_with(657, 406, control_name='mentorship_invitation_close_chat')
        device.screenshot.assert_called_once_with()

    def test_overlay_still_visible_blocks_send_after_bounded_attempts(self):
        device, send = Mock(), Mock()
        with patch.object(invitation, '_invitation_overlay', return_value=('sdk', (1065, 125))), \
                patch.object(invitation, 'wait_invitation_session_ready', return_value=True), \
                patch.object(invitation.time, 'sleep'):
            self.assertFalse(invitation.invite_guard_with_listener(device, send))
        self.assertEqual(device.click.call_count, 2)
        send.assert_not_called()

    def test_unknown_close_button_is_never_clicked(self):
        device = Mock()
        with patch.object(invitation, '_invitation_overlay', return_value=('sdk', None)):
            self.assertFalse(invitation._clear_invitation_overlays(device, time.monotonic() + 5))
        device.click.assert_not_called()

    def test_listener_checks_blocking_overlay_before_trying_to_accept(self):
        device, ready = Mock(), Mock()
        with patch.object(invitation, '_clear_invitation_overlays', return_value=False), \
                patch.object(invitation, 'guard_accept_position') as recognize:
            self.assertFalse(invitation.accept_guard_invitation(device, ready=ready))
        ready.set.assert_not_called()
        recognize.assert_not_called()
        device.click.assert_not_called()

    def test_listener_does_not_tap_a_transient_invite_control(self):
        device = Mock(image=self.frame)
        with patch.object(invitation.time, 'monotonic',
                          side_effect=[10, 10.1, 10.1, 10.1, 10.3, 10.3, 10.3, 10.5, 10.5, 10.5, 11]), \
                patch.object(invitation.time, 'sleep'), \
                patch.object(invitation, 'guard_accept_position', side_effect=[(140, 250), None, (140, 250)]):
            self.assertFalse(invitation.accept_guard_invitation(device, timeout=1))
        device.click.assert_not_called()

    def test_listener_taps_stable_control_and_verifies_room(self):
        device = Mock(image=self.frame)
        with patch.object(invitation.time, 'monotonic',
                          side_effect=[10, 10.1, 10.1, 10.1, 10.3, 10.3, 10.3, 10.5, 10.5]), \
                patch.object(invitation.time, 'sleep'), \
                patch.object(invitation, 'guard_accept_position', side_effect=[(140, 250), (141, 250)]), \
                patch.object(invitation, 'detect', return_value=True):
            self.assertTrue(invitation.accept_guard_invitation(device, timeout=1))
        device.click.assert_called_once_with(141, 250, control_name='mentorship_accept_guard_invitation')
