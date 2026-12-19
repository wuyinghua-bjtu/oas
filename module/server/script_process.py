# This Python file uses the following encoding: utf-8
# @author runhey
# 脚本进程
# github https://github.com/runhey
import sys, os
import signal
import multiprocessing
from asyncio import QueueEmpty, CancelledError, Lock, sleep
from datetime import datetime
from enum import Enum
from pathlib import Path
from uuid import uuid4

HEARTBEAT_STALL_SECONDS = 1200


def stalled_task(heartbeat, now, stall_seconds=HEARTBEAT_STALL_SECONDS):
    """Return the task name when a worker heartbeat is stale, else ''.

    An empty task means the worker is idle-waiting on the scheduler, which is
    healthy and must never be restarted by the watchdog.
    """
    if not isinstance(heartbeat, dict):
        return ''
    task = str(heartbeat.get('task') or '')
    if not task:
        return ''
    try:
        updated = datetime.fromisoformat(str(heartbeat.get('updated_at')))
    except (TypeError, ValueError):
        return ''
    if (now - updated).total_seconds() < stall_seconds:
        return ''
    return task

from module.logger import logger
from module.server.config_manager import ConfigManager
from module.server.script_websocket import ScriptWSManager
from module.server.worker_pause import WorkerPause


class ScriptState(int, Enum):
    INACTIVE = 0
    RUNNING = 1
    WARNING = 2
    UPDATING = 3


class ScriptProcess(ScriptWSManager):

    def __init__(self, config_name: str) -> None:
        super().__init__()
        if config_name not in ConfigManager.all_script_files():
            raise FileNotFoundError(f'{config_name}.json not found')
        self.config_name = config_name  # config_name
        self.log_pipe_out, self.log_pipe_in = multiprocessing.Pipe(False)
        self.state_queue = multiprocessing.Queue()
        self.state: ScriptState = ScriptState.INACTIVE
        self._process = None
        self._pause = None
        self._run_id = None
        self._lifecycle_lock = Lock()

    @property
    def pause_requested(self):
        return self._pause is not None and self._pause.snapshot()[1]

    @property
    def intentionally_waiting(self):
        return self.pause_requested or (self._pause is not None
                                        and bool(self._pause.waiting_for_frame.value))

    def state_payload(self):
        available = self._pause is not None and self.state == ScriptState.RUNNING
        generation, paused = self._pause.snapshot() if available else (0, False)
        return {'state': self.state, 'pause_supported': True,
                'run': self._run_id if available else None,
                'paused': paused, 'pause_generation': generation,
                'resume_waiting': available and bool(self._pause.waiting_for_frame.value)}

    async def set_paused(self, run, paused):
        async with self._lifecycle_lock:
            if (self.state != ScriptState.RUNNING or not self._process
                    or not self._process.is_alive() or self._pause is None
                    or self._run_id != run):
                return False
            self._pause.set_paused(paused)
            await self.broadcast_state(self.state_payload())
            return True

    async def start(self):
        async with self._lifecycle_lock:
            await self._start_locked()

    async def _start_locked(self):
        if self._process and self._process.is_alive():
            logger.info(f'Script {self.config_name} is already running; keep the current worker')
            return
        # A fresh worker must not inherit a stale heartbeat from the old one.
        try:
            (Path('log') / 'heartbeat' / (self.config_name + '.json')).unlink()
        except OSError:
            pass
        self.log_pipe_out.close()
        self.log_pipe_in.close()
        self.state_queue.close()
        self.state_queue.cancel_join_thread()
        self.log_pipe_out, self.log_pipe_in = multiprocessing.Pipe(False)
        self.state_queue = multiprocessing.Queue()
        self._pause = WorkerPause(multiprocessing.get_context())
        self._run_id = uuid4().hex
        if self._process:
            logger.warning(f'Script {self.config_name} is initialized')
        self._process = multiprocessing.Process(target=func,
                                                args=(self.config_name, self.state_queue, self.log_pipe_in, self._pause),
                                                name=self.config_name,
                                                daemon=True
                                                )
        self._process.start()
        self.state = ScriptState.RUNNING
        await self.broadcast_state(self.state_payload())

    async def stop(self):
        async with self._lifecycle_lock:
            await self._stop_locked()

    async def _stop_locked(self):
        self.state = ScriptState.INACTIVE
        await self.broadcast_state(self.state_payload())
        if self._process is None:
            logger.warning(f'Script {self.config_name} process is removed')
            return
        if not self._process.is_alive():
            logger.warning(f'Script {self.config_name} is not running')
            return
        self._process.terminate()
        self._process.join(timeout=0.7)
        if self._process.is_alive():
            logger.error(f'Script {self.config_name} subprocess terminate failed')
            self._process.kill()
        self._process = None

    async def coroutine_broadcast_state(self):
        last_status = None
        try:
            while 1:
                if self.state == ScriptState.INACTIVE:
                    await sleep(1)
                    continue
                await sleep(0.1)
                try:
                    current = self.state_payload()
                    if current != last_status:
                        await self.broadcast_state(current)
                        last_status = current
                    if self.state_queue.empty():
                        await sleep(1)
                        continue
                    data = self.state_queue.get_nowait()
                    if not data:
                        await sleep(0.5)
                        continue
                    if 'state' in data and data['state'] in (ScriptState.WARNING, ScriptState.INACTIVE):
                        self.state = data['state']
                        data = {**data, **self.state_payload()}
                    await self.broadcast_state(data)
                except QueueEmpty as e:
                    logger.warning(f'QueueEmpty: {e}')
                    await sleep(0.5)
                    continue
                except Exception as e:
                    logger.error(f'Error: {e}')
                    continue
        except CancelledError as e:
            logger.warning(f'{self.config_name} state coroutine is cancelled')
            return

    async def coroutine_broadcast_log(self):
        try:
            while 1:
                await sleep(0.05)
                try:
                    if not self.log_pipe_out.poll():
                        await sleep(0.3)
                        continue
                    log = self.log_pipe_out.recv()
                    if not log:
                        await sleep(0.5)
                        continue
                    await self.broadcast_log(log)
                except EOFError as e:
                    await sleep(0.5)
                    logger.warning(f'EOFError: {e}')
                    continue
                except Exception as e:
                    logger.error(f'Log Error: {e}')
                    continue
        except CancelledError as e:
            logger.warning(f'{self.config_name} log coroutine is cancelled')
            return


