"""Run foreground NABI jobs and reconcile their durable attempts."""

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import selectors
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from analysis.event_catalog import atomic_json, stage_json
from analysis.search_contract import HASH, fsync_directory
from analysis.source_rights import unique_fields
from jobs.operations_shutdown import (
    STOP_FILE_ENV, LaunchGateTimeout, group_alive, launch_gate, session_alive, signal_group, signal_session, stop_deadline,
)

IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,127}")
PUBLICATION_ID = re.compile(r"[0-9a-f]{64}-(?:[0-9a-f]{32}|[a-z0-9_]{8})")
COUNTS = {
    "already_embedded", "already_failed", "already_final", "batches", "deferred", "documents",
    "document_revision_count", "duplicate_count", "embedded", "embedding_queue_count", "input_count",
    "invalid_silver_item", "legacy_queue_count", "members", "pending", "permanent_error",
    "quarantine_count", "queue_candidates", "retryable_error", "topics",
}
RESULT_TAIL_BYTES = 65536
EXIT_TEMPORARY = 75
EXIT_BLOCKED = 78
EXIT_INTERRUPTED = 143
EXIT_TIMEOUT = 124
JOB_TERMINATION_GRACE = 3
REAP_GRACE = 0.5


class LaneBusy(RuntimeError):
    """An automatic or manual invocation still holds this lane."""


BeforeCommit = Callable[[], str | None]
Verification = tuple[dict | None, BeforeCommit | None]


@dataclass(frozen=True)
class Job:
    name: str
    input_ref: str
    command: tuple[str, ...]
    verify: Callable[[dict | None], dict | None] | None = None
    timeout: float = 1800
    attempts: int = 3
    backoff_seconds: int = 60
    retry_codes: tuple[int, ...] = (EXIT_TEMPORARY,)
    replay_interrupted: bool = True
    preflight: Callable[[], str | None] | None = None
    probe_existing: bool = False
    verify_locked: Callable[[dict | None], AbstractContextManager[Verification]] | None = None


def _verify(job: Job, value: dict | None) -> AbstractContextManager[Verification]:
    if job.verify_locked is not None:
        return job.verify_locked(value)
    return nullcontext((job.verify(value) if job.verify is not None else None, None))


def _json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    except FileNotFoundError:
        return None
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _parent_syncs(path: Path) -> list[Path]:
    directories = [path.parent]
    directory = path.parent
    while not directory.exists():
        directory = directory.parent
        directories.append(directory)
    return directories


def _synced_json(path: Path, value: dict) -> None:
    # Sync newly created directory entries as well as the final replacement.
    directories = _parent_syncs(path)
    atomic_json(path, value)
    for directory in directories:
        fsync_directory(directory)


def _emit(record: dict) -> None:
    # A job can return private artifact references; keep them in the state directory.
    public = {key: value for key, value in record.items() if key != "receipt"}
    print(json.dumps({"event": "operations_job", **public}, sort_keys=True), flush=True)


def _metrics(*reports: dict | None) -> dict:
    metrics = {}
    for report in reports:
        if report is None:
            continue
        metrics.update({key: value for key, value in report.items()
                        if key in COUNTS and type(value) is int and value >= 0})
        for key, pattern in (("generation", HASH), ("publication", PUBLICATION_ID)):
            value = report.get(key)
            if isinstance(value, str) and pattern.fullmatch(value):
                metrics[key] = value
    return metrics


def _worker_exit(process: subprocess.Popen, session: int) -> int | None:
    if session == process.pid:
        # A standalone worker holds the session ID until it is reaped.
        if process.returncode is not None:
            return process.returncode
        return None if session_alive(session) else process.poll()
    code = process.poll()
    return None if code is not None and group_alive(session, process.pid) else code


def _signal_worker(process: subprocess.Popen, session: int, signum: int) -> None:
    if session == process.pid:
        if process.returncode is None:
            signal_session(session, signum)
    else:
        signal_group(session, process.pid, signum)


