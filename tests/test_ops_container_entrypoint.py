"""Local tests for the runtime entrypoint, without starting Docker."""

import subprocess
import sys
from threading import Thread
from time import monotonic, sleep

import pytest

from infra.ops import entrypoint
from infra.ops.entrypoint import cron_line, require_data_volume


def test_volume_requires_mount_and_matching_marker(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / ".nabi-volume-id").write_text("known-data-id\n")
    mounts = tmp_path / "mountinfo"
    mounts.write_text(f"91 34 8:4 /persistent {data} rw - ext4 /dev/test rw\n")
    require_data_volume(data, mounts, "known-data-id")

    with pytest.raises(ValueError, match="identity"):
        require_data_volume(data, mounts, "wrong")
    mounts.write_text("")
    with pytest.raises(ValueError, match="mount"):
        require_data_volume(data, mounts, "known-data-id")


def test_volume_does_not_read_linked_marker(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    external = tmp_path / "other-filesystem"
    external.write_text("known-data-id\n")
    (data / ".nabi-volume-id").symlink_to(external)
    mounts = tmp_path / "mountinfo"
    mounts.write_text(f"91 34 8:4 /persistent {data} rw - ext4 /dev/test rw\n")
    with pytest.raises(ValueError, match="identity"):
        require_data_volume(data, mounts, "known-data-id")


@pytest.mark.parametrize("schedule", ["*/10 * * * *", "15 1-12/2 * * 1,3"])
def test_cron_renders_only_the_selected_lane(schedule):
    result = cron_line(schedule, "process")
    assert result.startswith(f"{schedule} exec ")
    assert result.rstrip().endswith(" once process")
    assert len(result.splitlines()) == 1


@pytest.mark.parametrize("schedule", ["* * * * *\n", "* * * * *; true", "@reboot", "* * * *"])
def test_cron_does_not_accept_commands_or_extra_lines(schedule):
    with pytest.raises(ValueError, match="schedule"):
        cron_line(schedule, "process")


def test_cron_stop_notifies_an_active_job(tmp_path, monkeypatch):
    marker, ready, stopped = (tmp_path / name for name in ("stop", "ready", "stopped"))
    original = subprocess.Popen
    real_signal = entrypoint.signal.signal

    def spawn(command: list[str], **kwargs):
        assert command[-3:] == ["--config", "/fixture/config.json", "process"]
        return original([sys.executable, "-c", """
import signal
import sys
from pathlib import Path

def stop(signum, frame):
    Path(sys.argv[2]).touch()
    sys.exit(0)

signal.signal(signal.SIGTERM, stop)
Path(sys.argv[1]).touch()
while True:
    signal.pause()
""", str(ready), str(stopped)], **kwargs)

    def request_stop():
        deadline = monotonic() + 4
        while not ready.exists() and monotonic() < deadline:
            sleep(0.01)
        marker.touch()

    handlers = [(signum, entrypoint.signal.getsignal(signum))
                for signum in (entrypoint.signal.SIGTERM, entrypoint.signal.SIGINT)]
    monkeypatch.setattr(entrypoint, "volume", lambda: None)
    monkeypatch.setattr(entrypoint.subprocess, "Popen", spawn)
    monkeypatch.setenv("NABI_OPERATIONS_CONFIG", "/fixture/config.json")
    monkeypatch.setenv("NABI_CRON_STOP_FILE", str(marker))
    trigger = Thread(target=request_stop)
    trigger.start()
    try:
        assert entrypoint.run_once("process") == 0
    finally:
        trigger.join(timeout=5)
        for signum, handler in handlers:
            real_signal(signum, handler)
    assert stopped.is_file()


@pytest.mark.parametrize(("cleanup_seconds", "exit_code"), [(3, 0), (60, 124)])
@pytest.mark.parametrize("lane_role", ["boot", "scheduled"])
def test_cron_shutdown_waits_for_job_cleanup_or_reports_timeout(tmp_path, monkeypatch, cleanup_seconds, exit_code, lane_role):
    import signal

    boot, cron_binary, entry = (tmp_path / name for name in ("once.py", "cron.py", "cron-entry.py"))
    boot.write_text("""
import os
import signal
import sys
import time
from pathlib import Path

work = Path(os.environ["FIXTURE_ROOT"])
marker = Path(os.environ["NABI_CRON_STOP_FILE"])
if os.environ["FIXTURE_LANE_ROLE"] == "scheduled" and "scheduled" not in sys.argv:
    raise SystemExit(0)
signal.signal(signal.SIGTERM, lambda *_: None)
(work / "ready").touch()
while not marker.exists():
    time.sleep(0.02)
(work / "notified").touch()
if float(os.environ["FIXTURE_CLEANUP_SECONDS"]) >= 60:
    # Report the same bounded timeout as the real once wrapper without waiting for the Compose deadline.
    time.sleep(2.5)
    (marker.parent / "shutdown-incomplete").touch()
    raise SystemExit(124)
time.sleep(float(os.environ["FIXTURE_CLEANUP_SECONDS"]))
(work / "cleaned").touch()
""")
    cron_binary.write_text("""#!/usr/bin/env python3
import os
import signal
import subprocess
import sys

if "-test" in sys.argv:
    raise SystemExit(0)
stop = False
def receive(signum, frame):
    global stop
    stop = True
signal.signal(signal.SIGTERM, receive)
scheduled = None
if os.environ["FIXTURE_LANE_ROLE"] == "scheduled":
    scheduled = subprocess.Popen([sys.executable, os.environ["FIXTURE_JOB"], "scheduled"])
while not stop:
    signal.pause()
if scheduled is not None:
    scheduled.wait()
""")
    cron_binary.chmod(0o700)
    entry.write_text("""
import os
from pathlib import Path
from infra.ops import entrypoint
entrypoint.volume = lambda: None
entrypoint.CRON = os.environ["FIXTURE_CRON"]
entrypoint.BOOT = Path(os.environ["FIXTURE_JOB"])
entrypoint.PID = Path(os.environ["FIXTURE_ROOT"]) / "pid"
raise SystemExit(entrypoint.cron("process"))
""")
    monkeypatch.setenv("FIXTURE_ROOT", str(tmp_path))
    monkeypatch.setenv("FIXTURE_CRON", str(cron_binary))
    monkeypatch.setenv("FIXTURE_JOB", str(boot))
    monkeypatch.setenv("FIXTURE_LANE_ROLE", lane_role)
    monkeypatch.setenv("FIXTURE_CLEANUP_SECONDS", str(cleanup_seconds))
    monkeypatch.setenv("PYTHONPATH", str(entrypoint.BOOT.parents[2]))

    with subprocess.Popen([sys.executable, "-B", str(entry)]) as wrapper:
        deadline = monotonic() + 6
        while not (tmp_path / "ready").exists() and monotonic() < deadline:
            sleep(0.02)
        assert (tmp_path / "ready").is_file()
        wrapper.send_signal(signal.SIGTERM)
        assert wrapper.wait(timeout=10) == exit_code

    assert (tmp_path / "notified").is_file()
    assert (tmp_path / "cleaned").exists() is (exit_code == 0)
    assert not (tmp_path / "pid").exists()


def test_once_does_not_spawn_after_shutdown_marker(tmp_path, monkeypatch):
    marker = tmp_path / "stop"
    marker.touch()
    monkeypatch.setattr(entrypoint, "volume", lambda: None)
    monkeypatch.setattr(entrypoint, "Stop", lambda: type("Stop", (), {"requested": False})())
    monkeypatch.setenv("NABI_CRON_STOP_FILE", str(marker))
    monkeypatch.setattr(entrypoint.subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("Launched after stop"))
    assert entrypoint.run_once("process") == 0


def test_forced_stop_reports_timeout_and_signals_the_process_group(tmp_path):
    import os
    import signal

    ready, heartbeat = (tmp_path / name for name in ("ready", "heartbeat"))
    script = """
import subprocess
import sys
import time
from pathlib import Path
child = subprocess.Popen([sys.executable, "-c", '''
import sys
import time
from pathlib import Path
path = Path(sys.argv[1])
while True:
    path.touch()
    time.sleep(0.025)
''', sys.argv[2]])
Path(sys.argv[1]).write_text(str(child.pid))
time.sleep(10)
"""
    with subprocess.Popen([sys.executable, "-c", script, str(ready), str(heartbeat)], start_new_session=True) as job:
        deadline = monotonic() + 3
        while not heartbeat.exists() and monotonic() < deadline:
            sleep(0.02)
        assert heartbeat.exists() and ready.is_file()
        try:
            assert entrypoint.wait_child(job, seconds=0.1) == 124
            assert job.poll() == -signal.SIGKILL
            last_mtime = heartbeat.stat().st_mtime_ns
            sleep(0.12)
            assert heartbeat.stat().st_mtime_ns == last_mtime
        finally:
            # The matching process group belongs exclusively to this fixture.
            try:
                os.killpg(job.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