def func(config: str, state_queue: multiprocessing.Queue, log_pipe_in, pause=None) -> None:
    def signal_handler(signum, frame):
        logger.info(f'Script {config} received signal {signum}, exiting gracefully')
        log_pipe_in.close()
        state_queue.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    def start_log() -> None:
        try:
            from module.logger import set_file_logger, set_func_logger
            set_file_logger(name=config)
            set_func_logger(log_pipe_in.send)
        except Exception as e:
            logger.exception(f'Start log error')
            logger.error(f'Error: {e}')
            raise
    start_log()
    import time
    try:
        # while 1:
        #     time.sleep(1)
        #     logger.info(f'Script {config} is running')
        #     state_queue.put({"state": ScriptState.RUNNING})
        from script import Script
        if pause is not None:
            from module.server.worker_pause import install
            install(pause)
            logger.info('Instance pause loaded: oas-instance-pause-v1')
        script = Script(config_name=config)
        script.state_queue = state_queue
        script.loop()
        state_queue.put({"state": ScriptState.INACTIVE})
        time.sleep(0.1)
    except SystemExit as e:
        if e.code not in (None, 0) and not getattr(locals().get('script'), '_final_failure_reported', False):
            from types import SimpleNamespace
            from module.handler.failure_report import report_script_failure
            target = locals().get('script') or SimpleNamespace(config_name=config)
            report_script_failure(target, 'Startup', e, reason='process_exit')
        logger.info(f'Script {config} process exit')
        logger.error(f'Error: {e}')
        state_queue.put({"state": ScriptState.WARNING})
        time.sleep(0.1)
        exit(-1)
    except Exception as e:
        if not getattr(locals().get('script'), '_final_failure_reported', False):
            from types import SimpleNamespace
            from module.handler.failure_report import report_script_failure
            target = locals().get('script') or SimpleNamespace(config_name=config)
            active = getattr(target, '_active_stage', '')
            report_script_failure(target, active if isinstance(active, str) else 'Startup', e,
                                  reason='startup_or_scheduler_exception')
        logger.exception(f'Run script {config} error')
        logger.error(f'Error: {e}')
        state_queue.put({"state": ScriptState.WARNING})
        raise


if __name__ == '__main__':
    p = ScriptProcess('oas1')
    p.start()
    from time import sleep
    sleep(10)
    logger.info(p._process.exitcode)

