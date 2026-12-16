import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from module.exception import GameStuckError
from tasks.GameUi.login_page import LoginOverlay, current_login_page_visible


class LoginOverlayTests(unittest.TestCase):
    def setUp(self):
        image = np.full((720, 1280, 3), 102, dtype=np.uint8)
        image[350:370, 630:650] = 255
        self.device = SimpleNamespace(image=image, click=Mock())
        self.overlay = LoginOverlay()
        page = patch('tasks.GameUi.login_page._login_sidebar_visible', return_value=True)
        self.visible = page.start()
        self.sidebar = page
        self.addCleanup(page.stop)

    def test_mask_waits_without_taps_and_releases_on_fresh_entry(self):
        with patch('tasks.GameUi.login_page.time.monotonic', side_effect=[0, 74, 76]):
            self.assertTrue(self.overlay.handle(self.device))
            self.assertTrue(self.overlay.handle(self.device))
            self.device.image[580:600, 620:650] = 255
            self.assertFalse(self.overlay.handle(self.device))
            self.device.image[580:600, 620:650] = 102
            self.assertTrue(self.overlay.handle(self.device))
        self.device.click.assert_not_called()

    def test_persistent_spinner_has_a_deadline(self):
        with patch('tasks.GameUi.login_page.time.monotonic', side_effect=[0, 75]):
            self.assertTrue(self.overlay.handle(self.device))
            with self.assertRaisesRegex(GameStuckError, '75s'):
                self.overlay.handle(self.device)
        self.device.click.assert_not_called()

    def dialog(self, labels, x=444):
        self.device.image[240:480, 315:965] = 255
        rows = [SimpleNamespace(ocr_text=s, box=[(x-10, 250), (x+10, 280)]) for s in labels]
        with patch('tasks.GameUi.login_page.RuleOcr') as reader:
            reader.return_value.detect_and_ocr.side_effect = [[Mock(ocr_text='进入游戏')], rows]
            return self.overlay.handle(self.device)

    def test_only_cancel_is_clicked_and_retries_are_bounded(self):
        labels = ['退出游戏', '角定要退出游戏?', '取消', '确认']
        for _ in range(3):
            self.assertTrue(self.dialog(labels))
        with self.assertRaises(GameStuckError):
            self.dialog(labels)
        self.assertEqual(self.device.click.call_count, 3)
        self.device.click.assert_called_with(804, 440, control_name='LOGIN_CANCEL_EXIT')

    def test_ambiguous_or_displaced_cancel_never_taps(self):
        for labels, x in [(['退出游戏', '确认'], 444), (['退出游戏', '取消', '确认'], 529),
                          (['退出游戏', '取消', '取消', '确认'], 444)]:
            with self.assertRaises(GameStuckError):
                self.dialog(labels, x)
        self.device.click.assert_not_called()

    def test_other_pages_and_sdk_messages_pass_through(self):
        self.assertFalse(self.dialog(['客户端需要更新', '重启游戏']))
        self.visible.return_value = False
        self.assertFalse(self.dialog(['退出游戏', '确认', '取消']))
        self.device.click.assert_not_called()

    def test_dimmed_entry_still_needs_sdk_sidebar(self):
        self.sidebar.stop()
        for labels, expected in [(['用户中心', '扫码', '反馈'], True), (['反馈'], False)]:
            with patch('tasks.GameUi.login_page.RuleOcr') as reader:
                reader.return_value.detect_and_ocr.side_effect = [
                    [Mock(ocr_text='入游戏')], [Mock(ocr_text=text) for text in labels]]
                self.assertEqual(current_login_page_visible(self.device.image), expected)
