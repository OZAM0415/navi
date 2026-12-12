"""Run Spark Batch input selection and publish the bounded synthetic Topic catalog."""

import argparse
import json
import time
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from analysis.events import ALGORITHM as EVENT_ALGORITHM, canonical, digest
from analysis.source_rights import RightsStore, nonempty
from analysis.source_scope import Eligibility
from analysis.topic_batch import BatchInputs, rebuild
from analysis.topic_catalog import TopicCatalog, origin_access
from analysis.topic_discovery import evidence_for
from analysis.topic_inputs import TopicInput, locked_input
from analysis.topics import TopicDocument, load_policy, load_space
from jobs.batch.topic_input import TopicInputs, member_eligibility
from jobs.streaming.topic_assignment import require_separate


def historical_vectors(
    source: TopicInputs, generation: str | None, snapshot: Eligibility, now: datetime,
) -> dict[str, TopicDocument]:
    """Read old vectors only if every archived row is still authorized for use."""
    if generation is None:
        return {}
    folder = source.root / "generations" / generation
    try:
        members = [json.loads(line) for line in (folder / "members.jsonl").read_bytes().splitlines()]
        if any(member_eligibility(snapshot, member, now) is None for member in members):
            return {}
        _, verified = source._read(generation)
        if verified != members:
            return {}
        vectors = [json.loads(line) for line in (folder / "vectors.jsonl").read_bytes().splitlines()]
    except (OSError, ValueError, TypeError, KeyError):
        return {}
    return {member["doc_id"]: TopicDocument.from_input(source.space, member, vector["vector"])
            for member, vector in zip(members, vectors, strict=True)}


def streaming_decisions(directory: Path | None, view: TopicInput, catalog: TopicCatalog, head: str | None) -> dict:
    if directory is None:
        return {}
    notice = {"input_generation": view.generation, "catalog_generation": head, "policy_key": catalog.policy.key}
    path = directory / f"{digest(notice)}.json"
    try:
        payload = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    if (not isinstance(payload, dict) or payload.get("schema_version") != 1
            or any(payload.get(key) != value for key, value in notice.items())
            or payload.get("rights_generation") != view.rights_generation):
        return {}
    return {row["document"]["doc_id"]: row["matches"] for row in payload["decisions"]
            if row["document"]["doc_id"] in view.documents
            and row["document"] == view.documents[row["document"]["doc_id"]].ref()}


def event_snapshot(path: Path | None, catalog: TopicCatalog) -> tuple[str | None, tuple[dict, ...]]:
    if path is None:
        return None, ()
    data = json.loads(path.read_bytes())
    if (path.stem != digest(data) or data["space"] != asdict(catalog.space)
            or data["schema_version"] != 1 or data["algorithm_version"] != EVENT_ALGORITHM):
        raise ValueError("Expected immutable Event v1 in the same embedding space")
    return path.stem, tuple(data["events"])


def discovery_keys(spark, source: TopicInputs, view: TopicInput, days: int) -> set[str]:
    """Use Spark for the date predicate and metadata projection, not vector comparisons."""
    from pyspark.sql import functions as F

    path = source.root / "generations" / view.generation / "members.jsonl"
    earliest = datetime.fromisoformat(view.manifest["identity"]["silver_as_of"]) - timedelta(days=days)
    table = (spark.read.schema("doc_id STRING, observed_at STRING").option("mode", "FAILFAST").json(str(path))
             .where(F.to_timestamp("observed_at") >= F.lit(earliest)).select("doc_id"))
    return {row.doc_id for row in table.collect()}


def safe_fallback(previous: dict, output: dict) -> bool:
    current = {(row["topic_id"], digest(row["document"])) for row in output["members"]}
    return (previous.get("rights_generation") == output["rights_generation"]
            and all((row["topic_id"], digest(row["document"])) in current for row in previous.get("members", [])))


def run_batch(
    source: TopicInputs, catalog: TopicCatalog, *, unit: str, evidence: Path | None = None,
    corroboration: list[dict] | None = None, events: Path | None = None, spark=None,
) -> dict:
    if not nonempty(unit):
        raise ValueError("Expected a deterministic Batch unit key")
    if source.space != catalog.space:
        raise ValueError("Topic Input and Catalog must use the same embedding space")
    corroboration = sorted(corroboration or [], key=canonical)
    started = time.monotonic()
    with catalog.batch_writer():
        head = catalog.pointers().get("current")
        old = catalog.read(head) if head is not None else {}
        with locked_input(source) as view:
            if old and old["silver_as_of"] > view.manifest["identity"]["silver_as_of"]:
                raise ValueError("Cannot replace the Topic catalog with an earlier Silver cutoff")
            rights = source.eligibility()
            event_generation, event_rows = event_snapshot(events, catalog)
            unit_id = digest([unit, view.generation, catalog.policy.key, corroboration, event_generation])
            if unit_id in old.get("completed_units", []):
                if catalog.visible(old, view, rights):
                    return {"generation": head, "reused": True, **old["metrics"]}
                if catalog.space.dataset != "real":
                    raise ValueError("Previously completed catalog no longer meets current rights")
            now = datetime.now(UTC)
            presentation = evidence_for(corroboration, view.documents, rights, now, dataset=catalog.space.dataset)
            historical = historical_vectors(source, old.get("input_generation"), rights, now)
            stream = streaming_decisions(evidence, view, catalog, head)
        cohort = discovery_keys(spark, source, view, catalog.policy.pending_days) if spark is not None else None

        def allowed(document, fields):
            return origin_access(rights, document, fields, now)

        inputs = BatchInputs(view, catalog.policy, historical, presentation, stream, cohort, event_generation, event_rows,
                             allowed if catalog.space.dataset == "real" else None)
        output = rebuild(old, inputs, unit_id)
        with locked_input(source, view.generation) as current:
            if not catalog.visible(output, current, source.eligibility()):
                raise ValueError("Topic catalog no longer meets current rights")
            generation = catalog.publish_locked(output, head, safe_fallback(old, output))
        return {"generation": generation, "reused": False, "seconds": round(time.monotonic() - started, 6),
                "topics": len(output["topics"]), "members": len(output["members"]), **output["metrics"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input-root", "space", "policy", "catalog"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--rights", type=Path, help=argparse.SUPPRESS)
    for name in ("evidence", "corroboration", "event-catalog"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--unit", required=True)
    args = parser.parse_args()
    require_separate(args.input_root, args.rights, args.catalog, *(p for p in
                     (args.evidence, args.corroboration, args.event_catalog) if p is not None))
    space = load_space(args.space)
    source = TopicInputs(args.input_root, RightsStore(args.rights) if args.rights else None, space)
    catalog = TopicCatalog(args.catalog, space, load_policy(args.policy))
    corroboration = None
    if args.corroboration:
        raw = json.loads(args.corroboration.read_bytes())
        if (raw.get("schema_version") != 1 or raw.get("dataset") != space.dataset
                or not isinstance(raw.get("documents"), list)):
            parser.error("Expected v1 corroboration for the selected dataset")
        corroboration = raw["documents"]

    from pyspark.sql import SparkSession

    spark = SparkSession.builder.appName("nabi-topic-catalog-batch").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        print(json.dumps(run_batch(source, catalog, unit=args.unit, evidence=args.evidence,
                                   corroboration=corroboration, events=args.event_catalog, spark=spark)), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
