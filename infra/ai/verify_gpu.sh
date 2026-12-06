#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
compose=(docker compose --env-file "${NABI_AI_ENV_FILE:-infra/ai/.env}" -f infra/ai/compose.yaml --profile gpu)
case "${1:-}" in
    "") ;;
    --preflight)
        nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv
        "${compose[@]}" run --rm --no-deps ai-gpu python -B -m ai.runtime_check --gpu
        exit 0
        ;;
    *) printf 'Usage: %s [--preflight]\n' "$0" >&2; exit 2 ;;
esac

nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv
"${compose[@]}" exec -T ai-gpu python -B -m ai.runtime_check --gpu
"${compose[@]}" exec -T ai-gpu python -B -m ai.verify --endpoint http://127.0.0.1:8000 --expect cuda
nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu --format=csv
