#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
export NABI_DATA_UID="$(id -u)" NABI_DATA_GID="$(id -g)"
collector_python="${NABI_COLLECTOR_PYTHON:-python3}"
export NABI_SPARK_DATA_DIR="${NABI_SPARK_DATA_DIR:-$PWD/.data/spark-standalone}"
mkdir -p "$NABI_SPARK_DATA_DIR"
export NABI_SPARK_DATA_DIR="$(cd -- "$NABI_SPARK_DATA_DIR" && pwd -P)"
run_dir="$(mktemp -d "$NABI_SPARK_DATA_DIR/verify.XXXXXX")"
container_run_dir="/nabi/data/${run_dir##*/}"
compose=(docker compose -f infra/spark/compose.yaml)

publish() {
    PYTHONPATH="$PWD/collectors" "$collector_python" -B -m nabi_collector \
        --source mock --collection-id "$1" --data-dir "$run_dir"
}

submit() {
    local label="$1" mode="$2" input_rows="$3" batches="$4"
    local log="$run_dir/$label.log"
    if ! "${compose[@]}" exec -T spark-driver spark-submit \
        --properties-file /opt/nabi/spark-defaults.conf /opt/nabi/standalone_smoke.py \
        "$mode" --data-root "$container_run_dir" >"$log" 2>&1; then
        tail -n 80 "$log" >&2
        return 1
    fi
    "$collector_python" -B - "$log" "$mode" "$input_rows" "$batches" <<'PY'
import json
import sys
from pathlib import Path

log, mode, input_rows, batches = sys.argv[1:]
summary = next(json.loads(line) for line in Path(log).read_text().splitlines() if line.startswith("{"))
expected = [{"source": "mock", "collection_id": "spark-smoke-first", "count": 2}]
if batches == "2":
    expected.append({"source": "mock", "collection_id": "spark-smoke-second", "count": 2})
assert summary["mode"] == mode and summary["collections"] == expected, summary
assert summary["spark_version"] == "4.1.4" and summary["driver_python"] == "3.12.16", summary
if mode == "stream":
    assert summary["input_rows"] == int(input_rows), summary
print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
PY
}

printf 'Verification artifacts: %s\n' "$run_dir"
"${compose[@]}" up -d --no-build --wait --wait-timeout 60
publish spark-smoke-first
submit batch batch 0 1
submit first-stream stream 2 1

publish spark-smoke-second
"${compose[@]}" restart
"${compose[@]}" up -d --no-build --wait --wait-timeout 60
submit resumed-stream stream 2 2
submit repeat-stream stream 0 2

test -f "$run_dir/checkpoints/bronze-smoke/commits/1"
"${compose[@]}" ps
ui_address="$("${compose[@]}" port spark-master 8080)"
"$collector_python" -B - "$ui_address" <<'PY'
import json
import sys
from urllib.request import ProxyHandler, build_opener

address = sys.argv[1]
host, _, port = address.rpartition(":")
assert host == "127.0.0.1" and port.isdecimal() and int(port) > 0, address
opener = build_opener(ProxyHandler({}))
with opener.open(f"http://{address}/json/", timeout=4) as response:
    status = json.load(response)
workers = [worker["host"] for worker in status["workers"] if worker["state"] == "ALIVE"]
assert "spark-worker" in workers, workers
print(json.dumps({"spark_master_ui": f"http://{address}/", "alive_workers": workers}))
PY
"${compose[@]}" logs --no-color spark-master spark-worker >"$run_dir/cluster.log"
