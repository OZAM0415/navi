#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
compose=(docker compose --env-file "${NABI_AI_ENV_FILE:-infra/ai/.env}" -f infra/ai/compose.yaml --profile gpu)
nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv
"${compose[@]}" exec -T ai-gpu python -B - <<'PY'
import json
import torch
if not torch.cuda.is_available():
    raise SystemExit("CUDA is unavailable")
if torch.version.cuda != "12.8" or torch.__version__.split("+")[0] != "2.11.0":
    raise SystemExit("Unexpected Torch/CUDA build")
device = torch.cuda.get_device_properties(0)
if "RTX A5000" not in device.name or (device.major, device.minor) != (8, 6):
    raise SystemExit("Expected RTX A5000 with compute capability 8.6")
torch.ones(4, device="cuda").sum().item()
print(json.dumps({"torch": torch.__version__, "cuda": torch.version.cuda, "gpu": device.name,
                  "compute_capability": [device.major, device.minor], "vram_mib": device.total_memory // 2**20}))
PY
"${compose[@]}" exec -T ai-gpu python -B -m ai.verify --endpoint http://127.0.0.1:8000 --expect cuda
nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu --format=csv
