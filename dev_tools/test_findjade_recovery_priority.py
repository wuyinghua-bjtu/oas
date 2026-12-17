import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from script import Script


class FindJadeRecoveryPriorityTests(unittest.TestCase):
    def test_recovered_findjade_preserves_scheduler_order_for_equal_due_times(self):
        runner = object.__new__(Script)
        runner.config = Mock()
        due = datetime.now() - timedelta(minutes=1)
        guild = SimpleNamespace(command='GuildQuickParticipation', next_run=due)
        jade = SimpleNamespace(command='FindJade', next_run=due)
        runner.config.get_next.return_value = guild
        runner.config.pending_task = [guild, jade]
        runner.state_queue = None
        runner._try_acquire_queue_token = Mock(return_value=True)
        runner._recovered_task_retry = 'FindJade'
        self.assertEqual(runner.get_next_task(), 'GuildQuickParticipation')
        self.assertIs(runner.config.task, guild)
        self.assertNotIn('_recovered_task_retry', runner.__dict__)
        runner.config.get_next.return_value = jade
        self.assertEqual(runner.get_next_task(), 'FindJade')
        self.assertIs(runner.config.task, jade)

    def test_disabled_retry_does_not_override_scheduler(self):
        runner = object.__new__(Script)
        runner.config = Mock()
        guild = SimpleNamespace(command='GuildQuickParticipation',
                                next_run=datetime.now() - timedelta(minutes=1))
        runner.config.get_next.return_value = guild
        runner.config.pending_task = [guild]
        runner.state_queue = None
        runner._try_acquire_queue_token = Mock(return_value=True)
        runner._recovered_task_retry = 'FindJade'
        self.assertEqual(runner.get_next_task(), 'GuildQuickParticipation')

    def test_recovery_keeps_failure_budget_and_queues_findjade(self):
        runner = object.__new__(Script)
        runner.config_name = 'test'
        runner.config = Mock()
        runner.config.script.error.handle_error = True
        runner.exception_handler = Mock()
        runner._restart_game_after_failure = Mock(return_value=True)
        runner._report_final_failure = Mock()
        runner.failure_record = {}
        runner.config.task_delay = Mock()
        error = RuntimeError('capture timeout')
        self.assertFalse(runner._handle_recoverable_failure('FindJade', error, 0))
        self.assertEqual(runner._recovered_task_retry, 'FindJade')
        self.assertEqual(runner._task_failures['FindJade']['attempts'], 1)
        runner._restart_game_after_failure.return_value = False
        runner.__dict__.pop('_recovered_task_retry')
        self.assertFalse(runner._handle_recoverable_failure('FindJade', error, 0))
        self.assertNotIn('_recovered_task_retry', runner.__dict__)
        # Third failure is isolated instead of stopping the whole scheduler.
        self.assertTrue(runner._handle_recoverable_failure('FindJade', error, 0))
        self.assertNotIn('_script_end_requested', runner.__dict__)
        self.assertEqual(runner.failure_record['FindJade'], 0)
        runner.config.task_delay.assert_called_once()
        self.assertEqual(runner._restart_game_after_failure.call_count, 2)


if __name__ == '__main__':
    unittest.main()
