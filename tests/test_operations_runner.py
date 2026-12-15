"""Exercise local foreground processes and persisted agreement across runs."""

import json
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from jobs.operations_runner import Job, LaneBusy, Runner


def write_file(path: Path, content: str):
    return (
        sys.executable, "-B", "-c",
        "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])",
        str(path), content,
    )


def test_success_requires_artifact_and_repairs_missing_output(tmp_path):
    output = tmp_path / "output"

    def verify(_):
        if output.is_file() and output.read_text() == "exact":
            return {"documents": 1}
        return None

    job = Job("silver", "fixed-input", write_file(output, "exact"), verify=verify)
    with Runner(tmp_path / "runs", "process", "real") as runner:
        first = runner.execute(job)
        assert first["status"] == "succeeded"
        assert first["receipt"] == {"documents": 1}
    with Runner(tmp_path / "runs", "process", "real") as runner:
        assert runner.execute(job)["status"] == "skipped"
        output.unlink()
        repaired = runner.execute(job)
        assert repaired["status"] == "succeeded"
        assert repaired["run_id"] == first["run_id"]
        assert repaired["attempt_id"] != first["attempt_id"]
    assert output.read_text() == "exact"


def test_lane_lock_blocks_other_session_and_releases_on_exit(tmp_path):
    with Runner(tmp_path, "process", "real"):
        with pytest.raises(LaneBusy):
            with Runner(tmp_path, "process", "real"):
                pytest.fail("A second analysis writer acquired the same lane")
        with Runner(tmp_path, "collect", "real"):
            pass
    with Runner(tmp_path, "process", "real"):
        pass


def test_preflight_only_gates_a_new_attempt_and_does_not_consume_attempt(tmp_path):
    output = tmp_path / "result"
    ready = False

    def preflight():
        return None if ready else "spark_active_application"

    def verify(_):
        return {"documents": 1} if output.is_file() else None

    job = Job("gold", "input", write_file(output, "complete"), verify=verify, preflight=preflight)
    with Runner(tmp_path / "runs", "process", "real") as runner:
        first = runner.execute(job)
        assert first["reason"] == "spark_active_application" and first["exit_code"] == 75
        assert "attempt_id" not in first and not output.exists()
        ready = True
        completed = runner.execute(job)
        assert completed["status"] == "succeeded" and completed["attempt"] == 1
        ready = False
        assert runner.execute(job)["status"] == "skipped"


def test_shutdown_during_preflight_does_not_start_or_consume_an_attempt(tmp_path, monkeypatch):
    stop = threading.Event()

    def preflight():
        stop.set()
        return None

    def no_child(*_args, **_kwargs):
        pytest.fail("An attempt launched after shutdown during preflight")

    monkeypatch.setattr(subprocess, "Popen", no_child)
    job = Job("gold", "input", (sys.executable, "-B", "-c", "pass"), preflight=preflight)
    with Runner(tmp_path, "process", "real", stop=stop) as runner:
        outcome = runner.execute(job)
        assert outcome["reason"] == "shutdown"
        assert not list(runner.root.glob("gold/attempts/*"))
        assert not list(runner.root.glob("gold/inputs/*"))


@pytest.mark.parametrize("with_previous_attempt", [False, True])
def test_shutdown_during_attempt_reservation_restores_previous_attempt(tmp_path, monkeypatch, with_previous_attempt):
    stop = threading.Event()

    def stop_at_reservation(record):
        if record["status"] == "running":
            stop.set()

    def no_child(*_args, **_kwargs):
        pytest.fail("A job launched after shutdown interrupted its attempt reservation")

    job = Job("gold", "input", (sys.executable, "-B", "-c", "raise SystemExit(75)"), backoff_seconds=0)
    if with_previous_attempt:
        with Runner(tmp_path, "process", "real") as runner:
            assert runner.execute(job)["attempt"] == 1

    monkeypatch.setattr(subprocess, "Popen", no_child)
    with Runner(tmp_path, "process", "real", stop=stop, emit=stop_at_reservation) as runner:
        stored = runner.root / "gold"
        before = {path: path.read_bytes() for folder in ("inputs", "attempts")
                  for path in (stored / folder).glob("*.json")}
        assert runner.execute(job)["reason"] == "shutdown"
        assert {path: path.read_bytes() for folder in ("inputs", "attempts")
                for path in (stored / folder).glob("*.json")} == before


