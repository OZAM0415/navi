"""Verify the persistent volume and run independent jobs from foreground Cron."""

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from time import monotonic, sleep

from jobs.operations_shutdown import (
    STOP_FILE_ENV, LaunchGateTimeout, launch_gate, session_alive, session_leader_alive, signal_session, stop_deadline,
)

DATA = Path("/nabi/data")
MOUNTINFO = Path("/proc/self/mountinfo")
CRON = "/usr/local/bin/supercronic"
PID = Path("/tmp/nabi-cron.pid")
BOOT = Path(__file__).resolve()
SCHEDULES = {"collect": "*/30 * * * *", "process": "*/10 * * * *", "index": "*/10 * * * *"}
JOB_STOP_SECONDS = 24
CRON_STOP_SECONDS = 30
EXIT_TIMEOUT = 124
POLL_SECONDS = 0.05
REAP_SECONDS = 0.1


class VolumeError(ValueError):
    """The expected persistent data mount is unavailable."""


def require_data_volume(root: Path, mounts: Path, expected: str) -> None:
    for row in mounts.read_text().splitlines():
        fields = row.split()
        if len(fields) > 5 and fields[4] == str(root):
            break
    else:
        raise VolumeError("Expected persistent data bind mount")
    marker = root / ".nabi-volume-id"
    if (not expected or marker.is_symlink() or not marker.is_file()
            or marker.read_text().strip() != expected):
        raise VolumeError("Persistent data volume identity could not be verified")


def volume() -> None:
    require_data_volume(DATA, MOUNTINFO, os.environ.get("NABI_DATA_VOLUME_ID", ""))


def cron_line(schedule: str, lane: str) -> str:
    if not re.fullmatch(r"[0-9A-Za-z*/?,-]+(?: +[0-9A-Za-z*/?,-]+){4}", schedule):
        raise ValueError("Expected a five-field Cron schedule")
    if lane not in SCHEDULES:
        raise ValueError("Unknown Cron job lane")
    command = shlex.join((sys.executable, "-B", str(BOOT), "once", lane))
    return f"{schedule} exec {command}\n"


class Stop:
    def __init__(self, on_request: Callable[[float], None] | None = None) -> None:
        self.requested = False
        self.requested_at: float | None = None
        self.on_request = on_request
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, self.request)

    def request(self, signum, frame) -> None:
        if self.requested_at is None:
            self.requested_at = monotonic()
            self.requested = True
            if self.on_request is not None:
                self.on_request(self.requested_at)

    def deadline(self, seconds: float) -> float:
        started = self.requested_at if self.requested_at is not None else monotonic()
        return started + seconds


def settled(child: subprocess.Popen) -> bool:
    # Retain the owned session leader until all its live members are gone.
    return child.returncode is not None or (not session_alive(child.pid) and child.poll() is not None)


def wait_for_stop_or_child(child: subprocess.Popen, halted: Callable[[], bool]) -> None:
    while not halted() and not settled(child):
        sleep(POLL_SECONDS)


def terminate_leader(child: subprocess.Popen) -> None:
    # Popen.terminate() polls and can reap the leader before session cleanup.
    if child.returncode is None:
        with suppress(ProcessLookupError):
            os.kill(child.pid, signal.SIGTERM)


def wait_until(children: list[subprocess.Popen], deadline: float, *, force: bool = False) -> list[subprocess.Popen]:
    while children := [child for child in children if not settled(child)]:
        if force:
            for child in children:
                signal_session(child.pid, signal.SIGKILL)
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        sleep(min(POLL_SECONDS, remaining))
    return children


def wait_children(children: list[subprocess.Popen], deadline: float) -> list[int]:
    # All children share the cutoff and the small allowance for reaping after SIGKILL.
    forced = wait_until(children, deadline - REAP_SECONDS)
    wait_until(forced, deadline, force=True)
    return [EXIT_TIMEOUT if child in forced or child.returncode is None else child.returncode for child in children]


def run_once(lane: str) -> int:
    stop = Stop()
    volume()
    control = os.environ.get(STOP_FILE_ENV)
    marker = Path(control) if control else None

    def halted() -> bool:
        return stop.requested or (marker is not None and marker.exists())

    if halted():
        return 0
    config = os.environ.get("NABI_OPERATIONS_CONFIG", "/run/nabi/operations.json")
    command = [sys.executable, "-B", "-m", "jobs.operations_runner", "--config", config, lane]
    if marker is None:
        job = subprocess.Popen(command, start_new_session=True)
    else:
        with launch_gate(marker):
            if halted():
                return 0
            job = subprocess.Popen(command, start_new_session=True)
    while not halted() and session_leader_alive(job.pid):
        sleep(POLL_SECONDS)
    if not halted() and settled(job):
        return job.returncode
    coordinated = stop_deadline(marker) if marker is not None else None
    deadline = coordinated if coordinated is not None else stop.deadline(JOB_STOP_SECONDS)
    # Managed runners observe the same deadline and signal their own worker
    # groups. If the leader has exited, notify any surviving members ourselves.
    if job.returncode is None and not session_leader_alive(job.pid):
        signal_session(job.pid, signal.SIGTERM)
    elif coordinated is None:
        terminate_leader(job)
    code, = wait_children([job], deadline)
    if code != 0 and marker is not None:
        marker.with_name("shutdown-timeout" if code == EXIT_TIMEOUT else "shutdown-failed").touch()
    return code


