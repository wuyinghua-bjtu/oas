import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from module.exception import GameStuckError, TaskEnd
from tasks.AreaBoss.config_boss import AreaBossFloor, Boss
from tasks.AreaBoss.script_task import AreaBossDefeated, AreaBossResultUnknown, NoEligibleBounty, ScriptTask
from tasks.GameUi.page import page_main


class PopularAreaBossTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.marker = self.directory / '.area_boss_test_popular_progress.json'
        self.now = datetime.fromisoformat('2026-01-25T15:00:00+08:00')
        self.day = self.now.date()
        self.progress = ScriptTask._load_popular_progress(self.marker, self.day)
        clock = patch('tasks.AreaBoss.script_task.datetime', wraps=datetime)
        self.clock = clock.start()
        self.clock.now.return_value = self.now
        self.addCleanup(clock.stop)

    def task(self):
        task = Mock()
        task.config.config_name = 'test'
        task.config.area_boss.switch_soul = SimpleNamespace(enable=False, enable_switch_by_name=False)
        task.ui_get_current_page.return_value = page_main
        task.open_maximum_bounty.return_value = '悬赏甲'
        task._open_popular_boss.side_effect = ['热门乙', '热门丙']
        task._load_popular_progress.side_effect = ScriptTask._load_popular_progress
        task._save_popular_progress.side_effect = ScriptTask._save_popular_progress
        task._record_daily_boss_win.side_effect = lambda *args: ScriptTask._record_daily_boss_win(task, *args)
        task._fight_daily_boss.side_effect = lambda *args: ScriptTask._fight_daily_boss(task, *args)
        task.start_fight.side_effect = self.win_after_checkpoint
        return task

    def win_after_checkpoint(self, *, before_challenge):
        before_challenge()
        self.assertIsNotNone(json.loads(self.marker.read_text(encoding='utf-8'))['pending'])
        return True

    def run_mode(self, task):
        with patch('tasks.AreaBoss.script_task.Path', return_value=self.directory):
            ScriptTask.run_daily_bounty_and_popular(task)

    def test_daily_plan_uses_one_bounty_and_two_different_popular_bosses(self):
        task = self.task()
        excluded = []
        names = iter(['热门乙', '热门丙'])

        def open_popular(previous):
            excluded.append(set(previous))
            return next(names)

        task._open_popular_boss.side_effect = open_popular
        self.run_mode(task)
        task.open_maximum_bounty.assert_called_once_with()
        task.ensure_ten_stars_preserving_debuffs.assert_called_once_with()
        self.assertEqual(excluded, [{'悬赏甲'}, {'悬赏甲', '热门乙'}])
        self.assertEqual(task.start_fight.call_count, 3)
        self.assertEqual([item.args[2] for item in task._fight_daily_boss.call_args_list],
                         ['bounty', 'popular_lv1', 'popular_lv1'])
        self.assertEqual(ScriptTask._load_popular_progress(self.marker, self.day),
                         {'day': self.day.isoformat(), 'bounty': '悬赏甲',
                          'popular': ['热门乙', '热门丙'], 'pending': None})
        task.schedule_daily_area_boss.assert_called_once_with(True)

    def test_interrupted_popular_reconciles_and_only_fights_the_remaining_boss(self):
        task = self.task()
        self.progress.update(bounty='悬赏甲', pending=['popular', '热门乙'])
        ScriptTask._save_popular_progress(self.marker, self.progress)
        task._open_popular_boss.side_effect = None
        task._open_popular_boss.return_value = '热门丙'
        self.run_mode(task)
        task._verify_pending_popular.assert_called_once_with('热门乙', AreaBossFloor.ONE)
        task.open_maximum_bounty.assert_not_called()
        task.start_fight.assert_called_once()
        self.assertEqual(ScriptTask._load_popular_progress(self.marker, self.day)['popular'], ['热门乙', '热门丙'])

    def test_normal_popular_checkpoint_uses_normal_level_for_reconciliation(self):
        task = self.task()
        self.progress.update(bounty='悬赏甲', popular=['热门乙'], pending=['popular_lv1', '热门丙'])
        ScriptTask._save_popular_progress(self.marker, self.progress)
        self.run_mode(task)
        task._verify_pending_popular.assert_called_once_with('热门丙', AreaBossFloor.NORMAL_LV1)
        task.start_fight.assert_not_called()
        self.assertEqual(ScriptTask._load_popular_progress(self.marker, self.day)['popular'], ['热门乙', '热门丙'])

    def test_unknown_result_is_never_replayed(self):
        task = self.task()
        self.progress.update(bounty='悬赏甲', pending=['popular', '热门乙'])
        ScriptTask._save_popular_progress(self.marker, self.progress)
        task._verify_pending_popular.side_effect = AreaBossResultUnknown('战绩暂未确认')
        self.run_mode(task)
        task.start_fight.assert_not_called()
        task._open_popular_boss.assert_not_called()
        task.schedule_daily_area_boss.assert_called_once_with(False)
        self.assertEqual(ScriptTask._load_popular_progress(self.marker, self.day), self.progress)

    def test_missing_bounty_keeps_the_first_slot_for_the_bounty(self):
        task = self.task()
        task.open_maximum_bounty.side_effect = NoEligibleBounty('当前无法确认悬赏')
        self.run_mode(task)
        task.start_fight.assert_not_called()
        task._open_popular_boss.assert_not_called()
        task.schedule_daily_area_boss.assert_called_once_with(False)

    def test_confirmed_defeat_releases_pending_without_erasing_prior_wins(self):
        task = self.task()
        self.progress.update(bounty='悬赏甲', popular=['热门乙'])

        def lose_after_checkpoint(*, before_challenge):
            before_challenge()
            return False

        task.start_fight.side_effect = lose_after_checkpoint
        with self.assertRaises(AreaBossDefeated):
            ScriptTask._fight_daily_boss(task, self.marker, self.progress, 'popular', '热门丙')
        self.assertEqual(ScriptTask._load_popular_progress(self.marker, self.day),
                         {'day': self.day.isoformat(), 'bounty': '悬赏甲',
                          'popular': ['热门乙'], 'pending': None})

    def test_same_day_completion_survives_retrigger_and_resets_next_day(self):
        task = self.task()
        self.progress.update(bounty='悬赏甲', popular=['热门乙', '热门丙'])
        ScriptTask._save_popular_progress(self.marker, self.progress)
        self.run_mode(task)
        task.start_fight.assert_not_called()
        task.schedule_daily_area_boss.assert_called_once_with(True)
        self.assertEqual(ScriptTask._load_popular_progress(self.marker, self.day + timedelta(days=1))['popular'], [])

    def test_challenge_checkpoint_runs_before_click_and_only_once(self):
        task = Mock()
        task.appear.side_effect = [True, True, True, False]
        task.run_general_battle.return_value = True
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertTrue(ScriptTask.start_fight(task, before_challenge=task.save_pending))
        task.save_pending.assert_called_once_with()
        task.click.assert_called_once_with(task.I_FIRE)
        task.assert_has_calls([call.save_pending(), call.click(task.I_FIRE)])

    def test_popular_click_rechecks_level_before_recording_or_challenging(self):
        task = self.task()
        self.progress.update(bounty='悬赏甲')
        task._normal_level_one_selected.return_value = False
        task.start_fight.side_effect = lambda **options: ScriptTask.start_fight(task, **options)
        with self.assertRaisesRegex(AreaBossResultUnknown, '普通一级'):
            ScriptTask._fight_daily_boss(task, self.marker, self.progress, 'popular_lv1', '热门乙')
        task.click.assert_not_called()
        self.assertIsNone(self.progress['pending'])
        self.assertFalse(self.marker.exists())

    def test_popular_list_skips_bounty_and_unavailable_boss(self):
        task = Mock()
        task._read_detail_name.side_effect = ['悬赏甲', '已打乙', '可打丙']
        task._popular_boss_can_be_challenged.side_effect = [False, True]
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertEqual(ScriptTask._open_popular_boss(task, {'悬赏甲'}), '可打丙')
        self.assertEqual(task._ensure_popular_floor.call_args_list, [call(AreaBossFloor.NORMAL_LV1)] * 2)
        self.assertEqual(task.ui_click_until_disappear.call_count, 2)
        task.start_fight.assert_not_called()

    def test_normal_level_one_requires_the_observed_left_endpoint(self):
        task = Mock()
        task._normal_level_handle_center.side_effect = [None, (186, 284), (187, 283),
                                                        (192, 284), (532, 284), (186, 276)]
        self.assertEqual([ScriptTask._normal_level_one_selected(task) for _ in range(6)],
                         [False, True, True, False, False, False])

    def test_slider_position_requires_positive_normal_mode_and_handle_matches(self):
        task = Mock()
        task.I_AB_LEVEL_HANDLE.front_center.return_value = (186, 284)
        task.appear.side_effect = lambda asset: asset in (task.I_AB_DIFFICULTY_NORMAL, task.I_AB_LEVEL_HANDLE)
        self.assertEqual(ScriptTask._normal_level_handle_center(task), (186, 284))
        task.appear.side_effect = lambda asset: asset is task.I_AB_LEVEL_HANDLE
        self.assertIsNone(ScriptTask._normal_level_handle_center(task))
        task.appear.side_effect = lambda asset: asset is task.I_AB_DIFFICULTY_JI
        self.assertIsNone(ScriptTask._normal_level_handle_center(task))

    def test_normal_level_switches_from_ultra_and_confirms_after_drag(self):
        task = Mock()
        task._normal_level_one_selected.side_effect = [False, True, True]
        task._normal_level_handle_center.return_value = (532, 284)

        def switch_to_normal(ultra):
            self.assertFalse(ultra)
            task.appear.side_effect = lambda asset: asset is not task.I_AB_DIFFICULTY_JI

        task.appear.side_effect = lambda asset: asset is not task.I_AB_LEVEL_HANDLE
        task.switch_difficulty.side_effect = switch_to_normal
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            ScriptTask.ensure_normal_level_one(task)
        task.switch_difficulty.assert_called_once_with(False)
        task.device.swipe.assert_called_once_with((532, 284), (170, 284), duration=(0.35, 0.45),
                                                   control_name='ab_level_left', distance_check=False)

    def test_normal_level_drags_at_most_twice_without_reaching_endpoint(self):
        task = Mock()
        task.appear.side_effect = lambda asset: asset is not task.I_AB_DIFFICULTY_JI
        task._normal_level_handle_center.return_value = (532, 284)
        task._normal_level_one_selected.return_value = False
        with patch('tasks.AreaBoss.script_task.time.sleep'), self.assertRaises(GameStuckError):
            ScriptTask.ensure_normal_level_one(task)
        self.assertEqual(task.device.swipe.call_count, 2)
        self.assertFalse(ScriptTask._popular_boss_can_be_challenged(task))

    def test_already_at_normal_level_one_never_drags(self):
        task = Mock()
        task.appear.side_effect = lambda asset: asset in (task.I_AB_CLOSE_RED, task.I_AB_DIFFICULTY_NORMAL,
                                                          task.I_AB_LEVEL_HANDLE)
        task.I_AB_LEVEL_HANDLE.front_center.return_value = (186, 284)
        task._normal_level_handle_center.side_effect = lambda: ScriptTask._normal_level_handle_center(task)
        task._normal_level_one_selected.side_effect = lambda: ScriptTask._normal_level_one_selected(task)
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            ScriptTask.ensure_normal_level_one(task)
        self.assertEqual(task.screenshot.call_count, 3)
        task.device.swipe.assert_not_called()

    def test_one_star_requires_two_confirmed_frames(self):
        task = Mock()
        task._one_star_selected.side_effect = [False, True, False, True, True]
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            ScriptTask.ensure_one_star(task)
        task.switch_to_floor_1.assert_called_once_with()
        self.assertEqual(task.screenshot.call_count, 4)

    def test_wrong_star_or_unknown_reading_cannot_confirm_legacy_floor(self):
        task = Mock()
        task._one_star_selected.return_value = False
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            with self.assertRaises(GameStuckError):
                ScriptTask.ensure_one_star(task)

    def test_selected_star_ocr_requires_an_exact_one_star_label(self):
        task = Mock()
        task.appear.return_value = False
        task.O_AB_SELECTED_STARS.ocr_single.side_effect = ['壹 星', '一星', '拾星', '十一星', '']
        self.assertEqual([ScriptTask._one_star_selected(task) for _ in range(5)],
                         [True, True, False, False, False])
        task.appear.return_value = True
        self.assertFalse(ScriptTask._one_star_selected(task))

    def test_rank_only_reconciles_one_star_when_that_floor_is_confirmed(self):
        task = Mock()
        task.appear.side_effect = lambda asset: asset is not task.I_AB_GROUP_RANK_NONE
        task._one_star_selected.side_effect = [False, True, False, True, True]
        task.O_AB_GROUP_RANK.ocr_single.return_value = '第5名'
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertEqual(ScriptTask._read_confirmed_group_rank(task, AreaBossFloor.ONE), 5)
        self.assertEqual(task.screenshot.call_count, 5)

    def test_normal_rank_waits_for_two_frames_of_confirmed_level_one(self):
        task = Mock()
        task.appear.side_effect = lambda asset: asset is task.I_AB_CLOSE_RED
        task._normal_level_one_selected.side_effect = [False, True, False, True, True]
        task.O_AB_GROUP_RANK.ocr_single.return_value = '第5名'
        with patch('tasks.AreaBoss.script_task.time.sleep'):
            self.assertEqual(ScriptTask._read_confirmed_group_rank(task, AreaBossFloor.NORMAL_LV1), 5)
        self.assertEqual(task.screenshot.call_count, 5)

    def test_config_routes_to_popular_without_changing_favorite_default(self):
        task = Mock()
        task.config.area_boss.boss = Boss(daily_bounty_and_favorite=True, favorite_species='', use_collect=False)
        with self.assertRaises(TaskEnd):
            ScriptTask.run(task)
        task.run_daily_bounty_and_popular.assert_called_once_with()
        task.run_daily_two_bosses.assert_not_called()
        task.config.area_boss.boss = Boss(daily_bounty_and_favorite=True)
        with self.assertRaises(TaskEnd):
            ScriptTask.run(task)
        task.run_daily_two_bosses.assert_called_once_with()
