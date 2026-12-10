#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
: "${NABI_MVP_WORKBOOK:?Provide the approved local national 2020 producer-price XLSX path}"
test -f "$NABI_MVP_WORKBOOK"
mkdir -p .data
NABI_MVP_DIR="$(mktemp -d "$PWD/.data/mvp-e2e.XXXXXX")"
export NABI_SPARK_DATA_DIR="$NABI_MVP_DIR"
export NABI_SERVING_DATA="$NABI_MVP_DIR/serving"
export NABI_SEARCH_DATA="$NABI_MVP_DIR/index"
export NABI_DATA_UID="$(id -u)" NABI_DATA_GID="$(id -g)"
export NABI_API_UID="$NABI_DATA_UID" NABI_API_GID="${NABI_API_GID:-1000}"
export NABI_SPARK_UI_PORT="${NABI_MVP_SPARK_PORT:-18288}"
export NABI_API_PORT="${NABI_MVP_API_PORT:-18292}" NABI_WEB_PORT="${NABI_MVP_WEB_PORT:-18293}"
export NABI_API_BIND_IP=127.0.0.1 NABI_WEB_BIND_IP=127.0.0.1
export NABI_API_REFRESH_SECONDS=1 NABI_API_AI_ORIGIN=http://mock-ai:8000
export NABI_AI_TOKEN=synthetic-mvp-test-token
cp "$NABI_MVP_WORKBOOK" "$NABI_MVP_DIR/bok.xlsx"
mkdir "$NABI_SERVING_DATA" "$NABI_SEARCH_DATA"

