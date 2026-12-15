"""Synthetic scheduler and worker for the real Cron, once, and Runner chain."""

import os
import signal
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace

from infra.ops import entrypoint


ROOT = Path(os.environ["FIXTURE_ROOT"])
CASE = os.environ["FIXTURE_SHUTDOWN_CASE"]
ROLE = os.environ["FIXTURE_LANE_ROLE"]
SCRIPT = Path(__file__).resolve()


def command(*args):
    return [sys.executable, "-B", str(SCRIPT), *args]


def wait_for_release():
    until = monotonic() + 5
    while not (ROOT / "release").exists() and monotonic() < until:
        sleep(0.02)


def scheduler():
    (ROOT / "scheduler-started").touch()
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    child = subprocess.Popen(command("once", "process", "scheduled")) if ROLE == "scheduled" else None
    if CASE == "scheduler_disappears":
        until = monotonic() + 4
        while not (ROOT / "worker-ready").exists() and monotonic() < until:
            sleep(0.02)
        return 7
    while not stopping:
        sleep(0.02)
    if child is not None:
        child.wait()


def once():
    if ROLE == "scheduled" and "scheduled" not in sys.argv:
        return 0
    spawn = subprocess.Popen

    def start_runner(args, **kwargs):
        assert args[2:4] == ["-m", "jobs.operations_runner"]
        return spawn(command("runner", *args[4:]), **kwargs)

    entrypoint.subprocess.Popen = start_runner
    return entrypoint.run_once("process")


def runner_main():
    from jobs import operations_pipeline, operations_runner

    sys.argv.pop(1)
    (ROOT / "runner-pid").write_text(str(os.getpid()))
    operations_pipeline.load = lambda _: SimpleNamespace(state_root=ROOT / "ledger", dataset="real")

    if CASE == "frozen_after_leader_exit":
        poll = subprocess.Popen.poll

        def stop_after_reaping_leader(process):
            code = poll(process)
            if code is not None and (ROOT / "worker-term").exists():
                (ROOT / "reaped-worker-leader").write_text(str(process.pid))
                os.kill(os.getpid(), signal.SIGSTOP)
            return code

        subprocess.Popen.poll = stop_after_reaping_leader
    elif CASE == "frozen_at_spawn":
        spawn = subprocess.Popen

        def stop_before_parent_tracks_child(*args, **kwargs):
            child = spawn(*args, **kwargs)
            (ROOT / "untracked-worker-leader").write_text(str(child.pid))
            os.kill(os.getpid(), signal.SIGSTOP)
            return child

        subprocess.Popen = stop_before_parent_tracks_child

    def plan(_config, _lane, runner, _only):
        def preflight():
            if CASE == "preflight":
                (ROOT / "worker-ready").touch()
                until = monotonic() + 10
                while not runner._stopping() and monotonic() < until:
                    sleep(0.02)
            return None

        job = operations_runner.Job("fixture", "fixed-input", tuple(command("worker")),
                                    backoff_seconds=0, preflight=preflight)
        if CASE == "reservation":
            original = runner.emit

            def hold_reservation(record):
                original(record)
                if record["status"] == "running":
                    (ROOT / "worker-ready").touch()
                    wait_for_release()

            runner.emit = hold_reservation
        return runner.execute(job)["exit_code"]

    operations_pipeline.plan = plan
    return operations_runner.main()


def worker(role):
    if CASE == "recovery":
        (ROOT / "recovered").touch()
        return 0
    if CASE == "reservation":
        (ROOT / "worker-launched").touch()
        return 0

    child = None
    (ROOT / f"{role}-pid").write_text(str(os.getpid()))

    def stop(*_):
        (ROOT / f"{role}-term").touch()
        if CASE == "frozen_after_leader_exit":
            if role == "worker":
                raise SystemExit(0)
            return
        if CASE == "forced":
            return
        if role == "worker":
            if child is not None:
                child.wait(timeout=2)
            sleep(float(os.environ["FIXTURE_CLEANUP_SECONDS"]))
        (ROOT / f"{role}-cleaned").touch()
        # 143 here is a deliberate abnormal process exit, not -SIGTERM.
        raise SystemExit(143 if CASE == "unexpected" and role == "worker" else 0)

    signal.signal(signal.SIGTERM, stop)
    if role == "worker":
        separate_output = CASE == "completed_leader_with_descendant"
        child = subprocess.Popen(command("descendant"), stdout=subprocess.DEVNULL if separate_output else None)
        for _ in range(100):
            if (ROOT / "descendant-ready").exists():
                break
            sleep(0.02)
    (ROOT / f"{role}-ready").touch()
    if role == "worker" and CASE == "completed_leader_with_descendant":
        (ROOT / "worker-returning").touch()
        return 0
    until = monotonic() + 20
    while monotonic() < until:
        (ROOT / f"{role}-heartbeat").touch()
        sleep(0.02)
    return 70


if __name__ == "__main__":
    entrypoint.volume = lambda: None
    if CASE in {"forced", "frozen_runner", "frozen_at_spawn", "frozen_after_leader_exit"}:
        # Exercise the same shared deadline with a shorter local budget.
        entrypoint.JOB_STOP_SECONDS = 2
        entrypoint.CRON_STOP_SECONDS = 4
    action = sys.argv[1]
    if action == "cron":
        entrypoint.BOOT = SCRIPT
        entrypoint.CRON = str(ROOT / "cron-fixture")
        entrypoint.PID = ROOT / "pid"
        if CASE == "reservation":
            gate = entrypoint.launch_gate

            @contextmanager
            def observe_shutdown_gate(marker, **kwargs):
                (ROOT / "shutdown-gate-reached").touch()
                with gate(marker, **kwargs):
                    yield

            entrypoint.launch_gate = observe_shutdown_gate
        if CASE == "schedule_test":
            request = entrypoint.Stop.request

            def observe_stop(self, *args):
                request(self, *args)
                (ROOT / "stop-observed").touch()

            entrypoint.Stop.request = observe_stop
        raise SystemExit(entrypoint.cron("process"))
    if action == "scheduler":
        if "-test" not in sys.argv:
            raise SystemExit(scheduler())
        elif CASE == "schedule_test":
            (ROOT / "worker-ready").touch()
            wait_for_release()
    elif action == "once":
        raise SystemExit(once())
    elif action == "runner":
        raise SystemExit(runner_main())
    else:
        raise SystemExit(worker(action))
