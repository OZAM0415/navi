"""Local tests for the runtime entrypoint, without starting Docker."""

import json
import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path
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


@pytest.mark.parametrize(("lane_role", "case", "cleanup_seconds", "expected"), [
    ("scheduled", "graceful", 3, 0),
    ("boot", "graceful", 8, 0),
    ("scheduled", "forced", 0, 124),
    ("boot", "unexpected", 0, 1),
    ("scheduled", "preflight", 0, 0),
    ("boot", "reservation", 0, 0),
    ("boot", "schedule_test", 0, 0),
    ("boot", "frozen_runner", 0, 124),
    ("scheduled", "scheduler_disappears", 0, 7),
    ("boot", "completed_leader_with_descendant", 0, 0),
])
def test_cron_shutdown_through_runner(tmp_path, monkeypatch, lane_role, case, cleanup_seconds, expected):
    repository = Path(__file__).resolve().parents[1]
    fixture = repository / "tests/operations_shutdown_fixture.py"
    scheduler = tmp_path / "cron-fixture"
    scheduler.write_text(
        "#!/bin/sh\n" + f"exec {shlex.quote(sys.executable)} -B {shlex.quote(str(fixture))} scheduler \"$@\"\n"
    )
    scheduler.chmod(0o700)
    monkeypatch.setenv("FIXTURE_ROOT", str(tmp_path))
    monkeypatch.setenv("FIXTURE_LANE_ROLE", lane_role)
    monkeypatch.setenv("FIXTURE_SHUTDOWN_CASE", case)
    monkeypatch.setenv("FIXTURE_CLEANUP_SECONDS", str(cleanup_seconds))
    monkeypatch.setenv("PYTHONPATH", str(repository))
    command = [sys.executable, "-B", str(fixture), "cron"]
    inputs = tmp_path / "ledger/v1/real/process/fixture/inputs"

    def await_file(file, wrapper):
        deadline = monotonic() + 6
        while not file.exists() and wrapper.poll() is None and monotonic() < deadline:
            sleep(0.02)
        assert file.is_file()

    with subprocess.Popen(command) as wrapper:
        try:
            await_file(tmp_path / "worker-ready", wrapper)
            if case == "completed_leader_with_descendant":
                await_file(tmp_path / "worker-returning", wrapper)
                sleep(0.3)
                assert json.loads((inputs / "fixed-input.json").read_bytes())["status"] == "running"
            if case == "frozen_runner":
                os.kill(int((tmp_path / "runner-pid").read_text()), signal.SIGSTOP)
            if case != "scheduler_disappears":
                wrapper.send_signal(signal.SIGTERM)
            if case == "reservation":
                await_file(tmp_path / "shutdown-gate-reached", wrapper)
                (tmp_path / "release").touch()
            elif case == "schedule_test":
                await_file(tmp_path / "stop-observed", wrapper)
                (tmp_path / "release").touch()
            assert wrapper.wait(timeout=4 if case == "scheduler_disappears" else 16) == expected
        finally:
            if wrapper.poll() is None:
                if case in {"scheduler_disappears", "completed_leader_with_descendant"}:
                    wrapper.send_signal(signal.SIGTERM)
                    try:
                        wrapper.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        wrapper.kill()
                else:
                    wrapper.kill()

    assert not (tmp_path / "pid").exists()
    if case in {"preflight", "reservation", "schedule_test"}:
        assert not list(inputs.glob("*.json"))
        assert not list(inputs.with_name("attempts").glob("*.json"))
        assert not (tmp_path / "worker-heartbeat").exists()
        if case == "reservation":
            assert not (tmp_path / "worker-launched").exists()
        if case == "schedule_test":
            assert not (tmp_path / "scheduler-started").exists()
        return

    roles = ("descendant",) if case == "completed_leader_with_descendant" else ("worker", "descendant")
    for role in roles:
        if case != "frozen_runner":
            assert (tmp_path / f"{role}-term").is_file()
        assert (tmp_path / f"{role}-cleaned").is_file() is (case not in {"forced", "frozen_runner"})
        heartbeat = tmp_path / f"{role}-heartbeat"
        last = heartbeat.stat().st_mtime_ns
        sleep(0.12)
        assert heartbeat.stat().st_mtime_ns == last
    record = inputs / "fixed-input.json"
    state = json.loads(record.read_bytes())
    if case == "frozen_runner":
        # The stopped runner had no opportunity to update the durable attempt.
        assert state["status"] == "running" and state["attempt"] == 1
    else:
        assert state["exit_code"] == (124 if case == "forced" else 143)
    if case == "unexpected":
        assert state["status"] == "failed" and state["reason"] == "shutdown_child_exit"
    if case == "forced":
        assert state["status"] == "interrupted" and state["reason"] == "shutdown_timeout"
    if case in {"forced", "frozen_runner"}:
        monkeypatch.setenv("FIXTURE_LANE_ROLE", "boot")
        monkeypatch.setenv("FIXTURE_SHUTDOWN_CASE", "recovery")
        with subprocess.Popen(command) as wrapper:
            try:
                await_file(tmp_path / "recovered", wrapper)
                deadline = monotonic() + 6
                while json.loads(record.read_bytes())["status"] != "succeeded" and monotonic() < deadline:
                    sleep(0.02)
                wrapper.send_signal(signal.SIGTERM)
                assert wrapper.wait(timeout=8) == 0
            finally:
                if wrapper.poll() is None:
                    wrapper.kill()
        state = json.loads(record.read_bytes())
        assert state["status"] == "succeeded" and state["attempt"] == 2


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
            assert entrypoint.wait_children([job], monotonic() + 0.2) == [124]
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