suffix="$(printf %s "${NABI_MVP_DIR##*.}" | tr "[:upper:]" "[:lower:]")"
compose=(docker compose -p "nabi-mvp-$suffix" -f infra/spark/compose.yaml -f infra/spark/compose.mvp.yaml
         -f infra/backend/compose.yaml -f infra/backend/compose.verify.yaml -f infra/web/compose.yaml)
printf 'MVP artifacts: %s\nCompose project: nabi-mvp-%s\n' "$NABI_MVP_DIR" "$suffix"
"${compose[@]}" up -d --no-build --wait --wait-timeout 60

remote=/nabi/data
partition() {
    local parent="$1"
    local paths=("$NABI_MVP_DIR/$parent/v1/"*)
    test "${#paths[@]}" -eq 1 && test -f "${paths[0]}/current.json"
    printf '%s%s\n' "$remote" "${paths[0]#"$NABI_MVP_DIR"}"
}
scenario=/opt/nabi/tests/mvp_scenario.py
spark=(spark-submit --properties-file /opt/nabi/spark-defaults.conf)
job() {
    local name="$1"
    shift
    if ! "${compose[@]}" exec -T -e NABI_AI_TOKEN spark-driver "$@" >"$NABI_MVP_DIR/$name.log" 2>&1; then
        tail -n 65 "$NABI_MVP_DIR/$name.log" >&2
        return 1
    fi
    awk '/^\{/' "$NABI_MVP_DIR/$name.log"
}
silver() {
    job "$1" "${spark[@]}" /opt/nabi/jobs/streaming/bronze_to_silver.py --bronze-root "$remote/bronze/v1" \
        --silver-root "$remote/silver" --checkpoint-root "$remote/checkpoints" --dataset mock --available-now
}
pending() {
    job "$1" "${spark[@]}" /opt/nabi/jobs/embedding_pending.py --silver-root "$remote/silver" \
        --state-root "$remote/embeddings" --dataset mock --endpoint http://mock-ai:8000
}
gold() {
    job "$1" "${spark[@]}" /opt/nabi/jobs/batch/trends.py --silver-root "$remote/silver" --catalog-root "$remote/catalog" \
        --gold-root "$remote/gold" --settings "$remote/settings.json" --coverage "$remote/coverage.jsonl" \
        --space "$remote/space.json" --event-policy "$remote/policy.json" --as-of "$as_of" --discover-events
}
serving() {
    job "$1" "${spark[@]}" /opt/nabi/jobs/batch/publish_serving.py --silver-root "$remote/silver" --catalog-root "$remote/catalog" \
        --gold-root "$(partition gold)" --space "$remote/space.json" --event-policy "$remote/policy.json" \
        --industry-root "$(partition industry)" --search-root "$remote/index" --output "$remote/serving"
}
search_container() {
    docker run --rm --network none --user "$NABI_DATA_UID:$NABI_DATA_GID" \
        --mount "type=bind,source=$PWD/analysis,target=/workspace/analysis,readonly" \
        --mount "type=bind,source=$PWD/ai,target=/workspace/ai,readonly" \
        --mount "type=bind,source=$PWD/jobs,target=/workspace/jobs,readonly" \
        --mount "type=bind,source=$PWD/tests,target=/workspace/tests,readonly" \
        --mount "type=bind,source=$NABI_MVP_DIR,target=$remote" nabi-search:1.14.3 "$@"
}
publish_tail() {
    local phase="$1"
    job "$phase-industry" "${spark[@]}" /opt/nabi/jobs/batch/industry_mapping.py --gold-root "$(partition gold)" \
        --catalog-root "$remote/catalog" --output-root "$remote/industry" --workbook "$remote/bok.xlsx" \
        --profiles "$remote/profiles.json" --space "$remote/space.json" --event-policy "$remote/policy.json" --min-score .85 --max-matches 1
    job "$phase-snapshot" "${spark[@]}" /opt/nabi/jobs/batch/search_snapshot.py --gold-root "$(partition gold)" \
        --catalog-root "$remote/catalog" --silver-root "$remote/silver" --embedding-state "$remote/embeddings" \
        --space "$remote/space.json" --event-policy "$remote/policy.json" --output "$remote/snapshot-$phase"
    if [ "$phase" = two ]; then
        search_container python -B -m tests.mvp_search_fault "$remote/snapshot-$phase" "$remote/index" | tee "$NABI_MVP_DIR/faiss-fault.log"
    fi
    search_container python -B -m jobs.batch.build_faiss --snapshot "$remote/snapshot-$phase" --index-root "$remote/index" | tee "$NABI_MVP_DIR/$phase-faiss.log"
    serving "$phase-serving"
}
api_verify() {
    node tests/mvp_http.mjs "http://127.0.0.1:$NABI_WEB_PORT" "$NABI_MVP_DIR" "$1"
}

job init python -B "$scenario" init
as_of="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["as_of"])' "$NABI_MVP_DIR/experiment.json")"
job collector-failure python -B "$scenario" fail
job one-collector python -B "$scenario" one
silver one-silver
job embedding-timeout "${spark[@]}" "$scenario" timeout
pending one-pending
grep -q '"embedded": 2' "$NABI_MVP_DIR/one-pending.log"
job profiles python -B "$scenario" profiles
job one-events "${spark[@]}" "$scenario" events
gold one-gold
job one-lineage "${spark[@]}" "$scenario" inspect
publish_tail one
api_verify one
if [ -n "${NABI_CHROME_DEBUG_URL:-}" ]; then
    node tests/mvp_browser.mjs "http://127.0.0.1:$NABI_WEB_PORT" "$NABI_MVP_DIR" &
    browser_pid=$!
    trap 'kill "$browser_pid" 2>/dev/null || true' EXIT
    for attempt in {1..80}; do
        [ -f "$NABI_MVP_DIR/vue-initial.png" ] && break
        kill -0 "$browser_pid" && sleep .25
    done
    test -f "$NABI_MVP_DIR/vue-initial.png"
fi

job one-retry python -B "$scenario" one
grep -q '"status": "already_completed"' "$NABI_MVP_DIR/one-retry.log"
job two-collector python -B "$scenario" two
seconds=$SECONDS
if job silver-interrupted env 'PYSPARK_SUBMIT_ARGS=--properties-file /opt/nabi/spark-defaults.conf pyspark-shell' \
    python -B /opt/nabi/tests/silver_scenario.py fail-after-publish "$remote" 2>"$NABI_MVP_DIR/silver-fault.stderr"; then
    printf 'Expected an interruption after Silver publish\n' >&2
    exit 1
fi
grep -q 'silver verification fault after publication' "$NABI_MVP_DIR/silver-interrupted.log"
test -f "$NABI_MVP_DIR/silver/v1/mock/batches/00000000000000000001/metrics.json"
test ! -f "$NABI_MVP_DIR/checkpoints/silver-v1/mock/commits/1"
"${compose[@]}" restart spark-driver
silver two-silver
grep -q 'silver_batch_reused' "$NABI_MVP_DIR/two-silver.log"
test -f "$NABI_MVP_DIR/checkpoints/silver-v1/mock/commits/1"
printf '%s\n' "$((SECONDS - seconds))" > "$NABI_MVP_DIR/silver-fault-seconds"
silver two-no-new-input

seconds=$SECONDS
"${compose[@]}" stop mock-ai
pending ai-unavailable
grep -q '"retryable_error": 2' "$NABI_MVP_DIR/ai-unavailable.log"
api_verify ai-down
"${compose[@]}" up -d --no-build --wait mock-ai
pending two-pending
grep -q '"embedded": 2' "$NABI_MVP_DIR/two-pending.log"
pending two-pending-replay
grep -q '"already_final": 4' "$NABI_MVP_DIR/two-pending-replay.log"
printf '%s\n' "$((SECONDS - seconds))" > "$NABI_MVP_DIR/ai-fault-seconds"
job two-events "${spark[@]}" "$scenario" events
gold two-gold
job gold-fault "${spark[@]}" "$scenario" gold-fault
if serving serving-mismatch 2>"$NABI_MVP_DIR/serving-mismatch.stderr"; then
    printf 'Expected the prior industry generation to fail the Serving reference check\n' >&2
    exit 1
fi
grep -q 'Industry publication does not match the pinned Gold' "$NABI_MVP_DIR/serving-mismatch.log"
api_verify old
job two-lineage "${spark[@]}" "$scenario" inspect
publish_tail two
api_verify two
gold two-gold-replay
grep -q '"reused": true' "$NABI_MVP_DIR/two-gold-replay.log"
search_container python -B -m jobs.batch.build_faiss --snapshot "$remote/snapshot-two" --index-root "$remote/index" | tee "$NABI_MVP_DIR/two-faiss-replay.log"
grep -q '"reused": true' "$NABI_MVP_DIR/two-faiss-replay.log"
serving two-serving-replay
grep -q '"reused": true' "$NABI_MVP_DIR/two-serving-replay.log"
if [ -n "${browser_pid:-}" ]; then wait "$browser_pid"; trap - EXIT; fi
seconds=$SECONDS
"${compose[@]}" stop backend
api_verify backend-down
if [ -n "${NABI_CHROME_DEBUG_URL:-}" ]; then
    node web/scripts/browser-smoke.mjs "http://127.0.0.1:$NABI_WEB_PORT" "$NABI_MVP_DIR" backend-down
fi
"${compose[@]}" up -d --no-build --wait backend
api_verify restarted
printf '%s\n' "$((SECONDS - seconds))" > "$NABI_MVP_DIR/backend-fault-seconds"
seconds=$SECONDS
"${compose[@]}" stop
"${compose[@]}" up -d --no-build --wait --wait-timeout 60
silver full-restart
job restart-lineage "${spark[@]}" "$scenario" inspect
api_verify restarted
printf '%s\n' "$((SECONDS - seconds))" > "$NABI_MVP_DIR/stack-restart-seconds"
if [ -n "${NABI_CHROME_DEBUG_URL:-}" ]; then
    node web/scripts/browser-smoke.mjs "http://127.0.0.1:$NABI_WEB_PORT" "$NABI_MVP_DIR" restarted
fi
"${compose[@]}" ps
printf 'Verified artifacts: %s\nTo stop the verification containers, use the listed Compose project and the same settings.\n' "$NABI_MVP_DIR"