def publish_stop(marker: Path, deadline: float, staging_name: str) -> None:
    staged = marker.with_name(staging_name)
    staged.write_text(str(deadline))
    staged.replace(marker)


def shutdown_status(cleanup: list[int], marker: Path, lane: str) -> int:
    if EXIT_TIMEOUT in cleanup or marker.with_name("shutdown-timeout").exists():
        event, code = "ops_cron_shutdown_incomplete", EXIT_TIMEOUT
    elif any(cleanup) or marker.with_name("shutdown-failed").exists():
        event, code = "ops_cron_shutdown_failed", 1
    else:
        return 0
    print(json.dumps({"event": event, "lane": lane}), file=sys.stderr, flush=True)
    return code


def cron(lane: str) -> int:
    with tempfile.TemporaryDirectory(prefix="nabi-cron-") as control:
        directory = Path(control)
        crontab = directory / "crontab"
        schedule = os.environ.get(f"NABI_CRON_{lane.upper()}_SCHEDULE", SCHEDULES[lane])
        flags = [CRON, "-no-reap", "-json", "-debug", "-passthrough-logs"]
        marker = directory / "stop"

        def announce_shutdown(started: float) -> None:
            publish_stop(marker, started + JOB_STOP_SECONDS, "signal-deadline")

        stop = Stop(announce_shutdown)
        volume()
        crontab.write_text(cron_line(schedule, lane))
        if stop.requested:
            code = EXIT_TIMEOUT if monotonic() >= stop.deadline(CRON_STOP_SECONDS) else 0
            return shutdown_status([code], marker, lane)
        environment = {**os.environ, "TZ": "UTC", STOP_FILE_ENV: str(marker)}
        environment.pop("SENTRY_DSN", None)
        validation = subprocess.Popen([*flags, "-test", str(crontab)], env=environment, start_new_session=True)
        wait_for_stop_or_child(validation, lambda: stop.requested)
        if stop.requested:
            if validation.returncode is None:
                signal_session(validation.pid, signal.SIGTERM)
            code, = wait_children([validation], stop.deadline(CRON_STOP_SECONDS))
            return shutdown_status([0 if code == -signal.SIGTERM else code], marker, lane)
        if validation.returncode != 0:
            raise subprocess.CalledProcessError(validation.returncode, validation.args)
        service = subprocess.Popen([*flags, str(crontab)], env=environment, start_new_session=True)
        boot = None
        cleanup = []
        try:
            PID.write_text(f"{service.pid}\n")
            if not stop.requested:
                boot = subprocess.Popen([sys.executable, "-B", str(BOOT), "once", lane], env=environment,
                                        start_new_session=True)
            while not stop.requested and session_leader_alive(service.pid):
                if boot is not None and settled(boot):
                    boot = None
                sleep(POLL_SECONDS)
        finally:
            deadline = stop.deadline(CRON_STOP_SECONDS)
            # Publish before waiting for an in-flight launch reservation to resolve.
            if not marker.exists():
                publish_stop(marker, deadline - CRON_STOP_SECONDS + JOB_STOP_SECONDS, "deadline")
            terminate_leader(service)
            try:
                with launch_gate(marker, deadline=deadline - REAP_SECONDS):
                    pass
            except LaunchGateTimeout:
                cleanup.append(EXIT_TIMEOUT)
            cleanup.extend(wait_children([service] if boot is None else [service, boot], deadline))
            PID.unlink(missing_ok=True)
        code = shutdown_status(cleanup, marker, lane)
        return code if stop.requested or code == EXIT_TIMEOUT else service.returncode or 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("cron", "once"):
        actions.add_parser(action).add_argument("lane", choices=SCHEDULES)
    actions.add_parser("health")
    actions.add_parser("exec").add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        if args.action == "cron":
            return cron(args.lane)
        if args.action == "once":
            return run_once(args.lane)
        volume()
        if args.action == "health":
            pid = int(PID.read_text())
            if not session_leader_alive(pid):
                raise ValueError("Cron PID is unavailable")
            return 0
        if not args.command:
            raise ValueError("Expected a service command")
        os.execvp(args.command[0], args.command)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # Fixed diagnostics prevent paths or exception context from exposing secrets.
        details = {"event": "ops_entrypoint_failed", "action": args.action, "error_type": type(error).__name__}
        if isinstance(error, VolumeError):
            details["reason"] = str(error)
        print(json.dumps(details), file=sys.stderr, flush=True)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
