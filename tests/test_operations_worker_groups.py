"""Test cleanup across the actual Cron, once, and Runner process chain."""

import json
import os
import shlex
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from jobs import operations_runner, operations_shutdown
from jobs.operations_shutdown import group_alive, signal_group


@pytest.mark.parametrize("case", ["frozen_after_leader_exit", "frozen_at_spawn"])
def test_unresponsive_runner_cleans_owned_worker_groups(tmp_path, monkeypatch, case):
    repository = Path(__file__).resolve().parents[1]
    fixture = repository / "tests/operations_shutdown_fixture.py"
    scheduler = tmp_path / "cron-fixture"
    scheduler.write_text(
        "#!/bin/sh\n" + f"exec {shlex.quote(sys.executable)} -B {shlex.quote(str(fixture))} scheduler \"$@\"\n"
    )
    scheduler.chmod(0o700)
    monkeypatch.setenv("FIXTURE_ROOT", str(tmp_path))
    monkeypatch.setenv("FIXTURE_LANE_ROLE", "boot")
    monkeypatch.setenv("FIXTURE_SHUTDOWN_CASE", case)
    monkeypatch.setenv("FIXTURE_CLEANUP_SECONDS", "0")
    monkeypatch.setenv("PYTHONPATH", str(repository))
    command = [sys.executable, "-B", str(fixture), "cron"]

    try:
        with subprocess.Popen(command) as wrapper:
            try:
                ready = tmp_path / "worker-ready"
                deadline = monotonic() + 6
                while not ready.exists() and wrapper.poll() is None and monotonic() < deadline:
                    sleep(0.02)
                assert ready.is_file()
                wrapper.send_signal(signal.SIGTERM)
                assert wrapper.wait(timeout=8) == 124
            finally:
                if wrapper.poll() is None:
                    wrapper.kill()

        if case == "frozen_after_leader_exit":
            leader = int((tmp_path / "reaped-worker-leader").read_text())
            with pytest.raises(ProcessLookupError):
                os.getsid(leader)
        else:
            assert (tmp_path / "untracked-worker-leader").is_file()

        record = tmp_path / "ledger/v1/real/process/fixture/inputs/fixed-input.json"
        assert json.loads(record.read_bytes())["status"] == "running"
        heartbeat = tmp_path / "descendant-heartbeat"
        last = heartbeat.stat().st_mtime_ns
        sleep(0.15)
        assert heartbeat.stat().st_mtime_ns == last
    finally:
        for name in ("descendant-pid", "worker-pid", "runner-pid"):
            path = tmp_path / name
            if path.is_file():
                try:
                    os.kill(int(path.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass


def test_group_in_another_session_cannot_be_signalled(monkeypatch):
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"], start_new_session=True) as unrelated:
        try:
            assert group_alive(unrelated.pid, unrelated.pid)
            with monkeypatch.context() as patch:
                patch.setattr(os, "kill", lambda *_: pytest.fail("An unrelated process was signalled"))
                patch.setattr(os, "killpg", lambda *_: pytest.fail("An unrelated group was signalled"))
                assert not signal_group(os.getsid(0), unrelated.pid, signal.SIGKILL)
            assert unrelated.poll() is None
        finally:
            unrelated.kill()


@pytest.mark.parametrize("member", [(800, 700), (400, 700), None, (400, 500)])
def test_linux_revalidates_owned_membership_after_pidfd_open(monkeypatch, member):
    pid, session, group = 600, 400, 500
    fd = os.open(os.devnull, os.O_RDONLY)
    calls = []

    def open_pidfd(value):
        calls.append(("open", value))
        return fd

    def read_membership(value):
        calls.append(("check", value))
        return member

    monkeypatch.setattr(os, "pidfd_open", open_pidfd, raising=False)
    monkeypatch.setattr(operations_shutdown, "_process_membership", read_membership)
    monkeypatch.setattr(signal, "pidfd_send_signal", lambda *args: calls.append(("signal", *args)), raising=False)
    monkeypatch.setattr(os, "kill", lambda *_: pytest.fail("Linux signalling used a recyclable numeric PID"))
    monkeypatch.setattr(os, "killpg", lambda *_: pytest.fail("Linux signalling used a recyclable numeric PGID"))
    allowed = member == (session, group)
    assert operations_shutdown._signal_linux_member(pid, session, group, signal.SIGKILL) is allowed
    assert calls == [("open", pid), ("check", pid)] + ([("signal", fd, signal.SIGKILL)] if allowed else [])
    with pytest.raises(OSError):
        os.fstat(fd)


def test_linux_cannot_fall_back_to_numeric_signalling_without_pidfd(monkeypatch):
    def unavailable(*_):
        raise PermissionError("Synthetic unavailable pidfd")

    monkeypatch.setattr(os, "pidfd_open", unavailable, raising=False)
    monkeypatch.setattr(signal, "pidfd_send_signal", lambda *_: pytest.fail("No pidfd was opened"), raising=False)
    monkeypatch.setattr(os, "kill", lambda *_: pytest.fail("Linux fell back to a numeric PID"))
    monkeypatch.setattr(os, "killpg", lambda *_: pytest.fail("Linux fell back to a numeric PGID"))
    assert not operations_shutdown._signal_linux_member(600, 400, 500, signal.SIGKILL)


def test_reaped_standalone_worker_session_cannot_be_probed_or_signalled(monkeypatch):
    previous = SimpleNamespace(pid=600, returncode=0)
    monkeypatch.setattr(operations_runner, "session_alive", lambda *_: pytest.fail("Reaped session was probed"))
    monkeypatch.setattr(operations_runner, "signal_session", lambda *_: pytest.fail("Reaped session was signalled"))
    assert operations_runner._worker_exit(previous, previous.pid) == 0
    operations_runner._signal_worker(previous, previous.pid, signal.SIGKILL)
