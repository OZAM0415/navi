"""Build a complete, reviewed BOK product profile bundle with the approved GPU API."""

import argparse
import fcntl
import json
import os
from pathlib import Path

from ai.consumer import DeliveryError, EmbeddingClient
from ai.contract import make_item, model_for
from analysis.event_catalog import stage_json
from analysis.events import digest
from analysis.industry import load_trade_table
from analysis.real_preview import validate_topic_space
from analysis.source_rights import unique_fields
from analysis.topic_industry_mapping import load_profile_set, profile_text_records
from analysis.topic_industry_rights import APPROVED_BOK_SHA256, PROFILE_SOURCE
from analysis.topics import load_space


def build(raw, table, space, client, output: Path) -> dict:
    validate_topic_space(space)
    if space.dataset != "real" or table.source_sha256 != APPROVED_BOK_SHA256:
        raise ValueError("Expected the approved BOK 2020 table and real CUDA space")
    records = tuple(profile_text_records(raw, table, space))
    if any("vector" in row or "inference" in row for row, _, _ in records):
        raise ValueError("Expected reviewed text inputs without supplied vectors")
    model = model_for("cuda")
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with output.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if output.exists():
            existing = load_profile_set(output.read_bytes(), table, space)
            exact = {row["code"]: ref for row, _, ref in records}
            if {code: proof["revision_id"] for code, proof in existing.verification.items()} != exact:
                raise ValueError("Profile bundle path belongs to a different immutable input")
            return {"status": "reused", "profile_count": len(records), "bundle_sha256": existing.sha256}
        published = []
        for row, description, revision in records:
            item = make_item(model, "real", digest([PROFILE_SOURCE, row["code"]]), revision, description)
            response, request_sha, response_sha = client.send_profiles(model, [item])
            result = response[item.embedding_key]
            if result["status"] != "embedded":
                raise DeliveryError(result["error_code"], result["status"] == "retryable_error")
            vector = result["vector"]
            published.append({**row, "vector": vector, "inference": {
                "inferred_at": result["embedded_at"], "request_sha256": request_sha, "response_sha256": response_sha,
                "text_sha256": digest(description), "vector_sha256": digest(vector),
            }})
        bundle = {**raw, "profiles": published}
        load_profile_set(json.dumps(bundle).encode(), table, space)
        with stage_json(output, bundle) as staged:
            os.replace(staged, output)
        return {"status": "published", "profile_count": len(records),
                "bundle_sha256": load_profile_set(output.read_bytes(), table, space).sha256}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("workbook", "profiles", "space", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    parser.add_argument("--endpoint", required=True)
    args = parser.parse_args()
    token = os.environ.get("NABI_AI_REAL_PROFILE_TOKEN")
    if not token:
        parser.error("NABI_AI_REAL_PROFILE_TOKEN is required")
    output = args.output.resolve()
    if output in {arg.resolve() for arg in (args.workbook, args.profiles, args.space)}:
        parser.error("Use a separate immutable output path")
    try:
        result = build(
            json.loads(args.profiles.read_bytes(), object_pairs_hook=unique_fields),
            load_trade_table(args.workbook), load_space(args.space), EmbeddingClient(args.endpoint, token), output,
        )
    except DeliveryError as error:
        parser.exit(75 if error.retryable else 1, json.dumps({"status": "failed", "reason": error.code}) + "\n")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
