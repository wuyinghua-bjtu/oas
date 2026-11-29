import unittest
from unittest.mock import patch
from tasks.Mentorship.battle_pair import PairBattle, Battle, Invite, Game, Experience, Gold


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
