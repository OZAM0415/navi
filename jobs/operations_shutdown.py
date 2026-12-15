"""Share the Cron shutdown boundary across the local process hierarchy."""

import fcntl
import math
import os
import signal
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from time import monotonic, sleep


STOP_FILE_ENV = "NABI_CRON_STOP_FILE"


class LaunchGateTimeout(TimeoutError):
    """The Cron launch gate could not be acquired within its local bound."""


def stop_deadline(marker: Path) -> float | None:
    try:
        deadline = float(marker.read_text())
        return deadline if math.isfinite(deadline) else None
    except (OSError, ValueError):
        return None


@cache
def _darwin_pid_list():
    import ctypes

    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    listpids = libproc.proc_listpids
    listpids.argtypes = (ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int)
    listpids.restype = ctypes.c_int
    return listpids


def _darwin_pids(group: int | None) -> Iterator[int]:
    import ctypes

    # Darwin's sys/proc_info.h: PROC_ALL_PIDS=1, PROC_PGRP_ONLY=2.
    query, scope = (1, 0) if group is None else (2, group)
    listpids = _darwin_pid_list()
    width = ctypes.sizeof(ctypes.c_int)
    capacity = listpids(query, scope, None, 0) // width + 32
    while True:
        buffer = (ctypes.c_int * capacity)()
        size = listpids(query, scope, buffer, ctypes.sizeof(buffer))
        if size < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        if size < ctypes.sizeof(buffer):
            yield from (pid for pid in buffer[:size // width] if pid > 1)
            return
        capacity *= 2


def _process_membership(pid: int) -> tuple[int, int] | None:
    """Return a live process's (session, group), excluding unreaped zombies."""
    try:
        if sys.platform == "darwin":
            # Both lookups reject zombies on Darwin.
            return os.getsid(pid), os.getpgid(pid)
        stat = Path(f"/proc/{pid}/stat").read_bytes()
    except (ProcessLookupError, FileNotFoundError, PermissionError):
        return None
    # The command in parentheses may contain spaces and parentheses.
    fields = stat.rpartition(b")")[2].split()
    if len(fields) < 4:
        return None
    state, _, group, session = fields[:4]
    if state in (b"Z", b"X", b"x"):
        return None
    return int(session), int(group)


def _owned_members(session: int, group: int | None = None) -> Iterator[tuple[int, int]]:
    if session <= 1:
        return
    if sys.platform == "darwin":
        pids = _darwin_pids(group)
    else:
        pids = (int(path.name) for path in Path("/proc").iterdir() if path.name.isdecimal())
    for pid in pids:
        member = _process_membership(pid)
        if member is not None and member[0] == session and (group is None or member[1] == group):
            yield pid, member[1]


def group_alive(session_id: int, group_id: int) -> bool:
    if session_id <= 1 or group_id <= 1:
        return False
    # The group leader need not survive the members, but checking it first is cheap.
    return (_process_membership(group_id) == (session_id, group_id)
            or next(_owned_members(session_id, group_id), None) is not None)


def session_leader_alive(session_id: int) -> bool:
    return session_id > 1 and _process_membership(session_id) == (session_id, session_id)


def session_alive(session_id: int) -> bool:
    return session_leader_alive(session_id) or next(_owned_members(session_id), None) is not None


def _signal_linux_member(pid: int, session: int, group: int, signum: int) -> bool:
    # Open first and then revalidate the numeric PID. A pidfd cannot signal a
    # later process that reuses that PID, even if it exits after this check.
    open_pidfd = getattr(os, "pidfd_open", None)
    send_signal = getattr(signal, "pidfd_send_signal", None)
    if open_pidfd is None or send_signal is None:
        return False
    try:
        fd = open_pidfd(pid)
    except OSError:
        return False
    try:
        if _process_membership(pid) != (session, group):
            return False
        try:
            send_signal(fd, signum)
            return True
        except OSError:
            return False
    finally:
        os.close(fd)


def _signal_members(session: int, group: int | None, signum: int) -> bool:
    signalled = False
    for pid, member_group in _owned_members(session, group):
        if sys.platform.startswith("linux"):
            signalled |= _signal_linux_member(pid, session, member_group, signum)
        elif _process_membership(pid) == (session, member_group):
            try:
                os.kill(pid, signum)
                signalled = True
            except ProcessLookupError:
                pass
    return signalled


def signal_group(session_id: int, group_id: int, signum: int) -> bool:
    return group_id > 1 and _signal_members(session_id, group_id, signum)


def signal_session(session_id: int, signum: int) -> bool:
    """Signal live members of a caller-owned session while it holds the child."""
    return _signal_members(session_id, None, signum)


@contextmanager
def launch_gate(marker: Path, *, deadline: float | None = None):
    until = monotonic() + 1 if deadline is None else deadline
    with marker.with_name("launch.lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = until - monotonic()
                if remaining <= 0:
                    raise LaunchGateTimeout("Cron launch gate did not close")
                sleep(min(0.025, remaining))
        yield
