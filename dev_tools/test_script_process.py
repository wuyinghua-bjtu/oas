import asyncio
from datetime import datetime
import unittest
from unittest.mock import AsyncMock, Mock, patch

from module.server.script_process import ScriptProcess, ScriptState, stalled_task


class HeartbeatWatchdogTests(unittest.TestCase):
    def test_idle_worker_is_not_stalled(self):
        now = datetime(2026, 12, 9, 12, 0, 0)
        self.assertEqual(stalled_task({'task': '', 'updated_at': '2026-12-09T10:00:00'}, now), '')

    def test_stale_task_is_reported(self):
        now = datetime(2026, 12, 9, 12, 0, 0)
        self.assertEqual(stalled_task({'task': 'SixRealms', 'updated_at': '2026-12-09T11:30:00'}, now),
                         'SixRealms')

    def test_fresh_task_is_not_stalled(self):
        now = datetime(2026, 12, 9, 12, 0, 0)
        self.assertEqual(stalled_task({'task': 'SixRealms', 'updated_at': '2026-12-09T11:55:00'}, now), '')

    def test_malformed_heartbeat_is_ignored(self):
        now = datetime(2026, 12, 9, 12, 0, 0)
        self.assertEqual(stalled_task({'task': 'SixRealms', 'updated_at': 'bad'}, now), '')
        self.assertEqual(stalled_task(None, now), '')


class ScriptProcessTests(unittest.IsolatedAsyncioTestCase):
    def worker(self, process=None):
        worker = object.__new__(ScriptProcess)
        worker.config_name = 'test_worker'
        worker.state = ScriptState.INACTIVE
        worker.state_queue = Mock()
        worker.log_pipe_out = Mock()
        worker.log_pipe_in = Mock()
        worker._process = process
        worker._lifecycle_lock = asyncio.Lock()
        worker.broadcast_state = AsyncMock()
        return worker

    async def test_repeated_start_preserves_live_worker(self):
        process = Mock()
        process.is_alive.return_value = True
        worker = self.worker(process)
        worker.state = ScriptState.RUNNING
        with patch('module.server.script_process.multiprocessing.Process') as factory:
            await worker.start()
        factory.assert_not_called()
        process.terminate.assert_not_called()
        self.assertIs(worker._process, process)

    async def test_concurrent_starts_create_one_worker(self):
        worker = self.worker()
        with patch('module.server.script_process.multiprocessing.Process') as factory:
            factory.return_value.is_alive.return_value = True
            await asyncio.gather(worker.start(), worker.start())
        factory.assert_called_once()
        factory.return_value.start.assert_called_once()

    async def test_restart_uses_fresh_channels(self):
        process = Mock()
        process.is_alive.return_value = False
        worker = self.worker(process)
        old_queue = worker.state_queue
        old_output = worker.log_pipe_out
        old_input = worker.log_pipe_in
        new_output, new_input, new_queue = Mock(), Mock(), Mock()
        with patch('module.server.script_process.multiprocessing.Pipe', return_value=(new_output, new_input)), \
                patch('module.server.script_process.multiprocessing.Queue', return_value=new_queue), \
                patch('module.server.script_process.multiprocessing.Process') as factory:
            await worker.start()
        old_output.close.assert_called_once()
        old_input.close.assert_called_once()
        old_queue.close.assert_called_once()
        old_queue.cancel_join_thread.assert_called_once()
        self.assertIs(worker.state_queue, new_queue)
        self.assertIs(worker.log_pipe_out, new_output)
        self.assertIs(factory.call_args.kwargs['args'][1], new_queue)
        self.assertIs(factory.call_args.kwargs['args'][2], new_input)

    async def test_inactive_state_does_not_block_log_drain(self):
        worker = self.worker()
        worker.log_pipe_out.poll.return_value = True
        worker.log_pipe_out.recv.return_value = 'pending log'
        worker.broadcast_log = AsyncMock(side_effect=asyncio.CancelledError)
        with patch('module.server.script_process.sleep', new=AsyncMock()):
            await worker.coroutine_broadcast_log()
        worker.broadcast_log.assert_awaited_once_with('pending log')

    async def test_start_waits_for_stop(self):
        old_process = Mock()
        old_process.is_alive.side_effect = [True, False]
        worker = self.worker(old_process)
        entered = asyncio.Event()
        release = asyncio.Event()

        async def broadcast(data):
            if data['state'] == ScriptState.INACTIVE:
                entered.set()
                await release.wait()

        worker.broadcast_state.side_effect = broadcast
        with patch('module.server.script_process.multiprocessing.Process') as factory:
            stopping = asyncio.create_task(worker.stop())
            await entered.wait()
            starting = asyncio.create_task(worker.start())
            await asyncio.sleep(0)
            factory.assert_not_called()
            release.set()
            await asyncio.gather(stopping, starting)
        old_process.terminate.assert_called_once()
        factory.return_value.start.assert_called_once()


if __name__ == '__main__':
    unittest.main()
