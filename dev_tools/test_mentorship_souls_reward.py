import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.exception import GamePageUnknownError
from tasks.Mentorship.settlement import dismiss_souls_reward, dismiss_assistant_privacy, dismiss_phone_binding, dismiss_soul_fortune
from tasks.Mentorship.script_task import ScriptTask


class SoulsRewardTests(unittest.TestCase):
    def test_fortune_popup_closes_without_changing_selection(self):
        device = Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='御魂掉落种类可选 选定御魂 活动期间记住我的选择')]
        with patch('tasks.Mentorship.settlement.RuleOcr', return_value=reader), \
                patch('tasks.Mentorship.settlement.GlobalGameAssets.I_UI_BACK_RED') as button:
            button.match.return_value = True
            button.coord.return_value = (1210, 120)
            self.assertTrue(dismiss_soul_fortune(device))
        device.click.assert_called_once_with(1210, 120, control_name='mentorship_close_soul_fortune')

    def test_binding_prompt_goes_back_without_binding(self):
        device = Mock()
        device.active_app_display_id.return_value = 7
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text='关联手机 账号安全保证 绑定奖励 前往绑定')]
        with patch('tasks.Mentorship.settlement.RuleOcr', return_value=reader):
            self.assertTrue(dismiss_phone_binding(device))
        device.click.assert_not_called()
        device.adb_shell.assert_called_once_with(['input', '-d', '7', 'keyevent', '4'])

    def test_privacy_prompt_declines_instead_of_accepting(self):
        device = Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='个人信息收集提示'), SimpleNamespace(ocr_text='网易精灵'),
            SimpleNamespace(ocr_text='暂不使用', box=[[100, 200], [200, 200], [200, 240], [100, 240]]),
            SimpleNamespace(ocr_text='我已知晓')]
        with patch('tasks.Mentorship.settlement.RuleOcr', return_value=reader):
            self.assertTrue(dismiss_assistant_privacy(device))
        device.click.assert_called_once_with(460, 370, control_name='mentorship_decline_assistant')

    def check(self, reward, gold, words):
        device = Mock()
        reader = Mock()
        reader.detect_and_ocr.return_value = [SimpleNamespace(ocr_text=text) for text in words]
        with patch('tasks.Mentorship.settlement.GeneralBattleAssets.I_REWARD.match', return_value=reward), \
                patch('tasks.Mentorship.settlement.GeneralBattleAssets.I_REWARD_GOLD.match', return_value=gold), \
                patch('tasks.Mentorship.settlement.RuleOcr', return_value=reader):
            result = dismiss_souls_reward(device)
        return result, device

    def test_confirmed_reward_can_continue(self):
        result, device = self.check(True, True, ['点击屏幕继续'])
        self.assertTrue(result)
        device.click.assert_called_once_with(640, 680, control_name='mentorship_souls_reward_continue')

    def test_text_without_reward_never_clicks(self):
        result, device = self.check(False, True, ['点击屏幕继续'])
        self.assertFalse(result)
        device.click.assert_not_called()

    def test_reward_without_continue_never_clicks(self):
        result, device = self.check(True, True, ['准备'])
        self.assertFalse(result)
        device.click.assert_not_called()

    def test_unknown_switch_page_recovers_identity_before_retry(self):
        task = SimpleNamespace(read_identity=Mock(return_value='TestApprentice'))
        account = SimpleNamespace(character='TestApprentice')
        with patch('tasks.Mentorship.script_task.GotoMain') as navigation, \
                patch('tasks.Mentorship.script_task.FindJade.switch_support_account',
                   side_effect=GamePageUnknownError) as switch:
            self.assertTrue(ScriptTask.switch_apprentice(task, Mock(), Mock(), account))
        navigation.return_value._cancel_exit_dialog.assert_called_once()
        task.read_identity.assert_called_once()
        switch.assert_called_once()


if __name__ == '__main__':
    unittest.main()