def test_preexisting_verified_output_neither_starts_child_nor_checks_spark(tmp_path):
    output = tmp_path / "child-launch"
    command = write_file(output, "Unexpected launch")

    def preflight():
        pytest.fail("A verified existing artifact does not need Spark")

    job = Job("silver", "input", command, verify=lambda _: {"documents": 1},
              preflight=preflight, probe_existing=True)
    with Runner(tmp_path, "process", "real") as runner:
        receipt = runner.execute(job)
        assert receipt["status"] == "succeeded" and receipt["attempt"] == 0
        assert receipt["attempt_id"] is None and not output.exists()
        assert runner.execute(job)["status"] == "skipped"


def test_transient_exit_retries_with_bound_and_backoff(tmp_path):
    now = datetime(2026, 12, 10, tzinfo=UTC)
    failing = (sys.executable, "-B", "-c", "raise SystemExit(75)")
    job = Job("embed", "fixed-input", failing, attempts=2, backoff_seconds=2)

    with Runner(tmp_path, "process", "real", clock=lambda: now) as runner:
        first = runner.execute(job)
        assert first["reason"] == "child_exit"
        assert first["retryable"]
        assert runner.execute(job)["reason"] == "backoff"
        now = now + timedelta(seconds=2)
        second = runner.execute(job)
        assert second["attempt"] == 2
        assert not second["retryable"]
        assert runner.execute(job)["reason"] == "attempts_exhausted"


def test_unknown_exit_is_not_retried_and_removes_private_output(tmp_path, capsys):
    program = "print({0!r}); raise SystemExit(22)".format(json.dumps({"token": "never-publish"}))
    job = Job("embed", "input", (sys.executable, "-B", "-c", program))
    with Runner(tmp_path, "process", "real") as runner:
        assert runner.execute(job)["retryable"] is False
        assert runner.execute(job)["reason"] == "terminal_failure"
    assert "never-publish" not in capsys.readouterr().out
    assert all("never-publish" not in path.read_text() for path in tmp_path.rglob("*.json"))


def test_noisy_child_finish_receipt_is_read_without_persisting_stdout(tmp_path, capsys):
    secret = "private-test-title"
    program = f"print({secret!r} * 15000); print('{{\"documents\": 2}}')"

    def verify(result):
        return {"documents": 2} if result and result.get("documents") == 2 else None

    job = Job("embed", "input", (sys.executable, "-B", "-c", program), verify=verify, timeout=2)
    with Runner(tmp_path, "process", "real") as runner:
        result = runner.execute(job)
        assert result["receipt"] == {"documents": 2}
        assert result["status"] == "succeeded"
    assert secret not in capsys.readouterr().out
    assert not any(secret in path.read_text() for path in tmp_path.rglob("*.json"))


def test_status_lists_safe_counts_and_exact_artifact_references(tmp_path, capsys):
    generation = "a" * 64
    publication = generation + "-" + "b" * 32
    report = json.dumps({
        "generation": generation, "publication": publication,
        "documents": 2, "pending": "private-test-title", "internal": "/private/artifact",
    })
    command = (sys.executable, "-B", "-c", f"print({report!r})")
    with Runner(tmp_path, "process", "real") as runner:
        runner.execute(Job("serving", "input", command))
        public = runner.status()[0]
    assert public["metrics"] == {"generation": generation, "publication": publication, "documents": 2}
    assert "private-test-title" not in capsys.readouterr().out

def test_abrupt_parent_exit_retains_lock_until_foreground_child_leaves(tmp_path):
    program = """
import os
import pathlib
import sys
from jobs.operations_runner import Job, Runner
root = pathlib.Path(sys.argv[1])
command = (sys.executable, "-B", "-c", '''
import pathlib, sys, time
root = pathlib.Path(sys.argv[1])
(root / "child-started").touch()
until = time.monotonic() + 8
while not (root / "release").exists() and time.monotonic() < until:
    time.sleep(0.01)
''', str(root))
with Runner(root, "process", "real") as runner:
    runner.execute(Job("silver", "key", command))
"""
    child = subprocess.Popen(
        [sys.executable, "-B", "-c", program, str(tmp_path)],
        cwd=Path(__file__).resolve().parents[1], stdout=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 3
        while not (tmp_path / "child-started").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert (tmp_path / "child-started").exists()
        child.kill()
        child.wait(timeout=2)
        with pytest.raises(LaneBusy):
            with Runner(tmp_path, "process", "real"):
                pytest.fail("Lane became free while foreground job still held it")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=2)
        (tmp_path / "release").touch()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            with Runner(tmp_path, "process", "real"):
                return
        except LaneBusy:
            time.sleep(0.01)
    pytest.fail("The exited foreground job did not release the inherited lock")


