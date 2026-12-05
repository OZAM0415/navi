#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
artifact="$(mktemp -d .data/backend-e2e.XXXXXX)"
printf 'Backend verification artifacts: %s\n' "$artifact"

run_spark() {
    docker run --rm --network none --hostname localhost --workdir /workspace \
        --env PYTHONPATH=/workspace \
        --env 'PYSPARK_SUBMIT_ARGS=--master local[2] --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=2 pyspark-shell' \
        --mount "type=bind,source=$PWD/analysis,target=/workspace/analysis,readonly" \
        --mount "type=bind,source=$PWD/api,target=/workspace/api,readonly" \
        --mount "type=bind,source=$PWD/ai,target=/workspace/ai,readonly" \
        --mount "type=bind,source=$PWD/jobs,target=/workspace/jobs,readonly" \
        --mount "type=bind,source=$PWD/tests,target=/workspace/tests,readonly" \
        --mount "type=bind,source=$PWD/.data/industry-validation/bok-national-2020-producer-price-large-class.xlsx,target=/fixtures/bok.xlsx,readonly" \
        --mount "type=bind,source=$PWD/contracts/api/source_status.json,target=/fixtures/source_status.json,readonly" \
        --mount "type=bind,source=$PWD/$artifact,target=/artifacts" \
        nabi-spark-dev:4.1.4 python -B "$@"
}

run_spark -m tests.spark_search_scenario /artifacts
run_spark -m tests.spark_industry_scenario /artifacts /fixtures/bok.xlsx /artifacts/industry-verify
for path in "$artifact"/gold/v1/*; do gold="/artifacts/${path#"$artifact/"}"; done
for path in "$artifact"/industry-verify/industry/v1/*; do industry="/artifacts/${path#"$artifact/"}"; done
"${NABI_BACKEND_PYTHON:-.data/backend-dev/.venv/bin/python}" -B -m jobs.batch.build_faiss \
    --snapshot "$artifact/snapshot" --index-root "$artifact/index"
run_spark -m jobs.batch.publish_serving --gold-root "$gold" --industry-root "$industry" \
    --silver-root /artifacts/silver --catalog-root /artifacts/catalog --space /artifacts/space.json \
    --event-policy /artifacts/policy.json --search-root /artifacts/index --source-status /fixtures/source_status.json \
    --output /artifacts/serving
