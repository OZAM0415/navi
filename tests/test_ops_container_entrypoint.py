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

    def spawn(command: list[str]):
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
""", str(ready), str(stopped)])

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