def test_timeout_kills_group_and_leaves_retry_record(tmp_path):
    output = tmp_path / "must-not-write"
    command = (
        sys.executable, "-B", "-c",
        "import pathlib, sys, time; time.sleep(2); pathlib.Path(sys.argv[1]).touch()",
        str(output),
    )
    job = Job("gold", "fixed-input", command, timeout=0.2)
    with Runner(tmp_path / "runs", "process", "real") as runner:
        failed = runner.execute(job)
        assert failed["reason"] == "timeout"
        assert failed["retryable"]
        assert failed["exit_code"] == 124
    assert not output.exists()


def test_graceful_stop_interrupts_foreground_and_records_retry(tmp_path):
    stop = threading.Event()
    timer = threading.Timer(0.2, stop.set)
    timer.start()
    try:
        command = (sys.executable, "-B", "-c", "import time; time.sleep(20)")
        job = Job("gold", "input", command)
        with Runner(tmp_path / "runs", "process", "real", stop=stop) as runner:
            result = runner.execute(job)
            assert result["status"] == "interrupted"
            assert result["exit_code"] == 143 and result["retryable"]
    finally:
        timer.cancel()


@pytest.mark.parametrize("external", (False, True))
def test_interrupted_attempt_is_reconciled_before_rerunning(tmp_path, external):
    write = tmp_path / "called"
    runs = tmp_path / "runs"
    job = Job("silver", "input", write_file(write, "first"), replay_interrupted=not external)

    def interrupted(record):
        # Model abrupt SIGKILL after the start record was synced.
        if record["status"] == "running":
            raise KeyboardInterrupt

    with Runner(runs, "process", "real", emit=interrupted) as runner:
        with pytest.raises(KeyboardInterrupt):
            runner.execute(job)
    assert not write.exists()
    with Runner(runs, "process", "real") as runner:
        result = runner.execute(job)
        assert result["attempt"] == (1 if external else 2)
        if external:
            assert result["reason"] == "ambiguous_attempt" and not write.exists()
        else:
            assert result["status"] == "succeeded" and write.read_text() == "first"


def test_interrupted_after_publish_reuses_verified_receipt_without_new_process(tmp_path):
    output = tmp_path / "published"
    observed = lambda _: {"generation": "a" * 64} if output.is_file() else None
    command = write_file(output, "complete")
    job = Job("safe-external", "logical-scope", command, verify=observed, replay_interrupted=False)

    def interrupted(record):
        if record["status"] == "running":
            output.touch()
            raise KeyboardInterrupt

    with Runner(tmp_path / "runs", "collect", "real", emit=interrupted) as runner:
        with pytest.raises(KeyboardInterrupt):
            runner.execute(job)
    with Runner(tmp_path / "runs", "collect", "real") as runner:
        restored = runner.execute(job)
        assert restored["status"] == "succeeded"
        assert restored["reason"] == "recovered_artifact"
    assert output.read_text() == ""


def test_child_reporting_error_after_publish_is_reconciled_next_tick(tmp_path):
    output = tmp_path / "published"
    program = "import pathlib, sys; pathlib.Path(sys.argv[1]).touch(); raise SystemExit(1)"
    command = (sys.executable, "-B", "-c", program, str(output))
    verify = lambda _: {"generation": "a" * 64} if output.is_file() else None
    job = Job("publish", "logical", command, verify=verify)
    with Runner(tmp_path / "runs", "process", "real") as runner:
        assert runner.execute(job)["status"] == "failed"
    with Runner(tmp_path / "runs", "process", "real") as runner:
        outcome = runner.execute(job)
        assert outcome["status"] == "succeeded" and outcome["reason"] == "recovered_artifact"
        assert outcome["attempt"] == 1
