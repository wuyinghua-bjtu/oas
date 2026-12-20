"""Cooperative, process-local pause checkpoints for one OAS worker."""
from contextlib import contextmanager
from functools import wraps
import logging
import threading
import time
from weakref import WeakKeyDictionary


_gate = None
_local = threading.local()
_waiting_lock = threading.Lock()
_log = logging.getLogger(__name__)


class WorkerPause:
    def __init__(self, context):
        # Only the parent writes control, under the lifecycle lock. Only the
        # child writes the waiter count. Aligned 32-bit reads on Windows/Linux
        # do not leave an IPC lock held if the worker is terminated.
        self.control = context.RawValue('I', 0)
        self.waiting_for_frame = context.RawValue('I', 0)
        # Publish the alternate clock slot with the same generation as the pause
        # flag. Readers never wait on a lock owned by another process. A running
        # slot stores the cumulative pause offset; a paused slot freezes time.
        self.clock = context.RawArray('q', 2)

    def snapshot(self):
        value = self.control.value
        return value >> 1, bool(value & 1)

    def set_paused(self, paused):
        current = self.control.value
        if bool(current & 1) != paused:
            generation = current >> 1
            clock = time.monotonic_ns() - self.clock[generation & 1]
            self.clock[(generation + 1) & 1] = clock
            self.control.value = (generation + 1) * 2 + int(paused)

    def active_time(self):
        # An already-running backend may spawn a new worker with a gate
        # serialized by the old code. It cannot provide pause durations.
        slots = getattr(self, 'clock', None)
        if slots is None:
            return time.monotonic()
        while True:
            control = self.control.value
            clock = slots[(control >> 1) & 1]
            now = time.monotonic_ns()
            if control == self.control.value:
                return (clock if control & 1 else now - clock) / 1_000_000_000

    def wait(self):
        while True:
            generation, paused = self.snapshot()
            if not paused:
                return generation
            time.sleep(.05)


def checkpoint():
    if _gate is not None:
        return _gate.wait()
    return 0

def current_generation():
    return _gate.snapshot()[0] if _gate is not None else 0


def active_time():
    """Monotonic worker time with every requested pause removed."""
    return _gate.active_time() if _gate is not None else time.monotonic()


class ObservationInterrupted(Exception):
    """A pause invalidated an input that has not yet been sent."""


def require_generation(generation):
    if _gate is not None and _gate.snapshot() != (generation, False):
        raise ObservationInterrupted()


@contextmanager
def observation_input(generation):
    """Let a loop that can re-recognize the screen discard stale inputs."""
    previous = getattr(_local, 'input_generation', None)
    require_generation(generation)
    _local.input_generation = generation
    try:
        yield
    finally:
        _local.input_generation = previous


def capture_frame(device, getter, *args, _method='screenshot', **kwargs):
    if _gate is None or getattr(_local, 'capturing', False):
        return getter(*args, **kwargs)
    while True:
        generation = checkpoint()
        frames = _local.__dict__.setdefault('frames', WeakKeyDictionary())
        previous, _, _ = frames.get(device, (-1, None, None))
        if generation and generation != previous and hasattr(device, 'stuck_record_clear'):
            device.stuck_record_clear()
            device.click_record_clear()
        _local.capturing = True
        try:
            result = getter(*args, **kwargs)
        finally:
            _local.capturing = False
        if _gate.snapshot() == (generation, False):
            if getattr(_local, 'checking_frame', False):
                return result
            frame = result if result is not None else getattr(device, 'image', None)
            # Some capture engines reuse their native buffers between frames.
            if hasattr(frame, 'copy'):
                frame = frame.copy()
            observation = generation, frame, _method
            frames[device] = observation
            device._worker_pause_observation = observation
            return result


def capture(method):
    @wraps(method)
    def wrapped(device, *args, **kwargs):
        return capture_frame(device, method, device, *args, _method=method.__name__, **kwargs)
    return wrapped


