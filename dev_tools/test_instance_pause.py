import asyncio
import multiprocessing
import json
import socket
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
from fastapi import FastAPI
import uvicorn
import websockets

from module.server import worker_pause as pause
from module.device.method.adb import retry as adb_retry
from module.server.main_manager import MainManager
from module.server.script_process import ScriptProcess, ScriptState
from module.server.script_router import websocket_endpoint


class FakeDevice:
    def __init__(self):
        self.screen = np.zeros((2, 2), dtype=np.uint8)
        self.sent = []

    @pause.capture
    def screenshot(self):
        return self.screen.copy()

    @pause.input_method
    def click(self, point):
        self.sent.append(point)


def simulated_worker(gate, ready, pulses):
    # A real spawned subprocess with no device, scheduler or private config.
    ready.set()
    while True:
        gate.wait()
        pulses.set()
        threading.Event().wait(.02)


class WorkerCheckpoints(unittest.TestCase):
    def setUp(self):
        self.gate = pause.WorkerPause(multiprocessing.get_context('spawn'))
        self.device = FakeDevice()
        self.stack = patch.multiple(pause, _gate=self.gate, _local=threading.local())
        self.stack.start()
        self.addCleanup(self.stack.stop)

    def test_quick_resume_checks_pending_click_against_current_screen(self):
        self.device.screenshot()
        self.gate.set_paused(True)
        self.gate.set_paused(False)
        self.device.screen.fill(1)
        changed = self.device.screenshot

        def recover():
            self.assertFalse(self.device.sent)
            self.assertGreater(self.gate.waiting_for_frame.value, 0)
            self.device.screen.fill(0)

        with patch.object(self.device, 'screenshot', wraps=changed) as take_frame, \
                patch.object(pause.time, 'sleep', side_effect=lambda _: recover()):
            self.device.click((9, 5))
        self.assertEqual(take_frame.call_count, 2)
        self.assertEqual(self.device.sent, [(9, 5)])
        self.assertEqual(self.gate.waiting_for_frame.value, 0)

    def test_pause_while_capture_is_in_flight_drops_old_frame(self):
        def snap():
            self.gate.set_paused(True)
            self.gate.set_paused(False)

        getter = Mock(side_effect=[0, 1])
        first = True

        def grab():
            nonlocal first
            if first:
                first = False
                snap()
            return getter()
        self.assertEqual(pause.capture_frame(self.device, grab), 1)
        self.assertEqual(getter.call_count, 2)

    def test_revalidation_preserves_observation_when_a_second_pause_arrives(self):
        capture = Mock(side_effect=lambda: self.device.screen)
        self.device.screenshot = lambda: pause.capture_frame(self.device, capture)
        self.device.screenshot()
        self.device.screen.fill(1)
        self.gate.set_paused(True)
        self.gate.set_paused(False)

        def recover():
            previous, expected, _ = self.device._worker_pause_observation
            self.assertEqual(previous, 0)
            self.assertTrue(np.all(expected == 0))
            self.assertFalse(self.device.sent)
            self.gate.set_paused(True)
            self.gate.set_paused(False)
            self.device.screen.fill(0)

        with patch.object(pause.time, 'sleep', side_effect=lambda _: recover()):
            self.device.click((1, 2))
        self.assertEqual(self.device.sent, [(1, 2)])
        self.assertEqual(self.device._worker_pause_observation[0], 4)

    def test_shell_preserves_keyword_and_iterable_commands(self):
        run = Mock()
        shell = pause.shell_method(run)
        shell(self.device, cmd=iter(['input', 'keyevent', '4']), timeout=3)
        run.assert_called_once_with(self.device, ['input', 'keyevent', '4'], timeout=3)

    def test_stale_tower_coordinate_is_rejected(self):
        older = pause.current_generation()
        self.gate.set_paused(True)
        self.gate.set_paused(False)
        with self.assertRaises(pause.ObservationInterrupted):
            pause.require_generation(older)
        pause.require_generation(pause.current_generation())

    def test_active_clock_freezes_during_pause_and_keeps_completed_pause_history(self):
        ns = 1_000_000_000
        with patch.object(pause.time, 'monotonic_ns') as clock:
            clock.return_value = 10 * ns
            self.assertEqual(pause.active_time(), 10)
            clock.return_value = 12 * ns
            self.gate.set_paused(True)
            clock.return_value = 4012 * ns
            self.gate.set_paused(True)  # Repeated pause requests do not move the clock.
            self.assertEqual(pause.active_time(), 12)
            self.gate.set_paused(False)
            clock.return_value = 4014 * ns
            self.gate.set_paused(True)
            clock.return_value = 7014 * ns
            self.gate.set_paused(False)
            self.gate.set_paused(False)
            clock.return_value = 7015 * ns
            self.assertEqual(pause.active_time(), 15)

    def test_adb_retry_does_not_retry_a_stale_observation_or_send_the_input(self):
        send = Mock()
        shell = pause.shell_method(send)
        attempts = []

        @adb_retry
        def click(device):
            attempts.append(1)
            self.gate.set_paused(True)
            self.gate.set_paused(False)
            return shell(device, ['input', 'tap', '1', '2'])

        with pause.observation_input(pause.current_generation()):
            with self.assertRaises(pause.ObservationInterrupted):
                click(self.device)
        self.assertEqual(len(attempts), 1)
        send.assert_not_called()
        self.assertEqual(self.gate.waiting_for_frame.value, 0)

    def test_older_backend_gate_does_not_crash_a_new_worker(self):
        del self.gate.clock
        with patch.object(pause.time, 'monotonic', return_value=12):
            self.assertEqual(pause.active_time(), 12)

    def test_two_real_workers_are_isolated(self):
        ctx = multiprocessing.get_context('spawn')
        a, b = ctx.Event(), ctx.Event()
        live = []
        second = pause.WorkerPause(ctx)
        try:
            for gate, pulses in ((self.gate, a), (second, b)):
                ready = ctx.Event()
                worker = ctx.Process(target=simulated_worker, args=(gate, ready, pulses))
                worker.start()
                live.append(worker)
                self.assertTrue(ready.wait(8))
            self.assertTrue(a.wait(5))
            self.gate.set_paused(True)
            # Allow an already admitted synthetic operation to finish.
            threading.Event().wait(.12)
            a.clear()
            b.clear()
            self.assertTrue(b.wait(5))
            self.assertFalse(a.wait(.2))
            self.gate.set_paused(False)
            self.assertTrue(a.wait(5))
        finally:
            for worker in live:
                worker.terminate()
                worker.join(5)


