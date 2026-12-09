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
from pathlib import Path
from time import monotonic

from jobs.operations_shutdown import STOP_FILE_ENV, LaunchGateTimeout, launch_gate, stop_deadline, stop_worker_group

DATA = Path("/nabi/data")
MOUNTINFO = Path("/proc/self/mountinfo")
CRON = "/usr/local/bin/supercronic"
PID = Path("/tmp/nabi-cron.pid")
BOOT = Path(__file__).resolve()
SCHEDULES = {"collect": "*/30 * * * *", "process": "*/10 * * * *", "index": "*/10 * * * *"}
JOB_STOP_SECONDS = 24
CRON_STOP_SECONDS = 30
EXIT_TIMEOUT = 124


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


def wait_child(child: subprocess.Popen, *, seconds: float, on_timeout: Callable[[], None] | None = None) -> int:
    try:
        return child.wait(timeout=max(0, seconds))
    except subprocess.TimeoutExpired:
        if on_timeout is not None:
            on_timeout()
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            child.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        return EXIT_TIMEOUT


def run_once(lane: str) -> int:
    volume()
    stop = Stop()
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
    while job.poll() is None and not halted():
        try:
            job.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
    if not halted():
        return job.returncode
    deadline = stop_deadline(marker) if marker is not None else None
    # Managed runners observe the same deadline and signal their own worker
    # groups. Sending a second signal here can interrupt a runner already exiting.
    if deadline is None and job.poll() is None:
        job.terminate()
    code = wait_child(
        job, seconds=deadline - monotonic() if deadline is not None else JOB_STOP_SECONDS,
        on_timeout=(lambda: stop_worker_group(marker, job.pid)) if marker is not None else None,
    )
    if code != 0 and marker is not None:
        marker.with_name("shutdown-timeout" if code == EXIT_TIMEOUT else "shutdown-failed").touch()
    return code


def publish_stop(marker: Path, deadline: float, staging_name: str) -> None:
    staged = marker.with_name(staging_name)
    staged.write_text(str(deadline))
    staged.replace(marker)


def cron(lane: str) -> int:
    volume()
    with tempfile.TemporaryDirectory(prefix="nabi-cron-") as control:
        directory = Path(control)
        crontab = directory / "crontab"
        schedule = os.environ.get(f"NABI_CRON_{lane.upper()}_SCHEDULE", SCHEDULES[lane])
        crontab.write_text(cron_line(schedule, lane))
        flags = [CRON, "-no-reap", "-json", "-debug", "-passthrough-logs"]
        marker = directory / "stop"

        def announce_shutdown(started: float) -> None:
            publish_stop(marker, started + JOB_STOP_SECONDS, "signal-deadline")

        stop = Stop(announce_shutdown)
        environment = {**os.environ, "TZ": "UTC", STOP_FILE_ENV: str(marker)}
        environment.pop("SENTRY_DSN", None)
        subprocess.run([*flags, "-test", str(crontab)], env=environment, check=True)
        if stop.requested:
            return 0
        service = subprocess.Popen([*flags, str(crontab)], env=environment, start_new_session=True)
        boot = None
        cleanup = []
        try:
            PID.write_text(f"{service.pid}\n")
            if not stop.requested:
                boot = subprocess.Popen([sys.executable, "-B", str(BOOT), "once", lane], env=environment,
                                        start_new_session=True)
            while service.poll() is None and not stop.requested:
                if boot is not None and boot.poll() is not None:
                    boot = None
                try:
                    service.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            started = stop.requested_at if stop.requested_at is not None else monotonic()
            deadline = started + CRON_STOP_SECONDS
            # Publish before waiting for an in-flight launch reservation to resolve.
            if not marker.exists():
                publish_stop(marker, started + JOB_STOP_SECONDS, "deadline")
            try:
                with launch_gate(marker):
                    pass
            except LaunchGateTimeout:
                cleanup.append(EXIT_TIMEOUT)
            if service.poll() is None:
                service.terminate()
            cleanup.append(wait_child(service, seconds=deadline - monotonic()))
            if boot is not None:
                cleanup.append(wait_child(boot, seconds=deadline - monotonic()))
            PID.unlink(missing_ok=True)
        if EXIT_TIMEOUT in cleanup or marker.with_name("shutdown-timeout").exists():
            print(json.dumps({"event": "ops_cron_shutdown_incomplete", "lane": lane}), file=sys.stderr, flush=True)
            return EXIT_TIMEOUT
        if stop.requested:
            if any(cleanup) or marker.with_name("shutdown-failed").exists():
                print(json.dumps({"event": "ops_cron_shutdown_failed", "lane": lane}), file=sys.stderr, flush=True)
                return 1
            return 0
        return service.returncode or 1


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
            if pid <= 1:
                raise ValueError("Cron PID is unavailable")
            os.kill(pid, 0)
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
