"""Share the Cron shutdown boundary across the local process hierarchy."""

import fcntl
import math
import os
import signal
from contextlib import contextmanager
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


def worker_group_file(marker: Path, runner_pid: int) -> Path:
    return marker.with_name(f"worker-{runner_pid}.pgid")


def stop_worker_group(marker: Path, runner_pid: int) -> None:
    # The still-owned runner is a session leader. Signal a recorded group only
    # when its leader proves it belongs to that runner's session.
    try:
        group = int(worker_group_file(marker, runner_pid).read_text())
        if group > 1 and group != runner_pid and os.getsid(group) == runner_pid and os.getpgid(group) == group:
            os.killpg(group, signal.SIGKILL)
    except (OSError, ValueError):
        return


@contextmanager
def launch_gate(marker: Path):
    until = monotonic() + 1
    with marker.with_name("launch.lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if monotonic() >= until:
                    raise LaunchGateTimeout("Cron launch gate did not close")
                sleep(0.025)
        yield