def _terminate(process: subprocess.Popen, session: int, deadline: float | None = None) -> tuple[int, bool]:
    # Reserve time for the runner to reap its child and commit the attempt record
    # before the once wrapper must terminate the runner itself.
    until = deadline - 2 * REAP_GRACE if deadline is not None else time.monotonic() + JOB_TERMINATION_GRACE
    _signal_worker(process, session, signal.SIGTERM)
    while True:
        code = _worker_exit(process, session)
        if code is not None:
            return code, False
        remaining = until - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.05, remaining))
    reap_until = time.monotonic() + REAP_GRACE
    if deadline is not None:
        reap_until = min(reap_until, deadline - REAP_GRACE)
    while True:
        _signal_worker(process, session, signal.SIGKILL)
        code = _worker_exit(process, session)
        if code is not None:
            return code, True
        remaining = reap_until - time.monotonic()
        if remaining <= 0:
            return EXIT_TIMEOUT, True
        time.sleep(min(0.025, remaining))


def _last_object(output: bytearray) -> dict | None:
    for line in reversed(output.splitlines()):
        try:
            value = json.loads(line, object_pairs_hook=unique_fields)
        except (ValueError, UnicodeError):
            continue
        if isinstance(value, dict):
            return value
    return None


class Runner:
    def __init__(
        self,
        root: Path,
        lane: str,
        dataset: str,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        stop: threading.Event | None = None,
        stop_file: Path | None = None,
        emit: Callable[[dict], None] = _emit,
    ) -> None:
        if dataset not in {"mock", "real"} or not IDENTIFIER.fullmatch(lane):
            raise ValueError("Invalid operations dataset or lane")
        self.dataset, self.lane = dataset, lane
        self.root = root / "v1" / dataset / lane
        self.clock = clock
        self.stop = stop or threading.Event()
        self.stop_file = stop_file
        self.shutdown_failure: int | None = None
        self.graceful_shutdown = False
        self.emit = emit
        self._lock = None

    def __enter__(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle = (self.root / ".lane.lock").open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            raise LaneBusy(self.lane) from None
        except OSError:
            handle.close()
            raise
        self._lock = handle
        return self

    def __exit__(self, *_):
        # Closing instead of explicit LOCK_UN also covers an orphaned foreground child.
        self._lock.close()
        self._lock = None

    def _identity(self, name: str, input_ref: str) -> dict:
        if not all(IDENTIFIER.fullmatch(value) for value in (name, input_ref)):
            raise ValueError("Invalid operations job or input reference")
        material = "\x00".join((self.dataset, self.lane, name, input_ref))
        return {
            "dataset": self.dataset, "lane": self.lane, "job": name, "input_ref": input_ref,
            "run_id": hashlib.sha256(material.encode()).hexdigest(),
        }

    def _record(self, record: dict, *, attempt: bool = False, check_before_commit: BeforeCommit | None = None) -> dict:
        job = self.root / record["job"]
        paths = []
        if attempt:
            if record["attempt_id"] is not None:
                paths.append(job / "attempts" / (record["attempt_id"] + ".json"))
            paths.append(job / "inputs" / (record["input_ref"] + ".json"))
        if record["status"] == "succeeded":
            paths.append(job / "last-success.json")
        paths.append(job / "latest.json")
        if check_before_commit is None:
            for path in paths:
                _synced_json(path, record)
        else:
            with ExitStack() as staging:
                prepared = []
                for path in paths:
                    directories = _parent_syncs(path)
                    staged = staging.enter_context(stage_json(path, record))
                    prepared.append((staged, path, directories))
                reason = check_before_commit()
                if reason is None:
                    # The first rename commits the guarded result. Remaining files
                    # mirror it under the same locks after all staging IO.
                    for staged, path, directories in prepared:
                        os.replace(staged, path)
                        for directory in directories:
                            fsync_directory(directory)
            if reason is not None:
                return self.blocked(record["job"], record["input_ref"], reason)
        self.emit(record)
        return record

    def status(self) -> list[dict]:
        summary = []
        for path in sorted(self.root.glob("*/latest.json")):
            record = _json(path)
            success = _json(path.with_name("last-success.json"))
            if record is not None:
                summary.append({
                    **{key: value for key, value in record.items() if key != "receipt"},
                    "last_success_at": success["finished_at"] if success else None,
                })
        return summary

    def completed_receipt(self, name: str, input_ref: str) -> dict | None:
        """Find the prior result for the exact input so a dependent job can verify its artifacts."""
        identity = self._identity(name, input_ref)
        try:
            record = _json(self.root / name / "inputs" / (input_ref + ".json"))
        except (OSError, ValueError):
            return None
        if (record and record.get("status") == "succeeded" and record.get("exit_code") == 0
                and all(record.get(field) == value for field, value in identity.items())
                and isinstance(record.get("receipt"), dict)):
            return record["receipt"]
        return None

    def skipped(self, name: str, input_ref: str, reason: str) -> dict:
        if self._lock is None or not IDENTIFIER.fullmatch(reason):
            raise ValueError("Expected a held operations lane and a skip reason")
        return self._record({
            **self._identity(name, input_ref), "status": "skipped", "reason": reason,
            "retryable": False, "finished_at": self.clock().isoformat(), "exit_code": 0,
        })

    def blocked(self, name: str, input_ref: str, reason: str, *, retryable: bool = False) -> dict:
        if self._lock is None:
            raise RuntimeError("An operations lane must be held before recording a block")
        if not IDENTIFIER.fullmatch(reason):
            raise ValueError("Invalid operations block reason")
        return self._record({
            **self._identity(name, input_ref), "status": "blocked", "reason": reason,
            "retryable": retryable, "finished_at": self.clock().isoformat(),
            "exit_code": EXIT_TEMPORARY if retryable else EXIT_BLOCKED,
        })

    def _stopping(self) -> bool:
        return self.stop.is_set() or (self.stop_file is not None and self.stop_file.exists())

    def _cancel_reservation(self, started: dict, path: Path, previous: dict | None) -> None:
        if previous is None:
            path.unlink()
            fsync_directory(path.parent)
        else:
            _synced_json(path, previous)
        unused = path.parent.parent / "attempts" / (started["attempt_id"] + ".json")
        unused.unlink()
        fsync_directory(unused.parent)

    def _invoke(self, job: Job, started: dict) -> tuple[int, str, dict | None]:
        deadline = time.monotonic() + job.timeout
        output = bytearray()
        gate = launch_gate(self.stop_file) if self.stop_file is not None else nullcontext()
        managed = self.stop_file is not None
        try:
            with gate:
                if self._stopping():
                    return EXIT_TEMPORARY, "shutdown", None
                path = self.root / job.name / "inputs" / (job.input_ref + ".json")
                previous = _json(path)
                self._record(started, attempt=True)
                if self._stopping():
                    self._cancel_reservation(started, path, previous)
                    return EXIT_TEMPORARY, "shutdown", None
                try:
                    child = subprocess.Popen(
                        job.command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        start_new_session=not managed, process_group=0 if managed else None,
                        pass_fds=(self._lock.fileno(),),
                    )
                except OSError:
                    return EXIT_BLOCKED, "cannot_start", None
        except LaunchGateTimeout:
            return EXIT_TEMPORARY, "shutdown" if self._stopping() else "launch_gate_busy", None
        session = os.getsid(0) if managed else child.pid
        cleaned = False
        try:
            with child.stdout, selectors.DefaultSelector() as reader:
                reader.register(child.stdout, selectors.EVENT_READ)
                while True:
                    stopping = self._stopping()
                    if stopping or time.monotonic() >= deadline:
                        coordinated = stop_deadline(self.stop_file) if stopping and self.stop_file is not None else None
                        code, forced = _terminate(child, session, coordinated)
                        cleaned = True
                        if stopping:
                            if forced:
                                return EXIT_TIMEOUT, "shutdown_timeout", None
                            if code in (0, -signal.SIGTERM):
                                return EXIT_INTERRUPTED, "signal", None
                            return code, "shutdown_child_exit", None
                        return EXIT_TIMEOUT, "timeout", None
                    wait = min(max(0, deadline - time.monotonic()), 0.2)
                    if reader.get_map():
                        if reader.select(wait):
                            part = os.read(child.stdout.fileno(), 8192)
                            if not part:
                                reader.unregister(child.stdout)
                            else:
                                output.extend(part)
                                del output[:-RESULT_TAIL_BYTES]
                    else:
                        code = _worker_exit(child, session)
                        if code is None:
                            time.sleep(wait)
                            continue
                        if self._stopping():
                            continue
                        return code, "child_exit", _last_object(output) if code == 0 else None
        finally:
            if not cleaned and _worker_exit(child, session) is None:
                _terminate(child, session)

    def execute(self, job: Job) -> dict:
        if self._lock is None:
            raise RuntimeError("An operations lane must be held before running a job")
        if (not job.command or job.attempts < 1 or not math.isfinite(job.timeout)
                or job.timeout <= 0 or job.backoff_seconds < 0):
            raise ValueError("Invalid operations job policy")
        identity = self._identity(job.name, job.input_ref)
        path = self.root / job.name / "inputs" / (job.input_ref + ".json")
        previous = _json(path) or {}
        count = previous.get("attempt", 0)
        before = previous.get("status")
        now = self.clock()
        verifies = job.verify is not None or job.verify_locked is not None
        if before is None and job.probe_existing and verifies:
            with _verify(job, None) as (adopted, check):
                if adopted is not None:
                    return self._record({
                        **identity, "attempt": 0, "attempt_id": None, "status": "succeeded", "exit_code": 0,
                        "reason": "verified_existing_artifact", "started_at": None, "finished_at": now.isoformat(),
                        "retryable": False, "next_attempt_at": None, "receipt": adopted, "metrics": _metrics(adopted),
                    }, attempt=True, check_before_commit=check)
        if before in {"succeeded", "running", "interrupted", "failed"}:
            with _verify(job, previous.get("receipt")) as (receipt, check):
                if before == "succeeded" and (not verifies or receipt is not None):
                    return self._record({
                        **previous, "status": "skipped", "reason": "verified_completion", "exit_code": 0,
                        "receipt": receipt, "metrics": _metrics(previous.get("metrics"), receipt),
                    }, check_before_commit=check)
                if before in {"running", "interrupted", "failed"} and receipt is not None:
                    return self._record({
                        **previous, "status": "succeeded", "reason": "recovered_artifact", "exit_code": 0,
                        "finished_at": now.isoformat(), "receipt": receipt,
                        "retryable": False, "next_attempt_at": None, "metrics": _metrics(receipt),
                    }, attempt=True, check_before_commit=check)
        if before in {"running", "interrupted"} and not job.replay_interrupted:
            return self._record({
                **previous, "status": "blocked", "reason": "ambiguous_attempt",
                "finished_at": now.isoformat(), "exit_code": EXIT_BLOCKED, "retryable": False,
            })
        if before == "failed" and not previous.get("retryable") and previous.get("reason") != "output_unverified":
            reason = "attempts_exhausted" if count >= job.attempts else "terminal_failure"
            return self._record({**previous, "status": "blocked", "reason": reason, "exit_code": EXIT_BLOCKED})
        if count >= job.attempts:
            return self._record({**previous, "status": "blocked", "reason": "attempts_exhausted",
                                 "exit_code": EXIT_BLOCKED, "finished_at": now.isoformat(), "retryable": False,
                                 "next_attempt_at": None})
        retry_at = previous.get("next_attempt_at")
        if retry_at and now < datetime.fromisoformat(retry_at):
            return self._record({
                **previous, "status": "blocked", "reason": "backoff", "exit_code": EXIT_TEMPORARY,
            })
        if self._stopping():
            self.graceful_shutdown = True
            return self.blocked(job.name, job.input_ref, "shutdown", retryable=True)
        if job.preflight and (reason := job.preflight()) is not None:
            if self._stopping():
                self.graceful_shutdown = True
                reason = "shutdown"
            return self.blocked(job.name, job.input_ref, reason, retryable=True)

        started = {
            **identity, "attempt": count + 1,
            "attempt_id": uuid4().hex, "status": "running", "started_at": now.isoformat(),
        }
        code, reason, returned = self._invoke(job, started)
        if reason in {"shutdown", "launch_gate_busy"}:
            self.graceful_shutdown |= reason == "shutdown"
            return self.blocked(job.name, job.input_ref, reason, retryable=True)
        if reason == "signal":
            self.graceful_shutdown = True
        elif reason == "shutdown_timeout" or (reason == "shutdown_child_exit" and self.shutdown_failure is None):
            self.shutdown_failure = code
        verification = _verify(job, returned) if code == 0 else nullcontext((None, None))
        with verification as (receipt, check):
            if code == 0 and verifies and receipt is None:
                code, reason = EXIT_TEMPORARY, "output_unverified"
            finish = self.clock()
            interrupted = reason in {"signal", "shutdown_timeout"}
            transient = interrupted or reason == "timeout" or code in job.retry_codes or code < 0
            retry = transient and started["attempt"] < job.attempts and job.replay_interrupted
            next_attempt = finish + timedelta(seconds=job.backoff_seconds * 2 ** (started["attempt"] - 1)) if retry else None
            return self._record({
                **started, "status": "succeeded" if code == 0 else "interrupted" if interrupted else "failed",
                "finished_at": finish.isoformat(), "elapsed_seconds": (finish - now).total_seconds(),
                "exit_code": code, "retryable": retry, "next_attempt_at": next_attempt.isoformat() if next_attempt else None,
                "reason": reason, "receipt": receipt, "metrics": _metrics(returned, receipt),
            }, attempt=True, check_before_commit=check)


def main() -> int:
    """Cron and manual invocations share the fixed NABI execution lanes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("lane", choices=("collect", "process", "index", "status"))
    parser.add_argument("--job")
    args = parser.parse_args()

    from jobs.operations_pipeline import load, plan

    stop = threading.Event()

    def interrupt(*_):
        stop.set()

    try:
        config = load(args.config)
    except (OSError, ValueError, KeyError, TypeError) as error:
        _emit({"status": "blocked", "reason": "invalid_config", "lane": args.lane,
               "error_type": type(error).__name__, "exit_code": EXIT_BLOCKED})
        return EXIT_BLOCKED
    if args.lane == "status":
        if args.job:
            parser.error("--job is only valid when executing a lane")
        for lane in ("collect", "process", "index"):
            for record in Runner(config.state_root, lane, config.dataset).status():
                _emit(record)
        return 0
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    try:
        control = os.environ.get(STOP_FILE_ENV)
        with Runner(config.state_root, args.lane, config.dataset, stop=stop,
                    stop_file=Path(control) if control else None) as runner:
            code = plan(config, args.lane, runner, args.job)
            if runner.shutdown_failure is not None:
                return runner.shutdown_failure
            # A cron-managed runner acknowledges verified cleanup to its parent.
            # Its interrupted job still records 143 in the ledger.
            if control and runner.graceful_shutdown and code in (0, EXIT_TEMPORARY, EXIT_INTERRUPTED):
                return 0
            return code
    except LaneBusy:
        _emit({"status": "skipped", "reason": "lane_busy", "lane": args.lane,
               "dataset": config.dataset, "exit_code": 0})
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
