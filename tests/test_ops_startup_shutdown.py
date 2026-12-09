"""Exercise the real Cron entrypoint while its scheduler validates a crontab."""

import fcntl
import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import pytest

from jobs.operations_shutdown import launch_gate


def test_shutdown_launch_gate_can_wait_past_default_start_budget(tmp_path):
    marker = tmp_path / "stop"
    with (tmp_path / "launch.lock").open("a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)

        def release():
            sleep(1.15)
            fcntl.flock(held, fcntl.LOCK_UN)

        thread = Thread(target=release)
        thread.start()
        try:
            with launch_gate(marker, deadline=monotonic() + 2.5):
                pass
        finally:
            thread.join(timeout=3)


@pytest.mark.parametrize(("mode", "expected"), [("graceful", 0), ("stubborn", 124), ("leader_only", 124)])
def test_cron_shutdown_during_scheduler_validation(tmp_path, monkeypatch, mode, expected):
    scheduler = tmp_path / "scheduler"
    script = tmp_path / "scheduler.py"
    script.write_text("""
import os
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep

root = Path(os.environ["FIXTURE_ROOT"])
mode = os.environ["FIXTURE_SHUTDOWN_MODE"]
role = "descendant" if "descendant" in sys.argv else "validator"
if role == "validator" and "-test" not in sys.argv:
    (root / "scheduler-started").touch()
    raise SystemExit(1)

child = None
def stop(*_):
    (root / (role + "-term")).touch()
    if mode == "stubborn" or (mode == "leader_only" and role == "descendant"):
        return
    if mode == "graceful" and child is not None:
        child.wait(timeout=1)
    raise SystemExit(0)

signal.signal(signal.SIGTERM, stop)
if role == "validator":
    child = subprocess.Popen([sys.executable, "-B", __file__, "descendant"])
    child_ready = root / "descendant-heartbeat"
    until = monotonic() + 3
    while not child_ready.exists() and monotonic() < until:
        sleep(0.01)
(root / (role + "-pid")).write_text(str(os.getpid()))
until = monotonic() + 3
while monotonic() < until:
    (root / (role + "-heartbeat")).touch()
    sleep(0.015)
if child is not None:
    child.wait(timeout=1)
""")
    scheduler.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -B {shlex.quote(str(script))} "$@"\n')
    scheduler.chmod(0o700)
    monkeypatch.setenv("FIXTURE_ROOT", str(tmp_path))
    monkeypatch.setenv("FIXTURE_SHUTDOWN_MODE", mode)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    program = f"""
from pathlib import Path
from infra.ops import entrypoint
entrypoint.volume = lambda: None
entrypoint.CRON = {str(scheduler)!r}
entrypoint.PID = Path({str(tmp_path / 'cron.pid')!r})
entrypoint.JOB_STOP_SECONDS = 1.0
entrypoint.CRON_STOP_SECONDS = 1.25
raise SystemExit(entrypoint.cron("process"))
"""
    with subprocess.Popen([sys.executable, "-B", "-c", program]) as wrapper:
        try:
            ready = tmp_path / "validator-heartbeat"
            until = monotonic() + 3
            while not ready.exists() and monotonic() < until and wrapper.poll() is None:
                sleep(0.01)
            assert ready.exists()
            started = monotonic()
            wrapper.send_signal(signal.SIGTERM)
            assert wrapper.wait(timeout=6) == expected
            assert monotonic() - started < 1.6
            assert not (tmp_path / "scheduler-started").exists()
            assert not (tmp_path / "cron.pid").exists()
            for role in ("validator", "descendant"):
                assert (tmp_path / (role + "-term")).exists()
                heartbeat = tmp_path / (role + "-heartbeat")
                last = heartbeat.stat().st_mtime_ns
                sleep(0.08)
                assert heartbeat.stat().st_mtime_ns == last
        finally:
            for role in ("validator", "descendant"):
                path = tmp_path / (role + "-pid")
                if path.exists():
                    try:
                        os.kill(int(path.read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            if wrapper.poll() is None:
                wrapper.kill()
