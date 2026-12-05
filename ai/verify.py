"""Check a running service with synthetic single and batch requests."""
import argparse
import json
import math
import os
import statistics
import time
from urllib.request import ProxyHandler, build_opener

from ai.consumer import EmbeddingClient
from ai.contract import DIMENSION, MODEL_REVISION, make_item, model_for


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--expect", choices=("mock", "cpu", "cuda"), required=True)
    parser.add_argument("--iterations", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.iterations <= 100:
        parser.error("--iterations must be between 1 and 100")
    client = EmbeddingClient(args.endpoint, os.environ["NABI_AI_TOKEN"])
    opener = build_opener(ProxyHandler({}))
    for path, expected in (("/health", "alive"), ("/ready", "ready")):
        with opener.open(args.endpoint.rstrip("/") + path, timeout=5) as response:
            status = json.load(response)
        if status.get("status") != expected:
            raise RuntimeError(f"Unexpected readiness result at {path}")
    model = model_for(args.expect)
    if status.get("inference_mode") != args.expect or status.get("dimension") != DIMENSION:
        raise RuntimeError("Unexpected running model type or dimension")

    texts = (
        "한국은행이 기준금리를 동결했다.",
        "한국은행은 기준금리를 현재 수준으로 유지했다.",
        "어젯밤 천문대에서 목성의 위성을 관측했다.",
    )
    items = [make_item(model, "mock", f"synthetic-{index}", "v1", value) for index, value in enumerate(texts)]
    single = client.send(model, "mock", items[:1])
    if single[items[0].embedding_key]["status"] != "embedded":
        raise RuntimeError("Single embedding failed")
    elapsed = []
    for _ in range(args.iterations):
        started = time.monotonic()
        result = client.send(model, "mock", items)
        elapsed.append(time.monotonic() - started)
        if any(result[item.embedding_key]["status"] != "embedded" for item in items):
            raise RuntimeError("Batch embedding failed")
    vectors = [result[item.embedding_key]["vector"] for item in items]
    near = math.fsum(a * b for a, b in zip(vectors[0], vectors[1], strict=True))
    far = math.fsum(a * b for a, b in zip(vectors[0], vectors[2], strict=True))
    if args.expect != "mock" and (near <= far or status["model_revision"] != MODEL_REVISION):
        raise RuntimeError("Unexpected semantic ranking or model revision")
    print(json.dumps({
        "dataset": "mock", "inference_mode": args.expect, "model_revision": model.model_revision,
        "dimension": DIMENSION, "cosine_similar": near, "cosine_unrelated": far,
        "median_request_ms": round(statistics.median(elapsed) * 1000, 2),
        "documents_per_second": round(len(items) * len(elapsed) / sum(elapsed), 2),
        "iterations": args.iterations,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
