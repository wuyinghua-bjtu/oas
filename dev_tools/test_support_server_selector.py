import unittest

from tasks.FindJade.navigation import support_server_selector
from module.ocr.base_ocr import OcrMode


class SupportServerSelectorTests(unittest.TestCase):
    def test_existing_character_label_has_margin_and_full_ocr(self):
        rule = support_server_selector()
        self.assertEqual(tuple(rule.roi), (200, 125, 170, 70))
        self.assertEqual(rule.mode, OcrMode.FULL)
        self.assertEqual(rule.keyword, '已有角色')


if __name__ == '__main__':
    unittest.main()
