import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tasks.AreaBoss.script_task import (AreaBossResultUnknown, ScriptTask,
                                        _AREA_BOSS_TIMEZONE, _area_boss_game_day,
                                        _read_daily_progress)


class AreaBossPendingTests(unittest.TestCase):
    def test_game_day_rolls_over_at_six_beijing_time(self):
        reset = datetime(2026, 12, 24, 6, tzinfo=_AREA_BOSS_TIMEZONE)
        before = reset - timedelta(microseconds=1)
        self.assertEqual(_area_boss_game_day(before), datetime(2026, 12, 23).date())
        self.assertEqual(_area_boss_game_day(reset), reset.date())

    def test_ignores_pre_reset_marker_with_same_calendar_date(self):
        written = datetime(2026, 12, 24, 1, 19, tzinfo=_AREA_BOSS_TIMEZONE)
        marker = Mock()
        marker.read_text.return_value = '2026-12-24:first_battle:过期悬赏'
        marker.stat.return_value.st_mtime = written.timestamp()
        self.assertEqual(_read_daily_progress(marker, written.date()), '')
        marker.write_text.assert_not_called()
        marker.unlink.assert_not_called()

    def test_keeps_legacy_marker_within_same_game_day_after_midnight(self):
        written = datetime(2026, 12, 24, 1, 19, tzinfo=_AREA_BOSS_TIMEZONE)
        marker = Mock()
        marker.read_text.return_value = f'{written.astimezone().date()}:first_battle:原悬赏'
        marker.stat.return_value.st_mtime = written.timestamp()
        self.assertEqual(_read_daily_progress(marker, _area_boss_game_day(written)),
                         '2026-12-23:first_battle:原悬赏')

    def test_after_reset_scans_new_bounty_without_reconciling_previous_battle(self):
        written = datetime(2026, 12, 24, 1, 19, tzinfo=_AREA_BOSS_TIMEZONE)
        now = written.replace(hour=22)
        task = Mock()
        task.config.area_boss.switch_soul = SimpleNamespace(enable=False, enable_switch_by_name=False)
        task.open_maximum_bounty.return_value = '刷新后悬赏'
        with patch('tasks.AreaBoss.script_task.Path') as root, \
                patch('tasks.AreaBoss.script_task.datetime', wraps=datetime) as clock:
            clock.now.return_value = now
            marker = root.return_value.__truediv__.return_value
            marker.exists.return_value = True
            marker.read_text.return_value = '2026-12-24:first_battle:过期悬赏'
            marker.stat.return_value.st_mtime = written.timestamp()
            ScriptTask.run_daily_two_bosses(task)
        task._verify_pending_bounty.assert_not_called()
        task.open_maximum_bounty.assert_called_once_with()
        self.assertEqual(task.fight_open_detail_preserving_debuffs.call_args_list[0].kwargs,
                         dict(pending_marker=marker, pending_state='first_battle',
                              pending_bounty='刷新后悬赏', activity_day=now.date()))
        task._finish_daily_area_boss.assert_called_once_with(marker)

    def test_does_not_start_pre_reset_target_after_reset(self):
        task = Mock()
        reset = datetime(2026, 12, 24, 6, tzinfo=_AREA_BOSS_TIMEZONE)
        marker = Mock()
        with patch('tasks.AreaBoss.script_task.datetime', wraps=datetime) as clock:
            clock.now.return_value = reset
            with self.assertRaises(AreaBossResultUnknown):
                ScriptTask.fight_open_detail_preserving_debuffs(
                    task, pending_marker=marker, pending_bounty='过期悬赏',
                    activity_day=(reset - timedelta(days=1)).date())
        marker.write_text.assert_not_called()
        task.start_fight.assert_not_called()

    def test_verified_bounty_advances_and_only_runs_favorite(self):
        task, marker = self.run_pending('first_battle:原悬赏')
        task._verify_pending_bounty.assert_called_once_with('原悬赏')
        task.open_maximum_bounty.assert_not_called()
        task.open_favorite_species.assert_called_once()
        task.fight_open_detail_preserving_debuffs.assert_called_once_with(
            activity_day=_area_boss_game_day(datetime.now(_AREA_BOSS_TIMEZONE)))
        self.assertEqual([call.args[0].split(':', 1)[1] for call in marker.write_text.call_args_list],
                         ['first_complete', 'both_complete'])
        task._finish_daily_area_boss.assert_called_once_with(marker)

    def test_verified_bounty_preserves_already_finished_favorite(self):
        task, marker = self.run_pending('bounty_after_favorite:原悬赏')
        task.open_favorite_species.assert_not_called()
        task.fight_open_detail_preserving_debuffs.assert_not_called()
        day = _area_boss_game_day(datetime.now(_AREA_BOSS_TIMEZONE))
        marker.write_text.assert_called_once_with(f'{day}:both_complete', encoding='utf-8')
        task._finish_daily_area_boss.assert_called_once_with(marker)

    def test_unverified_bounty_leaves_progress_and_does_not_send_failure_alert(self):
        task, marker = self.run_pending('first_battle:原悬赏',
                                        error=AreaBossResultUnknown('no stable rank'))
        marker.write_text.assert_not_called()
        marker.unlink.assert_not_called()
        task.open_maximum_bounty.assert_not_called()
        task.fight_open_detail_preserving_debuffs.assert_not_called()
        task.notify_daily_failure.assert_not_called()
        task.schedule_daily_area_boss.assert_called_once_with(False)

    def test_legacy_marker_uses_the_original_bounty(self):
        task, marker = self.run_pending('first_battle', legacy='原悬赏')
        task._legacy_pending_bounty.assert_called_once_with(
            marker, _area_boss_game_day(datetime.now(_AREA_BOSS_TIMEZONE)))
        task._verify_pending_bounty.assert_called_once_with('原悬赏')

    def test_legacy_marker_without_match_never_guesses_a_target(self):
        task, marker = self.run_pending('first_battle', legacy=None)
        task._verify_pending_bounty.assert_not_called()
        task.open_maximum_bounty.assert_not_called()
        marker.write_text.assert_not_called()

    def run_pending(self, state, legacy=None, error=None):
        task = Mock()
        task._legacy_pending_bounty.return_value = legacy
        task._verify_pending_bounty.side_effect = error
        with patch('tasks.AreaBoss.script_task.Path') as root:
            marker = root.return_value.__truediv__.return_value
            marker.exists.return_value = True
            now = datetime.now(_AREA_BOSS_TIMEZONE)
            marker.stat.return_value.st_mtime = now.timestamp()
            marker.read_text.return_value = f'{_area_boss_game_day(now)}:{state}'
            ScriptTask.run_daily_two_bosses(task)
        return task, marker

    def test_legacy_log_match_is_bounded_to_marker_and_not_ambiguous(self):
        stamp = datetime(2026, 1, 2, 15, 2, 0)
        marker = Mock()
        marker.stat.return_value.st_mtime = stamp.timestamp()
        task = SimpleNamespace(config=SimpleNamespace(config_name='test_worker'))
        log = [
            '2026-01-02 15:00:00.000 | 已确认已读取悬赏中人数最多的目标：旧悬赏，123 人',
            '2026-01-02 15:01:58.000 | 已确认已读取悬赏中人数最多的目标：原悬赏，123 人',
            '2026-01-02 15:02:01.000 | 已确认已读取悬赏中人数最多的目标：后续悬赏，123 人',
        ]
        with patch.object(Path, 'open') as open_log:
            rows = open_log.return_value.__enter__
            rows.return_value = log
            day = _area_boss_game_day(stamp)
            self.assertEqual(ScriptTask._legacy_pending_bounty(task, marker, day), '原悬赏')
            rows.return_value = log + [
                '2026-01-02 15:01:57.000 | 已确认已读取悬赏中人数最多的目标：冲突悬赏，123 人']
            self.assertIsNone(ScriptTask._legacy_pending_bounty(task, marker, day))

    def rank_task(self, readings, absent=()):
        return SimpleNamespace(
            screenshot=Mock(), device=SimpleNamespace(image=None),
            I_AB_CLOSE_RED='detail', I_AB_DIFFICULTY_JI='ultra',
            I_AB_SELECTED_TEN='ten', I_AB_GROUP_RANK_NONE='none',
            appear=Mock(side_effect=lambda asset: asset != 'none' and asset not in absent),
            O_AB_GROUP_RANK=SimpleNamespace(ocr_single=Mock(side_effect=readings)))

    def test_rank_requires_matching_two_consecutive_reads(self):
        task = self.rank_task(['', '20', '第 12 名', '12'])
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertEqual(ScriptTask._read_confirmed_group_rank(task), 12)
        self.assertEqual(task.screenshot.call_count, 4)

    def test_absence_of_no_rank_icon_or_unrelated_text_is_not_proof(self):
        task = self.rank_task(['', '暂无', '未上榜', '99%', '1/2'])
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertIsNone(ScriptTask._read_confirmed_group_rank(task))

    def test_rank_does_not_count_at_wrong_difficulty(self):
        task = self.rank_task([], absent=('ultra',))
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertIsNone(ScriptTask._read_confirmed_group_rank(task))
        task.O_AB_GROUP_RANK.ocr_single.assert_not_called()

    def test_bounty_detail_waits_despite_no_interval_click_returning_false(self):
        task = SimpleNamespace(screenshot=Mock(), I_AB_FILTER_TITLE_REWARD='bounties',
                               I_AB_CLOSE_RED='close', appear=Mock(return_value=True),
                               click=Mock(return_value=False), wait_until_appear=Mock(return_value=True))
        self.assertTrue(ScriptTask._open_bounty_detail_for_result(task, 'portrait'))
        task.click.assert_called_once_with('portrait')
        task.wait_until_appear.assert_called_once_with('close', wait_time=3)

    def test_bounty_detail_requires_confirmed_list_and_confirmed_transition(self):
        task = SimpleNamespace(screenshot=Mock(), I_AB_FILTER_TITLE_REWARD='bounties',
                               I_AB_CLOSE_RED='close', appear=Mock(side_effect=[False, True]),
                               click=Mock(return_value=False), wait_until_appear=Mock(return_value=False))
        self.assertFalse(ScriptTask._open_bounty_detail_for_result(task, 'portrait'))
        task.click.assert_not_called()
        task.wait_until_appear.assert_not_called()
        self.assertFalse(ScriptTask._open_bounty_detail_for_result(task, 'portrait'))
        task.click.assert_called_once_with('portrait')
        task.wait_until_appear.assert_called_once_with('close', wait_time=3)

    def test_bounty_navigation_history_only_removed_for_new_verified_titles(self):
        task = Mock()
        task._read_detail_name.side_effect = [
            '塞纳河', '东非大裂谷', '南宫山', '南宫山', '趵突泉']
        task._open_bounty_detail_for_result.return_value = True
        task.supports_ultra_difficulty.return_value = True
        ScriptTask._open_named_bounty(task, '趵突泉')
        self.assertEqual(task._open_bounty_detail_for_result.call_count, 5)
        self.assertEqual(
            [call.args[0] for call in task.device.click_record_remove.call_args_list],
            [task.I_AB_CLOSE_RED, task.I_FILTER] * 4)
        task.supports_ultra_difficulty.assert_called_once_with()
        task.device.click_record_clear.assert_not_called()

    def test_named_bounty_restores_scroll_after_each_detail(self):
        task = Mock()
        viewport = False
        targets = {
            (False, task.C_AB_BOSS_REWARD_PHOTO_1): '火焰山',
            (False, task.C_AB_BOSS_REWARD_PHOTO_2): '南宫山',
            (False, task.C_AB_BOSS_REWARD_PHOTO_3): '尖峰石阵',
            (True, task.C_AB_BOSS_REWARD_PHOTO_MINUS_3): '尖峰石阵',
            (True, task.C_AB_BOSS_REWARD_PHOTO_MINUS_2): '趵突泉',
        }

        def position(*, bottom):
            nonlocal viewport
            viewport = bottom

        def open_detail(row):
            name = targets.get((viewport, row))
            task._read_detail_name.return_value = name
            return name is not None

        def close_detail(*args, **kwargs):
            nonlocal viewport
            viewport = False

        task._position_reward_list.side_effect = position
        task.open_filter.side_effect = close_detail
        task._open_bounty_detail_for_result.side_effect = open_detail
        task.ui_click_until_disappear.side_effect = close_detail
        task.supports_ultra_difficulty.return_value = True
        ScriptTask._open_named_bounty(task, '趵突泉')
        task._open_bounty_detail_for_result.assert_called_with(task.C_AB_BOSS_REWARD_PHOTO_MINUS_2)
        self.assertEqual([c.kwargs['bottom'] for c in task._position_reward_list.call_args_list],
                         [False, False, False, True, True])

    def test_pending_bounty_is_written_before_challenge(self):
        marker = Mock()
        task = Mock()
        task.start_fight.side_effect = lambda: self.assertEqual(
            marker.write_text.call_args.args[0],
            f'{_area_boss_game_day(datetime.now(_AREA_BOSS_TIMEZONE))}:first_battle:原悬赏') or True
        ScriptTask.fight_open_detail_preserving_debuffs(task, pending_marker=marker, pending_bounty='原悬赏')
        task.start_fight.assert_called_once_with()

    def test_start_fight_waits_for_verified_preparation_after_click(self):
        task = self.entry_task([True, False, False], [False, True])
        with patch('tasks.AreaBoss.script_task.time.monotonic', side_effect=[0, 1, 2, 3]), \
                patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertTrue(ScriptTask.start_fight(task))
        task.appear_then_click.assert_called_once_with('challenge')
        task.run_general_battle.assert_called_once_with('battle settings')

    def test_start_fight_does_not_repeat_unchanged_challenge(self):
        task = self.entry_task([True, True, True], [])
        with patch('tasks.AreaBoss.script_task.time.monotonic', side_effect=[0, 1, 2, 3, 16]), \
                patch('tasks.AreaBoss.script_task.time.sleep'):
            with self.assertRaises(AreaBossResultUnknown):
                ScriptTask.start_fight(task)
        task.appear_then_click.assert_called_once_with('challenge')
        task.run_general_battle.assert_not_called()
        task.device.save_screenshot.assert_called_once()

    def test_start_fight_does_not_click_on_an_unknown_page(self):
        task = self.entry_task([False, False], [])
        with patch('tasks.AreaBoss.script_task.time.monotonic', side_effect=[0, 1, 2, 16]), \
                patch('tasks.AreaBoss.script_task.time.sleep'):
            with self.assertRaises(AreaBossResultUnknown):
                ScriptTask.start_fight(task)
        task.appear_then_click.assert_not_called()
        task.run_general_battle.assert_not_called()

    @staticmethod
    def entry_task(detail, preparation):
        return SimpleNamespace(
            screenshot=Mock(), appear=Mock(side_effect=detail), I_AB_CLOSE_RED='detail',
            I_FIRE='challenge', appear_then_click=Mock(return_value=True),
            is_in_prepare=Mock(side_effect=preparation), is_in_real_battle=Mock(return_value=False),
            run_general_battle=Mock(return_value=True), device=SimpleNamespace(save_screenshot=Mock()),
            config=SimpleNamespace(area_boss=SimpleNamespace(general_battle='battle settings')))

    def test_does_not_touch_unattributed_battle_or_settlement(self):
        task = Mock()
        task.is_in_real_battle.return_value = False
        task.battle_result_visible.return_value = True
        with self.assertRaises(AreaBossResultUnknown):
            ScriptTask._verify_pending_bounty(task, '原悬赏')
        task.battle_wait.assert_not_called()
        task._reopen_pending_bounty.assert_not_called()


if __name__ == '__main__':
    unittest.main()