def admit_input(device=None, *, revalidate=True):
    """An input admitted here is in flight. A later pause blocks the next input."""
    if _gate is None:
        return
    generation = getattr(_local, 'input_generation', None)
    if generation is not None and revalidate:
        require_generation(generation)
        return
    frames = _local.__dict__.setdefault('frames', WeakKeyDictionary())
    absent = (0, None, None)
    previous, expected, method = (
        frames.get(device, getattr(device, '_worker_pause_observation', absent))
        if device is not None else absent)
    generation = checkpoint()
    if (not revalidate or expected is None or previous == generation
            or getattr(_local, 'checking_frame', False)):
        return
    from numpy import array_equal

    # The stack still holds a pending input. Never send it on a changed screen.
    blocked = False
    _local.checking_frame = True
    try:
        while True:
            generation = checkpoint()
            result = getattr(device, method)()
            fresh = result if result is not None else getattr(device, 'image', None)
            if (not getattr(device, 'last_screenshot_black', False)
                    and array_equal(expected, fresh)
                    and _gate.snapshot() == (generation, False)):
                # A fresh frame now authorizes the pending input. Further
                # inputs in the same generation use the normal device path.
                frames[device] = generation, expected, method
                device._worker_pause_observation = frames[device]
                return
            if not blocked:
                with _waiting_lock:
                    _gate.waiting_for_frame.value += 1
                blocked = True
                _log.warning('Paused input withheld because the game screen changed')
            # Avoid long sleeps and leave game/process/progress intact.
            time.sleep(.3)
    finally:
        _local.checking_frame = False
        if blocked:
            with _waiting_lock:
                _gate.waiting_for_frame.value -= 1


def input_method(method):
    @wraps(method)
    def wrapped(device, *args, **kwargs):
        admit_input(device)
        return method(device, *args, **kwargs)
    return wrapped


def shell_method(method):
    @wraps(method)
    def wrapped(device, cmd, *args, **kwargs):
        if not isinstance(cmd, str):
            cmd = list(cmd)
        first = cmd.lstrip().split(maxsplit=1)[:1] if isinstance(cmd, str) else cmd[:1]
        if first and first[0] not in ('dumpsys', 'getprop', 'pidof', 'screencap'):
            # Capturing the screen may itself use adb_shell. A read or setup call
            # must not recursively enter the pending-input revalidation path.
            admit_input(device, revalidate=first[0] in ('input', 'am', 'monkey', 'sendevent', 'sh', 'su'))
        return method(device, cmd, *args, **kwargs)
    return wrapped


def install(gate):
    """Install checkpoints only in the individual script subprocess."""
    global _gate
    from module.device.device import Device

    _gate = gate
    if not hasattr(gate, 'clock'):
        _log.warning('Backend pause clock unavailable for this worker; settlement uses elapsed time')
    for name in ('screenshot', 'screenshot_window_background', 'screenshot_nemu_ipc',
                 'screenshot_adb', 'screenshot_adb_nc', 'screenshot_uiautomator2',
                 'screenshot_droidcast', 'screenshot_droidcast_raw', 'screenshot_scrcpy'):
        if hasattr(Device, name):
            setattr(Device, name, capture(getattr(Device, name)))
    Device.adb_shell = shell_method(Device.adb_shell)
    transports = (
        'window_message', 'adb', 'uiautomator2', 'minitouch', 'scrcpy', 'nemu_ipc',
    )
    for action in ('click', 'long_click', 'swipe', 'drag', 'scroll'):
        for transport in transports:
            name = f'{action}_{transport}'
            if hasattr(Device, name):
                setattr(Device, name, input_method(getattr(Device, name)))
    for name in ('swipe_vector_window_message2', 'app_start', 'app_stop',
                 'app_start_adb', 'app_stop_adb', 'app_start_uiautomator2', 'app_stop_uiautomator2',
                 'emulator_start', 'emulator_stop'):
        if hasattr(Device, name):
            setattr(Device, name, input_method(getattr(Device, name)))
