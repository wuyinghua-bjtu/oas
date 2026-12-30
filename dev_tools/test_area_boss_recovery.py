import unittest
import numpy as np
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from module.exception import GameSessionExpiredError, GameStuckError
from tasks.AreaBoss.script_task import (NoEligibleBounty, ScriptTask, _AREA_BOSS_TIMEZONE,
                                        _area_boss_game_day)
from tasks.GameUi.page import page_area_boss, page_login, page_main, page_shikigami_records


class AreaBossRecoveryTests(unittest.TestCase):
    def setUp(self):
        header_patch = patch('tasks.AreaBoss.script_task.RuleOcr')
        self.header_rule = header_patch.start().return_value
        self.header_rule.detect_and_ocr.return_value = []
        self.addCleanup(header_patch.stop)

    def test_detail_header_fallback_ignores_difficulty_and_species(self):
        task = self.detail_name_task(['', ''])
        self.header_rule.detect_and_ocr.return_value = [
            SimpleNamespace(ocr_text='忠江', box=np.array([[128, 42], [232, 103]])),
            SimpleNamespace(ocr_text='难度选择', box=np.array([[141, 123], [255, 156]])),
            SimpleNamespace(ocr_text='海坊', box=np.array([[648, 106], [685, 179]]))]
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertEqual(ScriptTask._read_detail_name(task), '忠江')

    def detail_name_task(self, readings):
        return SimpleNamespace(
            screenshot=Mock(), device=SimpleNamespace(image=None),
            O_AB_BOSS_NAME=SimpleNamespace(detect_and_ocr=Mock(side_effect=[
                [SimpleNamespace(ocr_text=text)] if text else [] for text in readings])))

    def test_detail_name_waits_for_transition(self):
        task = self.detail_name_task(['', '', '地中海', '地中海'])
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertEqual(ScriptTask._read_detail_name(task), '地中海')
        self.assertEqual(task.screenshot.call_count, 4)

    def test_detail_name_requires_consecutive_confirmation(self):
        task = self.detail_name_task(['怒江', '', '地中海', '怒江', '地中海', '地中海'])
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertEqual(ScriptTask._read_detail_name(task), '地中海')
        self.assertEqual(task.screenshot.call_count, 6)

    def test_detail_name_empty_or_unstable_is_bounded(self):
        for readings in ([''] * 8, ['怒江', '地中海'] * 4):
            task = self.detail_name_task(readings)
            with patch('tasks.AreaBoss.script_task.time.sleep'):
                with self.assertRaises(GameStuckError):
                    ScriptTask._read_detail_name(task)
            self.assertEqual(task.screenshot.call_count, 8)

    def test_unknown_filter_page_does_not_wait_forever(self):
        task = SimpleNamespace(screenshot=Mock(), I_AB_CLOSE_RED='close', I_FILTER='filter',
                               I_AB_FILTER_OPENED='opened', appear=Mock(return_value=False),
                               appear_then_click=Mock())
        with patch('tasks.AreaBoss.script_task.time.monotonic', side_effect=[0, 1, 21]), \
                patch('tasks.AreaBoss.script_task.time.sleep'):
            with self.assertRaises(GameStuckError):
                ScriptTask.open_filter(task)
        task.appear_then_click.assert_not_called()

    def test_reputation_lock_requires_explicit_requirement(self):
        self.assertEqual(ScriptTask.parse_reputation_lock('声望达到18098开启挑战 当前声望8420'), (18098, 8420))
        self.assertIsNone(ScriptTask.parse_reputation_lock('当前声望8420'))
        self.assertIsNone(ScriptTask.parse_reputation_lock('声望达到2000开启挑战 当前声望8420'))

    def test_locked_entry_is_clicked_only_once(self):
        task = SimpleNamespace(screenshot=Mock(), I_AB_CLOSE_RED='close', I_FIRE='fire',
                               appear=Mock(return_value=False), click=Mock(return_value=True),
                               read_reputation_lock=Mock(return_value=(18098, 8420)),
                               _bounty_lock_reasons=[])
        self.assertFalse(ScriptTask.open_boss_detail(task, 'entry'))
        task.click.assert_called_once_with('entry', interval=3)
        self.assertEqual(task._bounty_lock_reasons, ['当前声望8420，该入口需要18098'])

    def test_filter_returns_using_verified_page_route(self):
        task = SimpleNamespace(screenshot=Mock(), I_AB_CLOSE_RED='close',
                               appear=Mock(return_value=False), ui_goto=Mock(return_value=True),
                               ui_page_appear=Mock(side_effect=lambda page: page == page_area_boss))
        ScriptTask.go_back(task)
        task.ui_goto.assert_called_once_with(page_main, timeout=25)
        self.assertIs(task.ui_current, page_area_boss)

    def test_detail_closed_before_map_navigation(self):
        task = SimpleNamespace(screenshot=Mock(), I_AB_CLOSE_RED='close',
                               appear=Mock(side_effect=[True, False]), appear_then_click=Mock(),
                               ui_goto=Mock(return_value=True),
                               ui_page_appear=Mock(side_effect=lambda page: page == page_area_boss))
        ScriptTask.go_back(task)
        task.appear_then_click.assert_called_once_with('close', interval=2)
        task.ui_goto.assert_called_once_with(page_main, timeout=25)

    def test_failed_return_is_not_reported_as_success(self):
        task = SimpleNamespace(screenshot=Mock(), I_AB_CLOSE_RED='close',
                               appear=Mock(return_value=False), ui_goto=Mock(return_value=False),
                               ui_page_appear=Mock(side_effect=lambda page: page == page_area_boss))
        with self.assertRaises(GameStuckError):
            ScriptTask.go_back(task)

    def test_unknown_return_page_has_bounded_wait(self):
        task = SimpleNamespace(screenshot=Mock(), I_AB_CLOSE_RED='close',
                               appear=Mock(return_value=False), ui_goto=Mock(),
                               ui_page_appear=Mock(return_value=False))
        with patch('tasks.AreaBoss.script_task.time.monotonic', side_effect=[0, 1, 31]), \
                patch('tasks.AreaBoss.script_task.time.sleep'):
            with self.assertRaises(GameStuckError):
                ScriptTask.go_back(task)
        task.ui_goto.assert_not_called()

    def test_missing_bounty_completes_favorite_once_and_retries_bounty(self):
        task = Mock()
        now = datetime.now(_AREA_BOSS_TIMEZONE)
        day = _area_boss_game_day(now)
        task.config.area_boss.switch_soul = SimpleNamespace(enable=False, enable_switch_by_name=False)
        task.open_maximum_bounty.side_effect = NoEligibleBounty('no eligible bounty')
        with patch('tasks.AreaBoss.script_task.Path') as path, \
                patch('tasks.AreaBoss.script_task.datetime', wraps=datetime) as clock:
            clock.now.return_value = now
            marker = path.return_value.__truediv__.return_value
            marker.exists.return_value = True
            marker.stat.return_value.st_mtime = now.timestamp()
            marker.read_text.side_effect = ['', f'{day}:favorite_complete']
            ScriptTask.run_daily_two_bosses(task)
            ScriptTask.run_daily_two_bosses(task)
        task.open_favorite_species.assert_called_once()
        task.fight_open_detail_preserving_debuffs.assert_called_once()
        marker.write_text.assert_called_once_with(f'{day}:favorite_complete', encoding='utf-8')
        self.assertEqual(task.schedule_daily_area_boss.call_count, 2)
        task.schedule_daily_area_boss.assert_called_with(False)

    def test_completed_bounty_resumes_favorite_after_navigation(self):
        task = Mock()
        now = datetime.now(_AREA_BOSS_TIMEZONE)
        day = _area_boss_game_day(now)
        events = []
        task.ui_get_current_page.side_effect = lambda **kwargs: events.append('current')
        task.enter_area_boss.side_effect = lambda: events.append('enter') or True
        task.open_favorite_species.side_effect = lambda expected: events.append('favorite')
        with patch('tasks.AreaBoss.script_task.Path') as path, \
                patch('tasks.AreaBoss.script_task.datetime', wraps=datetime) as clock:
            clock.now.return_value = now
            marker = path.return_value.__truediv__.return_value
            marker.exists.return_value = True
            marker.stat.return_value.st_mtime = now.timestamp()
            marker.read_text.return_value = f'{day}:first_complete'
            ScriptTask.run_daily_two_bosses(task)
        self.assertEqual(events, ['current', 'enter', 'favorite'])
        task.ui_get_current_page.assert_called_once_with(skip_first_screenshot=False)
        task.open_maximum_bounty.assert_not_called()
        task.fight_open_detail_preserving_debuffs.assert_called_once()
        marker.write_text.assert_called_once_with(f'{day}:both_complete', encoding='utf-8')
        task._finish_daily_area_boss.assert_called_once_with(marker)

    def test_completed_bounty_failed_navigation_preserves_checkpoint(self):
        task = Mock()
        task.enter_area_boss.return_value = False
        now = datetime.now(_AREA_BOSS_TIMEZONE)
        with patch('tasks.AreaBoss.script_task.Path') as path, \
                patch('tasks.AreaBoss.script_task.datetime', wraps=datetime) as clock:
            clock.now.return_value = now
            marker = path.return_value.__truediv__.return_value
            marker.exists.return_value = True
            marker.stat.return_value.st_mtime = now.timestamp()
            marker.read_text.return_value = f'{_area_boss_game_day(now)}:first_complete'
            ScriptTask.run_daily_two_bosses(task)
        task.open_favorite_species.assert_not_called()
        task.fight_open_detail_preserving_debuffs.assert_not_called()
        marker.write_text.assert_not_called()
        task.schedule_daily_area_boss.assert_called_once_with(False)

    def test_enter_already_on_area_map_does_not_leave_it(self):
        task = SimpleNamespace(screenshot=Mock(), ui_page_appear=Mock(return_value=True), ui_goto=Mock())
        self.assertTrue(ScriptTask.enter_area_boss(task))
        self.assertIs(task.ui_current, page_area_boss)
        task.ui_goto.assert_not_called()

    def test_login_resets_navigation_guard_before_entering_shikigami_records(self):
        task = Mock()
        task.config.area_boss.switch_soul = SimpleNamespace(enable=True, enable_switch_by_name=False,
                                                            switch_group_team=2)
        task.ui_get_current_page.side_effect = [page_login, page_main, page_shikigami_records]
        task.enter_area_boss.return_value = False
        with patch('tasks.AreaBoss.script_task.Path') as path, \
                patch('tasks.Restart.login.LoginHandler') as login_type:
            path.return_value.__truediv__.return_value.exists.return_value = False
            login = login_type.return_value
            login.login_with_deadline.return_value = True
            task._recover_daily_login.side_effect = lambda: ScriptTask._recover_daily_login(task)
            task._switch_daily_souls.side_effect = lambda soul: ScriptTask._switch_daily_souls(task, soul)
            task.attach_mock(login, 'login')
            ScriptTask.run_daily_two_bosses(task)

        expected = [call.ui_get_current_page(skip_first_screenshot=False),
                    call.device.stuck_record_clear(), call.device.click_record_clear(),
                    call.login.login_with_deadline(label='AreaBoss'),
                    call.device.stuck_record_clear(), call.device.click_record_clear(),
                    call.ui_get_current_page(skip_first_screenshot=False),
                    call.ui_goto(page_shikigami_records), call.run_switch_soul(2)]
        calls = [entry for entry in task.mock_calls if entry[0] not in ('_recover_daily_login', '_switch_daily_souls')]
        self.assertEqual(calls[:len(expected)], expected)
        login.app_login_with_deadline.assert_not_called()

    def test_login_without_verified_courtyard_does_not_start_soul_switch(self):
        task = Mock()
        task.ui_get_current_page.return_value = page_login
        with patch('tasks.AreaBoss.script_task.Path') as path, \
                patch('tasks.Restart.login.LoginHandler') as login_type:
            path.return_value.__truediv__.return_value.exists.return_value = False
            login_type.return_value.login_with_deadline.return_value = True
            task._recover_daily_login.side_effect = lambda: ScriptTask._recover_daily_login(task)
            ScriptTask.run_daily_two_bosses(task)

        task.ui_goto.assert_not_called()
        task.enter_area_boss.assert_not_called()
        task.schedule_daily_area_boss.assert_called_once_with(False)

    def test_expired_session_reaches_scheduler_without_delay(self):
        task = Mock()
        task.ui_get_current_page.side_effect = GameSessionExpiredError('expired')
        with patch('tasks.AreaBoss.script_task.Path') as path:
            path.return_value.__truediv__.return_value.exists.return_value = False
            with self.assertRaises(GameSessionExpiredError):
                ScriptTask.run_daily_two_bosses(task)
        task.schedule_daily_area_boss.assert_not_called()
        task.notify_daily_failure.assert_not_called()

    def make_task(self):
        task = SimpleNamespace(
            screenshot=Mock(), device=SimpleNamespace(save_screenshot=Mock()),
            I_AB_DIFFICULTY_JI='ultra', I_AB_DIFFICULTY_NORMAL='normal',
            I_AB_SELECTED_TEN='ten', _debuff_mask=Mock(return_value=(False,) * 12),
            switch_difficulty=Mock(), switch_to_floor_10=Mock())
        return task

    def test_detail_transition_waits_for_difficulty(self):
        task = self.make_task()
        frames = iter([False, False, True, True, True])
        task.appear = Mock(side_effect=lambda asset: next(frames))
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            ScriptTask.ensure_ten_stars_preserving_debuffs(task)
        task.switch_difficulty.assert_not_called()
        task.switch_to_floor_10.assert_not_called()
        self.assertEqual(task.screenshot.call_count, 3)

    def test_unknown_difficulty_does_not_click(self):
        task = self.make_task()
        task.appear = Mock(return_value=False)
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            with self.assertRaises(GameStuckError):
                ScriptTask.ensure_ten_stars_preserving_debuffs(task)
        task.switch_difficulty.assert_not_called()
        task.device.save_screenshot.assert_called_once()

    def test_preflight_failure_does_not_mark_battle_started(self):
        marker = Mock()
        task = SimpleNamespace(
            ensure_ten_stars_preserving_debuffs=Mock(side_effect=GameStuckError('unknown')),
            start_fight=Mock())
        with self.assertRaises(GameStuckError):
            ScriptTask.fight_open_detail_preserving_debuffs(task, pending_marker=marker)
        marker.write_text.assert_not_called()
        task.start_fight.assert_not_called()

    def test_plain_normal_target_is_not_eligible(self):
        task = self.make_task()
        task.appear = Mock(return_value=False)
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertFalse(ScriptTask.supports_ultra_difficulty(task))
        self.assertEqual(task.screenshot.call_count, 12)
        task.switch_difficulty.assert_not_called()

    def test_ultra_entry_is_eligible_without_switching(self):
        for available in ('ultra', 'normal'):
            task = self.make_task()
            task.appear = Mock(side_effect=lambda asset: asset == available)
            self.assertTrue(ScriptTask.supports_ultra_difficulty(task))
            task.switch_difficulty.assert_not_called()

    def test_maximum_is_selected_only_among_ultra_targets(self):
        task = self.make_task()
        for name in ('C_AB_BOSS_REWARD_PHOTO_1', 'C_AB_BOSS_REWARD_PHOTO_2',
                     'C_AB_BOSS_REWARD_PHOTO_3', 'C_AB_BOSS_REWARD_PHOTO_MINUS_3',
                     'C_AB_BOSS_REWARD_PHOTO_MINUS_2', 'C_AB_BOSS_REWARD_PHOTO_MINUS_1'):
            setattr(task, name, name)
        task.I_AB_CLOSE_RED = 'close'
        task.I_FILTER = 'filter'
        task.device.click_record_remove = Mock()
        task._position_reward_list = Mock()
        task.open_filter = Mock()
        task.open_boss_detail = Mock(return_value=True)
        task._read_detail_name = Mock(side_effect=[
            'plain', 'eligible', 'plain', 'plain', 'plain', 'plain', 'plain', 'eligible'])
        task.supports_ultra_difficulty = Mock(side_effect=[
            False, True, False, False, False, False, True])
        task._read_detail_challenge_count = Mock(return_value=100)
        task.ui_click_until_disappear = Mock()
        task._open_named_bounty = lambda expected, **kwargs: ScriptTask._open_named_bounty(task, expected, **kwargs)
        self.assertEqual(ScriptTask.open_maximum_bounty(task), 'eligible')
        task._read_detail_challenge_count.assert_called_once()


if __name__ == '__main__':
    unittest.main()
