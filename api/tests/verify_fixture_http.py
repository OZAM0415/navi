"""Check the actual Spark-built Serving generation over a running Backend HTTP server."""

import argparse
import json
import statistics
import time
from pathlib import Path

from api.tests.http_runtime import request


def run(base: str, out: Path) -> dict:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        status, readiness, _ = request(base, "/ready")
        if status == 200:
            break
        time.sleep(0.05)
    else:
        raise AssertionError(f"Backend did not activate a Serving generation: {readiness}")

    generation = readiness["active"]["serving_generation"]
    assert readiness["data_state"] == "ready" and readiness["industry_available"] and readiness["search_state"] == "ready_to_request"
    out.mkdir(parents=True, exist_ok=True)

    def checked(path, **kwargs):
        status, body, headers = request(base, path, **kwargs)
        assert status == 200 and headers["X-NABI-Serving-Generation"] == generation, (status, path, body)
        assert body["dataset"] == "mock" and body["serving_generation"] == generation
        return body

    def save(name, body):
        (out / f"{name}.json").write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    trends = checked("/api/v1/trends?limit=1")
    trend, = trends["data"]["items"]
    event = f"/api/v1/events/{trend['event_id']}"
    assert trend["latest_window"]["trend_score"] == 54.283756
    assert checked(event)["data"]["event_id"] == trend["event_id"]
    timeline = checked(event + "/timeline")
    assert [window["document_count"] for window in timeline["data"]["items"]] == [1, 2]
    assert timeline["data"]["items"][0]["trend_score"] is None
    documents = checked(event + "/documents")["data"]["items"]
    assert next(row for row in documents if row["doc_id"] == "c")["embedding_rights"] == "blocked_source_rights"
    graph = checked(event + "/industries?max_hops=1&node_limit=2&edge_limit=5&path_limit=3")
    data = graph["data"]
    edge = next(row for row in data["edges"] if row["cell"] == "E7")
    assert (edge["source"], edge["target"], edge["amount_million_krw"]) == ("A", "C01", 38_265_702)
    assert data["truncated"] and (data["total_nodes"], data["total_edges"], data["total_paths"]) == (33, 1024, 3932)
    query = {"query": "합성 정책", "target": "documents", "top_k": 1, "sources": ["mock-b"], "industry_code": "A"}
    search = checked("/api/v1/search", json_body=query)
    found, = search["data"]["matches"]
    assert (found["document"]["doc_id"], found["document"]["revision_id"]) == ("b", "v2")
    sources = checked("/api/v1/sources")["data"]
    real, = (row for row in sources if row["source"] == "policy-news")
    assert real["metadata_count"] == 125 and real["embedding_state"] == "blocked_source_rights"
    spec = request(base, "/openapi.json")[1]
    assert len(spec["paths"]) == 12
    for name, obj in (("trends", trends), ("timeline", timeline), ("industries", graph), ("search", search), ("openapi", spec)):
        save(name, obj)

    def measure(path, count, **kwargs):
        samples = []
        for _ in range(count):
            start = time.perf_counter()
            checked(path, **kwargs)
            samples.append((time.perf_counter() - start) * 1000)
        return {"requests": count, "p50_ms": round(statistics.median(samples), 3),
                "p95_ms": round(sorted(samples)[(95 * count + 99) // 100 - 1], 3)}

    timing = {"serving_generation": generation, "gold_generation": trends["gold_generation"],
              "event_id": trend["event_id"], "event_list": measure("/api/v1/events?limit=20", 40),
              "semantic_search": measure("/api/v1/search", 40, json_body=query)}
    save("timing", timing)
    return timing


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.origin, args.output), ensure_ascii=False, sort_keys=True))
