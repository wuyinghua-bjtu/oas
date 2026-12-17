import unittest
from types import SimpleNamespace
from unittest.mock import patch
from module.exception import GameStuckError
from tasks.Mentorship.battle_pair import PairBattle, Battle, Invite, Game, Experience, Gold, FeatureNotice


class Device:
    def __init__(self): self.image, self.clicks = set(), []
    def screenshot(self): pass
    def click(self, x, y, **kwargs): self.clicks.append((x, y))


class PairBattleTests(unittest.TestCase):
    def setUp(self):
        self.patches = []
        binding_patch = patch('tasks.Mentorship.battle_pair.dismiss_phone_binding', return_value=False)
        binding_patch.start()
        self.patches.append(binding_patch)
        reader_patch = patch('tasks.Mentorship.battle_pair.RuleOcr')
        self.reader = reader_patch.start()
        self.reader.return_value.detect_and_ocr.return_value = []
        self.patches.append(reader_patch)
        for owner, names in ((Battle, ('I_FALSE', 'I_EXIT_ENSURE', 'I_EXIT', 'I_PREPARE_HIGHLIGHT',
                                      'I_WIN', 'I_DE_WIN', 'I_REWARD', 'I_REWARD_GOLD', 'I_REWARD_STATISTICS')),
                             (Game, ('I_CHECK_MAIN', 'I_CHECK_TEAM')), (Invite, ('I_GI_SURE',)),
                             (Experience, ('I_EXP_WIN',)), (Gold, ('I_GOLD_WIN',))):
            for name in names:
                asset = getattr(owner, name)
                patcher = patch.object(asset, 'match', side_effect=lambda frame, n=name: n in frame)
                patcher.start()
                self.patches.append(patcher)

    def tearDown(self):
        for patcher in self.patches: patcher.stop()

    @staticmethod
    def rows(*words):
        return [SimpleNamespace(ocr_text=word) for word in words]

    @patch('tasks.Mentorship.battle_pair.time.sleep')
    def test_unlock_after_statistics_requires_fresh_return(self, sleep):
        pair = PairBattle(Device(), Device())
        side = pair.apprentice
        notice = self.rows('休索', '召', '查看缘初手札', '新功能开启', '点击空白处关闭')
        self.reader.return_value.detect_and_ocr.side_effect = [
            self.rows('伤害排名', '获得经验', 'LV.31 升级', '点击空白区域继续'),
            notice, self.rows('同心队', '新功能 开启', '点击空白处 关闭'), [], []]
        self.assertFalse(pair._advance(side))
        self.assertTrue(side.win_seen)
        side.device.image = {'I_CHECK_MAIN'}
        self.assertFalse(pair._advance(side))
        self.assertFalse(side.returned)
        self.assertEqual(side.device.clicks, [(640, 695), (900, 600)])
        self.assertTrue(pair._advance(side))
        self.assertFalse(pair.mentor.returned)
        self.assertEqual(pair.mentor.device.clicks, [])

    def test_notice_is_not_battle_evidence(self):
        pair = PairBattle(Device(), Device())
        self.reader.return_value.detect_and_ocr.return_value = self.rows('新功能开启', '点击空白处关闭')
        pair.apprentice.device.image = {'I_CHECK_MAIN', 'I_REWARD'}
        self.assertFalse(pair._advance(pair.apprentice))
        self.assertFalse(pair.apprentice.win_seen)
        self.assertEqual(pair.apprentice.device.clicks, [])

    def test_unlock_requires_both_labels_and_no_confirmation(self):
        self.assertTrue(FeatureNotice.visible('同心队 新功能 点击空白处关闭'))
        for words in ('新功能开启', '点击空白处关闭', '新功能开启 点击屏幕继续',
                      '新功能开启 点击空白处关闭 确认 取消', '新功能开启 购买 点击空白处关闭'):
            with self.subTest(words=words):
                self.assertFalse(FeatureNotice.visible(words))

    @patch('tasks.Mentorship.battle_pair.time.sleep')
    def test_changed_frame_never_receives_stale_tap(self, sleep):
        pair = PairBattle(Device(), Device())
        pair.apprentice.win_seen = True
        self.reader.return_value.detect_and_ocr.side_effect = [
            self.rows('新功能开启', '点击空白处关闭'), self.rows('确认', '取消')]
        self.assertFalse(pair._advance(pair.apprentice))
        self.assertEqual(pair.apprentice.device.clicks, [])

    @patch('tasks.Mentorship.battle_pair.time.sleep')
    def test_missed_tap_rechecks_before_retry(self, sleep):
        pair = PairBattle(Device(), Device())
        side = pair.apprentice
        side.win_seen = True
        notice = self.rows('新功能开启', '点击空白处关闭')
        self.reader.return_value.detect_and_ocr.side_effect = [notice] * 4 + [[]]
        with patch('tasks.Mentorship.battle_pair.detect', return_value=None):
            self.assertFalse(pair._advance(side, guardian=True))
        self.assertEqual(side.device.clicks, [(900, 600)] * 2)
        self.assertFalse(side.returned)

    @patch('tasks.Mentorship.battle_pair.time.sleep')
    def test_persistent_notice_stops_after_two_taps_even_with_ocr_gap(self, sleep):
        pair = PairBattle(Device(), Device())
        side = pair.apprentice
        side.win_seen = True
        notice = self.rows('新功能开启', '点击空白处关闭')
        self.reader.return_value.detect_and_ocr.side_effect = [notice, notice, []] + [notice] * 5
        self.assertFalse(pair._advance(side))
        with self.assertRaisesRegex(GameStuckError, '新功能开启'):
            pair._advance(side)
        self.assertEqual(side.device.clicks, [(900, 600)] * 2)
        self.assertFalse(side.returned)
        self.assertEqual(pair.mentor.feature_notice.attempts, 0)

    def test_stone_requires_ready_exit_confirmation_and_return(self):
        mentor, pupil = Device(), Device()
        pair = PairBattle(mentor, pupil)
        side = pair.mentor
        mentor.image = {'I_PREPARE_HIGHLIGHT'}
        self.assertFalse(pair._advance(side, True))
        self.assertTrue(side.ready_clicked)
        side.last_action = 0
        mentor.image = {'I_EXIT'}
        self.assertFalse(pair._advance(side, True))
        side.last_action = 0
        mentor.image = {'I_CHECK_MAIN'}
        self.assertFalse(pair._advance(side, True))
        mentor.image = {'I_EXIT_ENSURE'}
        self.assertFalse(pair._advance(side, True))
        mentor.image = {'I_CHECK_MAIN'}
        self.assertTrue(pair._advance(side, True))
        self.assertEqual(mentor.clicks, [(1180, 590), (37, 33), (755, 438)])
        self.assertFalse(pair.apprentice.returned)

    def test_apprentice_return_without_victory_is_not_completion(self):
        pair = PairBattle(Device(), Device())
        side = pair.apprentice
        side.device.image = {'I_CHECK_MAIN'}
        self.assertFalse(pair._advance(side))
        side.device.image = {'I_WIN'}
        self.assertFalse(pair._advance(side))
        side.device.image = {'I_CHECK_MAIN'}
        self.assertTrue(pair._advance(side))

    def test_reward_without_previous_victory_is_settled(self):
        pair = PairBattle(Device(), Device())
        side = pair.apprentice
        side.device.image = {'I_REWARD'}
        self.assertFalse(pair._advance(side))
        self.assertTrue(side.win_seen)
        self.assertEqual(side.device.clicks, [(1060, 560)])
        side.device.image = {'I_CHECK_MAIN'}
        self.assertTrue(pair._advance(side))

    def test_finished_side_is_not_captured_again(self):
        from unittest.mock import Mock
        pair = PairBattle(Mock(), Device())
        pair.mentor.returned = True
        self.assertTrue(pair._advance(pair.mentor))
        pair.mentor.device.screenshot.assert_not_called()

    def test_guardian_experience_results_are_dismissed(self):
        from types import SimpleNamespace
        pair = PairBattle(Device(), Device())
        self.reader.return_value.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='EXP+15000 EXP+30000 EXP+30000 点击屏幕继续')]
        with patch('tasks.Mentorship.battle_pair.detect', return_value=None):
            self.assertFalse(pair._advance(pair.apprentice, guardian=True))
        self.assertTrue(pair.apprentice.win_seen)
        self.assertEqual(pair.apprentice.device.clicks, [(640, 695)])

    def test_normal_experience_results_are_dismissed(self):
        from types import SimpleNamespace
        pair = PairBattle(Device(), Device())
        self.reader.return_value.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='EXP+15000 EXP+30000 EXP+30000 点击屏幕继续')]
        self.assertFalse(pair._advance(pair.apprentice))
        self.assertTrue(pair.apprentice.win_seen)
        self.assertEqual(pair.apprentice.device.clicks, [(640, 695)])

    def test_statistics_without_template_are_dismissed(self):
        from types import SimpleNamespace
        pair = PairBattle(Device(), Device())
        self.reader.return_value.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='伤害排名 获得经验 点击空白区域继续')]
        self.assertFalse(pair._advance(pair.apprentice))
        self.assertTrue(pair.apprentice.win_seen)
        self.assertEqual(pair.apprentice.device.clicks, [(640, 695)])

    def test_guardian_prompt_is_cancelled_before_master_return(self):
        pair = PairBattle(Device(), Device())
        side = pair.mentor
        side.win_seen = True
        side.device.image = {'prompt', 'I_CHECK_MAIN'}
        with patch('tasks.Mentorship.battle_pair.detect',
                   side_effect=lambda frame, kind: kind == 'guard_continue_prompt' and 'prompt' in frame):
            self.assertFalse(pair._advance(side, guardian=True))
        self.assertFalse(side.returned)
        self.assertEqual(side.device.clicks, [(525, 438)])
        side.device.image = {'guard_entry'}
        with patch('tasks.Mentorship.battle_pair.detect',
                   side_effect=lambda frame, kind: kind == 'guard_entry' and kind in frame):
            self.assertTrue(pair._advance(side, guardian=True))

    def test_observed_statistics_ocr_variant_is_dismissed(self):
        from types import SimpleNamespace
        pair = PairBattle(Device(), Device())
        self.reader.return_value.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='防害排名 得经验 EXP+86625 点击空白区域继续')]
        self.assertFalse(pair._advance(pair.apprentice))
        self.assertTrue(pair.apprentice.win_seen)
        self.assertEqual(pair.apprentice.device.clicks, [(640, 695)])


if __name__ == '__main__': unittest.main()
