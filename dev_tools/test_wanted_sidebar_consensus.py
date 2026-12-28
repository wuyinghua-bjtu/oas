import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from module.exception import TaskEnd
from tasks.WantedQuests.script_task import ScriptTask


def rows(roi, entries):
    return [SimpleNamespace(ocr_text=text, box=np.array([
        [20, y - roi[1] - 10], [60, y - roi[1] - 10],
        [60, y - roi[1] + 10], [20, y - roi[1] + 10],
    ])) for text, y in entries]


class SidebarConsensusTests(unittest.TestCase):
    def make_task(self, presence, selection):
        image = object()
        presence_roi = (15, 116, 85, 401)
        selection_roi = (12, 119, 88, 393)
        task = SimpleNamespace(
            device=SimpleNamespace(image=image, save_screenshot=Mock()),
            screenshot=Mock(), appear=Mock(return_value=False),
            I_WQ_BOX='reward', I_TREASURE_BOX_CLICK='treasure', current_count=0,
            O_WQ_NUMBER=SimpleNamespace(ocr=Mock(return_value=0)),
            O_WQ_WANTED=SimpleNamespace(roi=presence_roi, detect_and_ocr=Mock(
                side_effect=[rows(presence_roi, frame) for frame in presence])),
            O_WQ_TEXT_ALL=SimpleNamespace(roi=selection_roi, detect_and_ocr=Mock(
                side_effect=[rows(selection_roi, frame) for frame in selection])),
            execute_mission=Mock(return_value=True),
        )

        def verify_board(*, allow_invite):
            task._wanted_board_complete = True
            return True

        task.pre_work = Mock(side_effect=verify_board)
        task.is_wq_remained = lambda: ScriptTask.is_wq_remained(task)
        task.find_wq = lambda img, strict_progress: ScriptTask.find_wq(task, img, strict_progress)
        return task

    def test_actual_missed_0_of_12_is_retried_then_selected(self):
        pending = [('悬赏封印', 210), ('0/12', 265), ('悬赏封印', 300)]
        finished = [('8/8', 180), ('12/12', 265), ('悬赏封印', 300)]
        task = self.make_task([pending, pending, finished], [
            [('协', 180), ('8/8', 180), ('悬赏封印', 300)],
            [('8/8', 180), ('0/12', 265)], finished,
        ])
        with patch('tasks.WantedQuests.script_task.sleep'):
            self.assertTrue(ScriptTask.complete_traced_quests(task))
        task.execute_mission.assert_called_once_with(task.O_WQ_TEXT_ALL, 12, 0)
        task.device.save_screenshot.assert_not_called()
        task.pre_work.assert_called_once_with(allow_invite=False)

    def test_both_readers_missing_mountain_rabbit_recheck_board_and_resume(self):
        pending = [('12/12', 180), ('7/14', 310), ('悬赏封印', 340)]
        missed = [('12/12', 180), ('悬赏封印', 340)]
        finished = [('12/12', 180), ('14/14', 310), ('悬赏封印', 340)]
        task = self.make_task([pending, missed, pending, finished], [pending, missed, pending, finished])

        def verify_board(*, allow_invite):
            task._wanted_board_complete = task.pre_work.call_count == 2
            return True

        task.pre_work.side_effect = verify_board
        with patch('tasks.WantedQuests.script_task.sleep'):
            self.assertTrue(ScriptTask.complete_traced_quests(task))
        self.assertEqual([call.args[1] for call in task.execute_mission.call_args_list], [7, 7])
        self.assertEqual(task.pre_work.call_count, 2)
        self.assertTrue(all(call.kwargs == {'allow_invite': False}
                            for call in task.pre_work.call_args_list))

    def test_still_missing_after_board_check_does_not_run_another_battle(self):
        pending = [('3/14', 310), ('悬赏封印', 340)]
        missed = [('12/12', 180), ('悬赏封印', 340)]
        task = self.make_task([pending, missed, missed], [pending, missed, missed])
        task.pre_work.side_effect = None
        task.pre_work.return_value = True
        with patch('tasks.WantedQuests.script_task.sleep'):
            self.assertFalse(ScriptTask.complete_traced_quests(task))
        task.pre_work.assert_called_once_with(allow_invite=False)
        task.execute_mission.assert_called_once()
        task.device.save_screenshot.assert_called_once_with(genre='wanted_sidebar_finish_unconfirmed', interval=0)

    def test_only_completed_row_from_first_read_still_requires_board_check(self):
        missed = [('12/12', 180), ('悬赏封印', 340)]
        task = self.make_task([missed, missed], [missed, missed])
        task.pre_work.side_effect = None
        task.pre_work.return_value = True
        with patch('tasks.WantedQuests.script_task.sleep'):
            self.assertFalse(ScriptTask.complete_traced_quests(task))
        task.pre_work.assert_called_once_with(allow_invite=False)
        task.execute_mission.assert_not_called()

    def test_failed_board_recheck_keeps_retry_path(self):
        pending = [('7/14', 310), ('悬赏封印', 340)]
        missed = [('12/12', 180), ('悬赏封印', 340)]
        task = self.make_task([pending, missed], [pending, missed])
        task.pre_work.side_effect = None
        task.pre_work.return_value = False
        with patch('tasks.WantedQuests.script_task.sleep'):
            self.assertFalse(ScriptTask.complete_traced_quests(task))
        task.pre_work.assert_called_once_with(allow_invite=False)
        task.execute_mission.assert_called_once()

    def test_cooperation_only_does_not_retrace_unrelated_bounties(self):
        completed = [('12/12', 180), ('悬赏封印', 340)]
        task = self.make_task([completed], [completed])
        task._wanted_cooperation_only = True
        self.assertTrue(ScriptTask.complete_traced_quests(task))
        task.pre_work.assert_not_called()
        task.execute_mission.assert_not_called()

    def test_persistent_conflict_preserves_incomplete_status(self):
        task = self.make_task([[('0/12', 265), ('悬赏封印', 300)]] * 3,
                              [[('8/8', 180), ('悬赏封印', 300)]] * 3)
        with patch('tasks.WantedQuests.script_task.sleep'):
            self.assertFalse(ScriptTask.complete_traced_quests(task))
        task.execute_mission.assert_not_called()
        task.device.save_screenshot.assert_called_once()

    def test_confirmed_clue_only_remains_skipped(self):
        task = self.make_task([[('0/12', 265), ('悬赏封印', 300)]],
                              [[('？', 263), ('0/12', 266), ('悬赏封印', 300)]])
        with patch('tasks.WantedQuests.script_task.sleep'):
            self.assertTrue(ScriptTask.complete_traced_quests(task))
        task.execute_mission.assert_not_called()

    def test_confirmed_clue_does_not_hide_a_different_unfinished_row(self):
        task = self.make_task([[('0/12', 265), ('0/12', 335), ('悬赏封印', 360)]],
                              [[('？', 263), ('0/12', 266), ('悬赏封印', 360)]])
        self.assertTrue(task.is_wq_remained())
        self.assertEqual(task.find_wq(task.device.image, False)[1], -3)

    def test_old_observation_is_not_used_for_a_new_frame(self):
        task = self.make_task([[('0/12', 265), ('悬赏封印', 300)]], [[('8/8', 180)]])
        self.assertTrue(task.is_wq_remained())
        self.assertEqual(task.find_wq(object(), False)[1], -2)

    def test_incomplete_run_uses_short_retry_instead_of_regular_schedule(self):
        task = self.make_task([[('0/12', 265), ('悬赏封印', 300)]] * 3,
                              [[('8/8', 180)]] * 3)
        task.config = SimpleNamespace(model=SimpleNamespace(wanted_quests=SimpleNamespace(
            wanted_quests_config=SimpleNamespace(unwanted_boss_names=''),
            switch_soul_config=SimpleNamespace(enable=False, enable_switch_by_name=False),
        )))
        task.get_config = Mock(return_value=SimpleNamespace(cooperation_only=False))
        task.pre_work = Mock(return_value=True)
        task.complete_traced_quests = lambda: ScriptTask.complete_traced_quests(task)
        task.set_next_run = Mock()
        task.next_run = Mock()
        with patch('tasks.WantedQuests.script_task.sleep'), \
                patch('tasks.WantedQuests.script_task.board_guard.current_map_reward_visible', return_value=False), \
                self.assertRaises(TaskEnd):
            ScriptTask.run(task)
        task.next_run.assert_not_called()
        task.set_next_run.assert_called_once()
        retry = task.set_next_run.call_args.kwargs
        self.assertEqual(retry['task'], 'WantedQuests')
        self.assertFalse(retry['server'])
        self.assertNotIn('success', retry)
        from datetime import datetime
        self.assertAlmostEqual((retry['target'] - datetime.now()).total_seconds(), 1800, delta=5)


if __name__ == '__main__':
    unittest.main()
