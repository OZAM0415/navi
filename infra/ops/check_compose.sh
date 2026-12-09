#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# Isolated substitution values. Config parsing never starts services or reads real credentials.
data=(
  NABI_COMPOSE_PROJECT=nabi-static-check
  NABI_COLLECTOR_IMAGE=collector:fixture NABI_SPARK_IMAGE=spark:fixture
  NABI_SEARCH_IMAGE=search:fixture NABI_BACKEND_IMAGE=backend:fixture NABI_WEB_IMAGE=web:fixture
  NABI_DATA_UID=10001 NABI_DATA_GID=10001 NABI_SPARK_DATA_DIR=/fixture/persistent
  NABI_DATA_VOLUME_ID=fixture-volume-id NABI_OPERATIONS_CONFIG_FILE=/fixture/operations.json
)
gpu=(
  NABI_AI_COMPOSE_PROJECT=nabi-ai-static-check
  NABI_AI_GPU_IMAGE=ai:fixture NABI_AI_MODEL_VOLUME=fixture-ai-models
  NABI_AI_ENV_FILE="$root/ai.env.example"
)
env -i PATH="$PATH" "${data[@]}" docker compose --env-file "$root/data.env.example" \
  -f "$root/compose.yaml" config --no-env-resolution --quiet
env -i PATH="$PATH" "${gpu[@]}" docker compose --env-file "$root/gpu.env.example" \
  -f "$root/compose.gpu.yaml" config --no-env-resolution --quiet