class WorkerProtocol(unittest.IsolatedAsyncioTestCase):
    def worker(self):
        with patch('module.server.script_process.ConfigManager.all_script_files', return_value=['A']):
            worker = ScriptProcess('A')
        self.addCleanup(worker.log_pipe_out.close)
        self.addCleanup(worker.log_pipe_in.close)
        self.addCleanup(worker.state_queue.close)
        worker._process = Mock()
        worker._process.is_alive.return_value = True
        worker._pause = pause.WorkerPause(multiprocessing.get_context())
        worker._run_id = 'current'
        worker.state = ScriptState.RUNNING
        worker.broadcast_state = AsyncMock()
        return worker

    async def test_pause_leaves_process_alive_and_rejects_old_run(self):
        worker = self.worker()
        self.assertFalse(await worker.set_paused('previous', True))
        self.assertTrue(await worker.set_paused('current', True))
        self.assertTrue(worker.state_payload()['paused'])
        self.assertTrue(await worker.set_paused('current', False))
        self.assertEqual(worker.state_payload()['pause_generation'], 2)
        worker._process.terminate.assert_not_called()
        worker._process.kill.assert_not_called()

    async def test_watchdog_skips_intentionally_waiting_live_worker(self):
        worker = self.worker()
        worker._pause.set_paused(True)
        manager = object.__new__(MainManager)
        manager.script_process = {'A': worker}
        with patch('module.server.main_manager.Path.read_text') as read:
            await manager.restart_stalled_workers()
        read.assert_not_called()

    async def test_websocket_replies_with_target_ack_and_no_lifecycle_action(self):
        worker = self.worker()
        sock = AsyncMock()
        sock.headers = {'host': '127.0.0.1:22288'}
        sock.receive_text.side_effect = ['{"op":"set_paused","run":"current","paused":true}',
                                         asyncio.CancelledError()]
        fake = SimpleNamespace(script_process={'A': worker}, config_cache=Mock())
        with patch('module.server.script_router.mm', fake), \
                patch.object(worker, 'send_json', new_callable=AsyncMock) as send, \
                self.assertRaises(asyncio.CancelledError):
            await websocket_endpoint(sock, 'A')
        ack = send.await_args.args[1]
        self.assertTrue(ack['pause_ack'] and ack['ok'] and ack['paused'])
        worker._process.terminate.assert_not_called()

    async def test_cross_origin_websocket_cannot_pause_even_with_correct_run(self):
        worker = self.worker()
        sock = AsyncMock()
        sock.headers = {'host': '127.0.0.1:22288', 'origin': 'https://unrelated.example'}
        sock.receive_text.side_effect = ['{"op":"set_paused","run":"current","paused":true}',
                                         asyncio.CancelledError()]
        fake = SimpleNamespace(script_process={'A': worker}, config_cache=Mock())
        with patch('module.server.script_router.mm', fake), \
                patch.object(worker, 'send_json', new_callable=AsyncMock) as send, \
                self.assertRaises(asyncio.CancelledError):
            await websocket_endpoint(sock, 'A')
        self.assertFalse(send.await_args.args[1]['ok'])
        self.assertFalse(worker.pause_requested)

    async def test_two_websocket_sessions_keep_pause_commands_separate(self):
        first = self.worker()
        second = self.worker()
        second._run_id = 'second-run'
        config = Mock()
        config.get_schedule_data.return_value = {}
        manager = SimpleNamespace(script_process={'A': first, 'B': second},
                                  config_cache=Mock(return_value=config))
        app = FastAPI()
        app.websocket('/ws/{script_name}')(websocket_endpoint)
        async def receive(connection):
            return json.loads(await asyncio.wait_for(connection.recv(), 3))

        with patch('module.server.script_router.mm', manager), socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(app, lifespan='off', log_level='warning'))
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                for _ in range(200):
                    if server.started or task.done():
                        break
                    await asyncio.sleep(.01)
                self.assertTrue(server.started)
                uri = f'ws://127.0.0.1:{port}/ws'
                async with websockets.connect(f'{uri}/A') as a, websockets.connect(f'{uri}/B') as b:
                    for connection in (a, b):
                        self.assertEqual((await receive(connection))['state'], ScriptState.RUNNING.value)
                        self.assertEqual(await receive(connection), {'schedule': {}})
                    request = {'op': 'set_paused', 'run': 'current', 'paused': True}
                    await a.send(json.dumps(request))
                    ack = await receive(a)
                    self.assertTrue(ack['ok'] and ack['paused'])
                    await b.send('get_state')
                    status = await receive(b)
                    self.assertEqual(status['run'], 'second-run')
                    self.assertFalse(status['paused'])
                    await a.send(json.dumps({**request, 'paused': False}))
                    ack = await receive(a)
                    self.assertTrue(ack['ok'])
                    self.assertFalse(ack['paused'])
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, 5)
        first._process.terminate.assert_not_called()
        second._process.terminate.assert_not_called()
