#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
export NABI_DATA_UID="$(id -u)" NABI_DATA_GID="$(id -g)"
mkdir -p "${NABI_SPARK_DATA_DIR:-$PWD/.data/spark-standalone}"
export NABI_SPARK_DATA_DIR="$(cd -- "${NABI_SPARK_DATA_DIR:-$PWD/.data/spark-standalone}" && pwd -P)"
run_dir="$(mktemp -d "$NABI_SPARK_DATA_DIR/verify-silver.XXXXXX")"
remote="/nabi/data/${run_dir##*/}"
compose=(docker compose -f infra/spark/compose.yaml)
scenario="tests/silver_scenario.py"

run_silver() {
    local log="$run_dir/$1.log"
    local silver="${2:-$remote/silver}"
    if ! "${compose[@]}" exec -T spark-driver spark-submit --properties-file /opt/nabi/spark-defaults.conf \
        /opt/nabi/jobs/streaming/bronze_to_silver.py --bronze-root "$remote/bronze/v1" \
        --silver-root "$silver" --checkpoint-root "$remote/checkpoints" \
        --dataset mock --available-now >"$log" 2>&1; then
        tail -n 100 "$log" >&2
        return 1
    fi
    awk '/^\{"batch_id":/' "$log"
}

verify() {
    local log="$run_dir/verify-$1.log"
    if ! "${compose[@]}" exec -T \
        -e PYSPARK_SUBMIT_ARGS='--properties-file /opt/nabi/spark-defaults.conf pyspark-shell' \
        spark-driver python -B - verify "$remote" "$1" < "$scenario" > "$log" 2>&1; then
        tail -n 100 "$log" >&2
        return 1
    fi
    cat "$run_dir/verification-$1.json"
}

printf 'Verification artifacts: %s\n' "$run_dir"
"${compose[@]}" up -d --no-build --wait --wait-timeout 65
python3 -B "$scenario" first "$run_dir"
run_silver first
verify first
python3 -B "$scenario" second "$run_dir"
if "${compose[@]}" exec -T \
    -e PYSPARK_SUBMIT_ARGS='--properties-file /opt/nabi/spark-defaults.conf pyspark-shell' \
    spark-driver python -B - fail-after-publish "$remote" < "$scenario" > "$run_dir/interrupted.log" 2>&1; then
    printf 'Expected the injected crash after Silver publication\n' >&2
    exit 1
fi
grep -q 'silver verification fault after publication' "$run_dir/interrupted.log"
test -f "$run_dir/silver/v1/mock/batches/00000000000000000001/metrics.json"
test ! -e "$run_dir/checkpoints/silver-v1/mock/commits/1"
if run_silver mismatched-output "$remote/other-silver" 2>/dev/null; then
    printf 'Expected the checkpoint to reject a different Silver output\n' >&2
    exit 1
fi
grep -q 'The Spark checkpoint is bound to a different Silver output' "$run_dir/mismatched-output.log"
"${compose[@]}" restart spark-driver
"${compose[@]}" up -d --no-build --wait --wait-timeout 65
run_silver resumed
grep -q '"event": "silver_batch_reused"' "$run_dir/resumed.log"
verify resumed
run_silver no-input
verify no-input
diff <(sed 's/"phase": "resumed"/"phase": "no-input"/' "$run_dir/verification-resumed.json") \
     "$run_dir/verification-no-input.json"
