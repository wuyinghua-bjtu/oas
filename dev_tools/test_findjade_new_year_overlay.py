import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from tasks.FindJade import black_gold
from tasks.GameUi.page import page_main


class NewYearOverlayTests(unittest.TestCase):
    def setUp(self):
        self.task = Mock()
        self.task.device.image = SimpleNamespace(shape=(720, 1280, 3))
        self.task.appear.return_value = False
        self.dismissed = set()

    def ocr(self, **regions):
        def reader(*args, name, **kwargs):
            return Mock(detect_and_ocr=Mock(return_value=regions.get(name, [])))
        return patch.object(black_gold, 'RuleOcr', side_effect=reader)

    def test_verified_courtyard_dialogue_uses_ocr_button_center_once(self):
        skip = SimpleNamespace(ocr_text='跳 过', box=((56, 17), (114, 17), (114, 48), (56, 48)))
        with self.ocr(findjade_new_year_skip=[skip], findjade_new_year_dialogue=[
                SimpleNamespace(ocr_text='源博雅'), SimpleNamespace(ocr_text='在写新年的祝愿吗？')]):
            self.assertTrue(black_gold.dismiss_new_year_overlay(self.task, self.dismissed))
            self.assertFalse(black_gold.dismiss_new_year_overlay(self.task, self.dismissed))
        self.task.device.click.assert_called_once_with(1185, 47, control_name='findjade_skip_new_year_dialogue')

    def test_unrelated_or_ambiguous_dialogue_is_left_alone(self):
        skip = SimpleNamespace(ocr_text='跳过', box=((56, 17), (114, 17), (114, 48), (56, 48)))
        for buttons, text in (([skip], '源博雅：请选择队伍'), ([skip, skip], '源博雅：新年的祝愿')):
            with self.subTest(buttons=len(buttons), text=text), self.ocr(
                    findjade_new_year_skip=buttons, findjade_new_year_dialogue=[SimpleNamespace(ocr_text=text)]):
                self.assertFalse(black_gold.dismiss_new_year_overlay(self.task, self.dismissed))
        self.task.device.click.assert_not_called()

    def test_letter_requires_close_marker_and_never_clicks_claim(self):
        letter = [SimpleNamespace(ocr_text=text) for text in ('大家的新年愿望', '随信附赠', '领取')]
        with self.ocr(findjade_new_year_letter=letter):
            self.assertFalse(black_gold.dismiss_new_year_overlay(self.task, self.dismissed))
            self.task.appear.side_effect = lambda asset: asset is self.task.I_UI_BACK_RED
            self.task.appear_then_click.return_value = True
            self.assertTrue(black_gold.dismiss_new_year_overlay(self.task, self.dismissed))
            self.assertFalse(black_gold.dismiss_new_year_overlay(self.task, self.dismissed))
        self.task.appear_then_click.assert_called_once_with(self.task.I_UI_BACK_RED, interval=1.5)
        self.task.device.click.assert_not_called()

    def test_board_entry_rescreens_each_overlay_then_opens_the_board(self):
        self.task.black_gold_skin = False
        self.task.ui_get_current_page.return_value = page_main
        self.task.appear_then_click.return_value = True
        with patch.object(black_gold, 'board_visible', side_effect=[False, False, False, False, True]), \
                patch.object(black_gold, 'dismiss_new_year_overlay', side_effect=[True, True, False]), \
                patch.object(black_gold, 'configure') as configure:
            self.assertTrue(black_gold.open_cooperation_board(self.task))
        configure.assert_called_once_with(self.task)
        self.assertEqual(self.task.screenshot.call_count, 5)
        self.assertEqual(self.task.appear_then_click.call_args_list, [call(self.task.I_WQ_SEAL, interval=2)])
