"""Run the production Spark consumer against a local HTTP stand-in."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from ai.tests.http_peer import TOKEN, peer


def run_job(silver: Path, state: Path, dataset: str, endpoint: str) -> dict:
    transport = ["--dry-run"] if dataset == "real" else ["--endpoint", endpoint]
    result = subprocess.run(
        [sys.executable, "-B", "-m", "jobs.embedding_pending", "--silver-root", str(silver),
         "--state-root", str(state), "--dataset", dataset, *transport],
        env={**os.environ, "NABI_AI_TOKEN": TOKEN}, capture_output=True, text=True,
    )
    if result.returncode:
        print(result.stderr, file=sys.stderr)
        result.check_returncode()
    info = next(line for line in result.stdout.splitlines() if line.startswith("{"))
    return json.loads(info)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mock_silver", type=Path)
    parser.add_argument("real_silver", type=Path)
    parser.add_argument("state", type=Path)
    args = parser.parse_args()

    with peer() as (url, calls):
        real = run_job(args.real_silver, args.state, "real", url)
        assert real["would_embed"] == real["queue_candidates"] == 11 and len(calls) == 0
        mock = run_job(args.mock_silver, args.state, "mock", url)
        assert mock["embedded"] == 5 and len(calls) == 1
        rerun = run_job(args.mock_silver, args.state, "mock", url)
        assert rerun["already_final"] == 5 and len(calls) == 1
        states = [json.loads(path.read_text()) for path in args.state.rglob("*.json")]
        assert len(states) == len({row["embedding_key"] for row in states}) == 5
        assert all(row["inference_mode"] == "mock" and row["dataset"] == "mock" for row in states)
        print(json.dumps({"real": real, "mock": mock, "rerun": rerun, "http_batches": len(calls)}))


if __name__ == "__main__":
    main()
