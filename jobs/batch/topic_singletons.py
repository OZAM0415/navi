"""Publish R01b from the current Topic Input and approved Silver fields."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from analysis.topic_inputs import read_view
from analysis.topic_serving_inputs import display_allowed
from analysis.topic_singletons import PRESENTATION, TopicSingletonStore, evidence_key
from jobs.batch.topic_candidates import project_evidence


def run_batch(spark, store: TopicSingletonStore, expected_input: str | None = None) -> dict:
    with store.current() as (manifest, members, batches, rights):
        if expected_input is not None and manifest["generation"] != expected_input:
            raise ValueError("Singleton work no longer matches the requested Topic Input")
        now = datetime.now(UTC)
        store.eligible(members, rights, now)
        view = read_view(store.source, manifest, members)
        permitted = []
        for member in members:
            fields = tuple(display_allowed(rights, member, field, now) for field in PRESENTATION)
            if any(fields):
                permitted.append((*evidence_key(member), *fields))
    evidence = project_evidence(
        spark, store.silver, batches, manifest["identity"]["silver_as_of"],
        store.source.space.dataset, store.source.source, permitted,
    )
    return store.publish(view, evidence)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--dataset", choices=("real", "mock"), default="real")
    parser.add_argument("--input-generation")
    args = parser.parse_args()
    path = args.profile.absolute()
    store = TopicSingletonStore.from_profile(
        path, args.dataset, real_root=path.parent if args.dataset == "real" else None,
    )

    from pyspark.sql import SparkSession

    spark = SparkSession.builder.appName("nabi-topic-singletons").getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        print(json.dumps(run_batch(spark, store, args.input_generation)), flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
