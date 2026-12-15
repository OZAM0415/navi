"""Produce an exploratory Topic Candidate publication from existing vectors and Silver."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from analysis.source_rights import RightsStore
from analysis.topic_candidates import (
    DEFAULT_THRESHOLD, EVIDENCE_FIELDS, PRESENTATION_FIELDS, TopicCandidateStore,
    checked_threshold, discover_candidates,
)
from analysis.topic_inputs import read_view
from analysis.topic_serving_inputs import display_allowed
from analysis.topics import TopicPolicy, load_policy, load_space
from jobs.batch.topic_input import TopicInputs
from jobs.streaming.topic_assignment import require_separate


def project_evidence(spark, silver: Path, batches: list[Path], cutoff: str, dataset: str, source: str,
                     permissions: list[tuple]) -> dict[tuple[str, ...], dict]:
    from pyspark.sql import functions as F

    from jobs.streaming.bronze_to_silver import read_current_documents

    if not permissions:
        return {}
    fields = ", ".join([*(f"{key} string" for key in EVIDENCE_FIELDS),
                        *(f"allow_{key} boolean" for key in PRESENTATION_FIELDS)])
    allowed = spark.createDataFrame(permissions, fields)
    latest = read_current_documents(spark, silver, batches=batches, observed_through=datetime.fromisoformat(cutoff))
    rows = (latest.where((F.col("is_mock") == (dataset == "mock")) & (F.col("source") == source))
            .join(allowed, list(EVIDENCE_FIELDS)).select(
                *EVIDENCE_FIELDS, *(F.when(F.col(f"allow_{field}"), F.col(field)).alias(field)
                                    for field in PRESENTATION_FIELDS),
            ))
    support = {}
    for data in rows.collect():
        key = tuple(data[field] for field in EVIDENCE_FIELDS)
        if key in support:
            raise ValueError("Duplicate Silver evidence for a Topic Candidate member")
        support[key] = {field: data[field] for field in PRESENTATION_FIELDS}
    if len(support) != len(permissions):
        raise ValueError("Eligible Topic Candidate evidence is missing from the exact Silver revisions")
    return support


def run_batch(spark, store: TopicCandidateStore, expected_input: str,
              policy: TopicPolicy, threshold: float = DEFAULT_THRESHOLD) -> dict:
    with store.current() as (manifest, members, batches, rights):
        if manifest["generation"] != expected_input:
            raise ValueError("Candidate work no longer matches the scheduled Topic Input")
        store.source._check_rights(manifest["identity"]["rights_generation"], members)
        view = read_view(store.source, manifest, members)
    groups = discover_candidates(view, threshold, policy)
    references = {(row["source"], row["doc_id"], row["revision_id"]): row
                  for group in groups for row in group["documents"]}
    now = datetime.now(UTC)
    permissions = []
    for member in members:
        key = tuple(member[field] for field in EVIDENCE_FIELDS)
        if key in references:
            permitted = tuple(display_allowed(rights, member, field, now) for field in PRESENTATION_FIELDS)
            if any(permitted):
                permissions.append((*key, *permitted))
    presentation = project_evidence(spark, store.silver, batches, manifest["identity"]["silver_as_of"],
                                    store.source.space.dataset, store.source.source, permissions)
    for key, values in presentation.items():
        references[key].update(values)
    return store.publish(view.generation, threshold, groups)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("silver", "input-root", "space", "policy", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--rights", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--silver-verification-root", type=Path)
    parser.add_argument("--input-generation", required=True)
    parser.add_argument("--similarity-threshold", type=float, default=DEFAULT_THRESHOLD)
    args = parser.parse_args()
    require_separate(args.output, args.silver, args.input_root, args.rights, args.space, args.policy,
                     args.silver_verification_root)
    threshold = checked_threshold(args.similarity_threshold)
    source = TopicInputs(args.input_root, RightsStore(args.rights) if args.rights else None, load_space(args.space))
    store = TopicCandidateStore(args.output, source, args.silver, verification_root=args.silver_verification_root)

    from pyspark.sql import SparkSession

    spark = SparkSession.builder.appName("nabi-topic-candidates-batch").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        print(json.dumps(run_batch(spark, store, args.input_generation, load_policy(args.policy), threshold)), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
