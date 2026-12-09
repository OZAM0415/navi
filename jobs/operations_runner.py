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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from analysis.event_catalog import atomic_json
from analysis.search_contract import HASH, fsync_directory
from analysis.source_rights import unique_fields

IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,127}")
PUBLICATION_ID = re.compile(r"[0-9a-f]{64}-(?:[0-9a-f]{32}|[a-z0-9_]{8})")
COUNTS = {
    "already_final", "batches", "blocked_source_rights", "deferred", "delivery_blocked_source_rights", "documents",
    "document_revision_count", "duplicate_count", "embedded", "embedding_queue_count", "input_count",
    "members", "pending", "permanent_error", "quarantine_count", "retryable_error", "topics",
}
RESULT_TAIL_BYTES = 65536
EXIT_TEMPORARY = 75
EXIT_BLOCKED = 78
EXIT_INTERRUPTED = 143
EXIT_TIMEOUT = 124


class LaneBusy(RuntimeError):
    """An automatic or manual invocation still holds this lane."""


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


def _json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    except FileNotFoundError:
        return None
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _synced_json(path: Path, value: dict) -> None:
    # Sync newly created directory entries as well as the final replacement.
    missing = []
    directory = path.parent
    while not directory.exists():
        missing.append(directory)
        directory = directory.parent
    atomic_json(path, value)
    fsync_directory(path.parent)
    for directory in missing:
        fsync_directory(directory.parent)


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


def _terminate(process: subprocess.Popen) -> None:
    for signum in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, signum)
        except ProcessLookupError:
            break
        if signum == signal.SIGTERM:
            until = time.monotonic() + 3
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                continue
            while time.monotonic() < until:
                try:
                    os.killpg(process.pid, 0)
                except ProcessLookupError:
                    return
                time.sleep(0.05)
    process.wait()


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
        emit: Callable[[dict], None] = _emit,
    ) -> None:
        if dataset not in {"mock", "real"} or not IDENTIFIER.fullmatch(lane):
            raise ValueError("Invalid operations dataset or lane")
        self.dataset, self.lane = dataset, lane
        self.root = root / "v1" / dataset / lane
        self.clock = clock
        self.stop = stop or threading.Event()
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

    def _record(self, record: dict, *, attempt: bool = False) -> dict:
        job = self.root / record["job"]
        if attempt:
            if record["attempt_id"] is not None:
                _synced_json(job / "attempts" / (record["attempt_id"] + ".json"), record)
            _synced_json(job / "inputs" / (record["input_ref"] + ".json"), record)
        if record["status"] == "succeeded":
            _synced_json(job / "last-success.json", record)
        _synced_json(job / "latest.json", record)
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

    def _invoke(self, job: Job) -> tuple[int, str, dict | None]:
        deadline = time.monotonic() + job.timeout
        output = bytearray()
        try:
            child = subprocess.Popen(
                job.command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                start_new_session=True, pass_fds=(self._lock.fileno(),),
            )
        except OSError:
            return EXIT_BLOCKED, "cannot_start", None
        try:
            with child.stdout, selectors.DefaultSelector() as reader:
                reader.register(child.stdout, selectors.EVENT_READ)
                while True:
                    if self.stop.is_set() or time.monotonic() >= deadline:
                        _terminate(child)
                        if self.stop.is_set():
                            return EXIT_INTERRUPTED, "signal", None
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
                        try:
                            code = child.wait(timeout=wait)
                        except subprocess.TimeoutExpired:
                            continue
                        return code, "child_exit", _last_object(output) if code == 0 else None
        finally:
            if child.poll() is None:
                _terminate(child)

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
        if before is None and job.probe_existing and job.verify and (adopted := job.verify(None)) is not None:
            return self._record({
                **identity, "attempt": 0, "attempt_id": None, "status": "succeeded", "exit_code": 0,
                "reason": "verified_existing_artifact", "started_at": None, "finished_at": now.isoformat(),
                "retryable": False, "next_attempt_at": None, "receipt": adopted, "metrics": _metrics(adopted),
            }, attempt=True)
        if before in {"succeeded", "running", "interrupted", "failed"}:
            receipt = job.verify(previous.get("receipt")) if job.verify else None
            if before == "succeeded" and (job.verify is None or receipt is not None):
                return self._record({
                    **previous, "status": "skipped", "reason": "verified_completion", "exit_code": 0,
                    "receipt": receipt, "metrics": _metrics(previous.get("metrics"), receipt),
                })
            if before in {"running", "interrupted", "failed"} and receipt is not None:
                return self._record({
                    **previous, "status": "succeeded", "reason": "recovered_artifact", "exit_code": 0,
                    "finished_at": now.isoformat(), "receipt": receipt,
                    "retryable": False, "next_attempt_at": None, "metrics": _metrics(receipt),
                }, attempt=True)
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
        if self.stop.is_set():
            return self.blocked(job.name, job.input_ref, "shutdown", retryable=True)
        if job.preflight and (reason := job.preflight()) is not None:
            return self.blocked(job.name, job.input_ref, reason, retryable=True)

        started = {
            **identity, "attempt": count + 1,
            "attempt_id": uuid4().hex, "status": "running", "started_at": now.isoformat(),
        }
        self._record(started, attempt=True)
        code, reason, returned = self._invoke(job)
        receipt = job.verify(returned) if code == 0 and job.verify else None
        if code == 0 and job.verify and receipt is None:
            code, reason = EXIT_TEMPORARY, "output_unverified"
        finish = self.clock()
        transient = reason in {"signal", "timeout"} or code in job.retry_codes or code < 0
        retry = transient and started["attempt"] < job.attempts and job.replay_interrupted
        next_attempt = finish + timedelta(seconds=job.backoff_seconds * 2 ** (started["attempt"] - 1)) if retry else None
        return self._record({
            **started, "status": "succeeded" if code == 0 else "interrupted" if reason == "signal" else "failed",
            "finished_at": finish.isoformat(), "elapsed_seconds": (finish - now).total_seconds(),
            "exit_code": code, "retryable": retry, "next_attempt_at": next_attempt.isoformat() if next_attempt else None,
            "reason": reason, "receipt": receipt, "metrics": _metrics(returned, receipt),
        }, attempt=True)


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
        with Runner(config.state_root, args.lane, config.dataset, stop=stop) as runner:
            return plan(config, args.lane, runner, args.job)
    except LaneBusy:
        _emit({"status": "skipped", "reason": "lane_busy", "lane": args.lane,
               "dataset": config.dataset, "exit_code": 0})
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
