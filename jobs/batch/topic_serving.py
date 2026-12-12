"""Project and publish one G01-based Topic Serving read model."""
import argparse
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from pyspark.errors import PySparkException
from pyspark.sql import SparkSession, Window, functions as F

from analysis.events import digest
from analysis.real_preview import topic_source
from analysis.source_scope import captured_eligibility
from analysis.topic_serving_inputs import (
    Authority, IndustryLocation, SearchLocation, display_allowed, document_key,
    feature_state, validate_search_rights,
)
from analysis.topic_serving_store import INDUSTRY_KEYS, INVALID, KEYS, REVISION_KEY, binding, publish, stage_table
from jobs.batch import topic_gold_publication as gold, topic_industry_publication as industry
from jobs.batch.topic_gold_inputs import collection_paths, instant, member_ref
from jobs.batch.topic_search_inputs import add_scope_arguments, catalog_members, scope_from_arguments
from jobs.streaming.bronze_to_silver import read_current_documents

DOCUMENT_FIELDS = (*REVISION_KEY, "embedding_key", "vector_sha256")
PRESENTATION = ("title", "canonical_url")
SPARK_JSON = {"ignoreNullFields": "false", "timeZone": "UTC", "timestampFormat": "yyyy-MM-dd'T'HH:mm:ss.SSSSSSXXX"}



class OptionalFeatureChanged(ValueError):
    def __init__(self, name: str, state: str) -> None:
        self.name, self.state = name, state
        super().__init__(f"{name} became {state} during Topic Serving publication")

def relations(spark, authority, parent, batches, members, catalog, rights):
    snapshot = parent["input_capture"]
    documents = spark.createDataFrame(
        [tuple(row[key] for key in DOCUMENT_FIELDS) for row in members],
        ", ".join(f"{key} string" for key in DOCUMENT_FIELDS),
    )
    historical = captured_eligibility(snapshot)
    at, now = instant(snapshot["input_as_of"]), datetime.now(UTC)
    permissions = spark.createDataFrame([
        (*document_key(row), *(display_allowed(historical, row, field, at)
                               and display_allowed(rights, row, field, now) for field in PRESENTATION))
        for row in members
    ], ", ".join([*(f"{key} string" for key in REVISION_KEY), *(f"allow_{field} boolean" for field in PRESENTATION)]))
    silver = read_current_documents(spark, authority.inputs.silver, batches=batches,
                                    observed_through=instant(snapshot["silver_as_of"]))
    dataset = parent["dataset"]
    silver = (silver.where((F.col("is_mock") == (dataset == "mock")) & (F.col("source") == topic_source(dataset)))
              .withColumn("dataset", F.lit(dataset)).select(*REVISION_KEY, *PRESENTATION))
    documents = documents.join(silver, list(REVISION_KEY)).join(permissions, list(REVISION_KEY)).select(
        *DOCUMENT_FIELDS, *(F.when(F.col(f"allow_{field}"), F.col(field)).alias(field) for field in PRESENTATION),
    )
    by_topic = catalog_members(members, catalog)
    links = [(topic, *document_key(row)) for topic, refs in by_topic.items() for row in refs.values()]
    bridge = spark.createDataFrame(links, ", ".join(f"{key} string" for key in KEYS["topic_documents"]))
    event_rows = []
    event_generation = catalog["event_generation"]
    for row in catalog["topic_events"]:
        topic = row["topic_id"]
        expected = by_topic[topic]
        evidence = [document_key(expected[member_ref(ref)]) for ref in row["evidence"]]
        if (event_generation is None or row["event_generation"] != event_generation
                or not evidence or len(set(evidence)) != len(evidence)):
            raise ValueError("Topic Event link does not bind exact Catalog evidence")
        event_rows.append((topic, event_generation, row["event_id"], evidence))
    events = spark.createDataFrame(event_rows,
        "topic_id string, event_generation string, event_id string, "
        "evidence array<struct<dataset:string,source:string,doc_id:string,revision_id:string>>")
    return {"documents": documents, "topic_documents": bridge, "topic_events": events}, {
        "documents": len(members), "topic_documents": len(links), "topic_events": len(event_rows),
    }


def spark_rows(frame, name):
    rows = frame.orderBy(*KEYS[name]).select(F.to_json(F.struct("*"), SPARK_JSON).alias("row"))
    return (json.loads(item.row) for item in rows.toLocalIterator())


def local_rows(stage, table):
    with (stage / f"{table}.jsonl").open("rb") as stream:
        yield from (json.loads(line) for line in stream)


def validate_core(stage, generation, dataset, catalog):
    topics = {row["topic_id"]: (row["status"], row["catalog_document_count"])
              for row in local_rows(stage, "topics")}
    if topics != {row["topic_id"]: (row["status"], row["eligible_count"]) for row in catalog["topics"]}:
        raise ValueError("Serving Topics differ from the pinned Catalog")
    windows = {row["topic_window_id"]: row["topic_id"] for row in local_rows(stage, "topic_windows")}
    corpus = {row["window_start"] for row in local_rows(stage, "corpus_windows")}
    if any(topic not in topics for topic in windows.values()):
        raise ValueError("Unknown Topic in G01 window")
    for name in ("topic_window_sources", "topic_window_publishers", "topic_latest_windows"):
        if any(row["topic_window_id"] not in windows for row in local_rows(stage, name)):
            raise ValueError("Unknown G01 Topic window")
    for name in ("corpus_window_sources", "corpus_window_publishers"):
        if any(row["window_start"] not in corpus for row in local_rows(stage, name)):
            raise ValueError("Unknown G01 corpus window")
    for name in gold.TABLES:
        if any(row["generation_id"] != generation or row["dataset"] != dataset for row in local_rows(stage, name)):
            raise ValueError("G01 table row belongs to another generation")
    return set(topics)


def validate_industry(stage, generation, dataset, topic_ids, industry_generation):
    for name in INDUSTRY_KEYS:
        if any(row["topic_gold_generation"] != generation or row["generation_id"] != industry_generation
               or row["dataset"] != dataset for row in local_rows(stage, name)):
            raise ValueError("I01 table row belongs to another generation")

    if {row["topic_id"] for row in local_rows(stage, "topic_industry_status")} != topic_ids:
        raise ValueError("I01 does not cover the same Topics as G01")
    memberships = {(row["topic_id"], *document_key(row)) for row in local_rows(stage, "topic_documents")}
    mapped = {(row["topic_id"], row["industry_code"]) for row in local_rows(stage, "topic_industries")}
    for row in local_rows(stage, "topic_industry_evidence"):
        if ((row["topic_id"], row["industry_code"]) not in mapped
                or (row["topic_id"], *document_key(row)) not in memberships):
            raise ValueError("I01 evidence is not an exact member revision")
    nodes = {(row["topic_id"], row["industry_code"]) for row in local_rows(stage, "topic_industry_nodes")}
    edges = {}
    for row in local_rows(stage, "topic_industry_edges"):
        topic, supplier, user = row["topic_id"], row["supplier_code"], row["using_code"]
        if (topic, supplier) not in nodes or (topic, user) not in nodes:
            raise ValueError("I01 edge references a missing node")
        edges[(topic, row["cell"])] = (supplier, user)
    for row in local_rows(stage, "topic_industry_paths"):
        codes, cells = row["path_codes"], row["cells"]
        segments = list(zip(codes, codes[1:]))
        if (row["direction"] not in ("demand_upstream", "supply_downstream", "within_industry")
                or len(cells) != row["hop_count"] or len(segments) != len(cells)
                or any(edges.get((row["topic_id"], cell)) != segment for cell, segment in zip(cells, segments))):
            raise ValueError("I01 route differs from its pinned edges")


def project(spark, authority, stage, generation, parent, industry_source, rights, pinned):
    started = perf_counter()
    gold_dir = authority.gold_dir / "generations" / generation
    gold_meta = gold.read_generation(authority.gold_dir, generation)["tables"]
    gold_frames = {name: spark.read.parquet(str(gold_dir / name)) for name in gold.TABLES}
    batches, members, catalog = pinned
    extra, counts = relations(spark, authority, parent, batches, members, catalog, rights)
    latest = Window.partitionBy("topic_id").orderBy(F.desc("window_start"), F.desc("topic_window_id"))
    extra["topic_latest_windows"] = (gold_frames["topic_windows"].withColumn("_ordinal", F.row_number().over(latest))
                                     .where("_ordinal = 1").drop("_ordinal"))
    frames = {**gold_frames, **extra}
    counts.update({name: meta["row_count"] for name, meta in gold_meta.items()})
    planning_seconds = perf_counter() - started
    started = perf_counter()
    result = {name: stage_table(stage, name, spark_rows(frame, name)) for name, frame in frames.items()}
    if any(result[name]["count"] != count for name, count in counts.items()):
        raise ValueError("Serving projection is incomplete for the pinned population")
    dataset = parent["dataset"]
    topic_ids = validate_core(stage, generation, dataset, catalog)
    if industry_source is not None:
        try:
            manifest = industry.read_generation(industry_source.parent.parent, industry_source.name)
            for name in INDUSTRY_KEYS:
                frame = spark.read.parquet(str(industry_source / name))
                result[name] = stage_table(stage, name, spark_rows(frame, name))
                if result[name]["count"] != manifest["tables"][name]["row_count"]:
                    raise ValueError("I01 projection is incomplete")
            validate_industry(stage, generation, dataset, topic_ids, industry_source.name)
        except PermissionError as error:
            raise OptionalFeatureChanged("industry", "unavailable") from error
        except (*INVALID, PySparkException) as error:
            raise OptionalFeatureChanged("industry", "corrupt") from error
    return result, {"spark_planning_seconds": planning_seconds,
                    "spark_stream_and_jsonl_seconds": perf_counter() - started}


def publish_read_model(spark, authority, root: Path, generation: str, *,
                       industry_generation: str | None = None, search_publication: str | None = None) -> dict:
    parent, common = authority.parent(generation)
    protected = [authority.gold_dir, authority.inputs.silver, *collection_paths(authority.inputs.collections, common["dataset"]),
                 authority.inputs.catalog.root,
                 authority.inputs.source.root, *authority.inputs.source.legacy_policy_paths]
    if authority.industry_location is not None:
        protected += [authority.industry_location.profile, authority.industry_location.captures]
    if authority.search_location is not None:
        protected += [authority.search_location.root, *authority.search_location.snapshots]
    if any(root.resolve().is_relative_to(path.resolve()) or path.resolve().is_relative_to(root.resolve())
           for path in protected):
        raise ValueError("Topic Serving needs a separate publication root")
    pinned = authority.pinned(parent)

    def search_source(rights, exact, *, verify_population=False):
        found = authority.search(generation, parent, exact, verify_population=verify_population)
        if found is not None:
            validate_search_rights(found[1], parent, rights, pinned[1])
        return found

    industry_state, _ = feature_state(lambda: authority.industry(generation, parent, industry_generation))
    with authority.guard(generation, parent, active=authority.active) as initial_rights:
        pass
    search_state, _ = feature_state(lambda: search_source(initial_rights, search_publication, verify_population=True))
    features = {"industry": industry_state, "search": search_state}
    measurements = {}
    projected_display = []

    def prepare(stage):
        selected = features["industry"]["reference"]
        industry_source = (authority.industry_location.profile / "generations" / selected["generation"]
                           if selected else None)
        tables, metrics = project(spark, authority, stage, generation, parent, industry_source, initial_rights, pinned)
        measurements.update(metrics)
        projected_display[:] = [
            row for row in local_rows(stage, "documents") if any(row[field] is not None for field in PRESENTATION)
        ]
        return tables

    def verify_feature(name, action):
        selected = features[name]["reference"]
        if selected is None:
            return
        state, _ = feature_state(action)
        if state["state"] != "ready":
            raise OptionalFeatureChanged(name, "corrupt" if state["state"] == "not_ready" else state["state"])
        if digest(selected) != digest(state["reference"]):
            raise OptionalFeatureChanged(name, "corrupt")

    @contextmanager
    def guard(identity):
        restored, candidate = authority.parent(generation)
        if digest(candidate) != digest(identity["parent"]):
            raise ValueError("G01 binding changed during Serving projection")
        authority.pinned(restored)
        with authority.publication_guard(generation, restored, active=authority.active) as (current, check_time):
            now = datetime.now(UTC)
            for row in projected_display:
                if any(row[field] is not None and not display_allowed(current, row, field, now)
                       for field in PRESENTATION):
                    raise PermissionError("Serving display eligibility expired during projection")
            verify_feature("industry", lambda: authority.industry(
                generation, restored, features["industry"]["reference"]["generation"],
            ))
            verify_feature("search", lambda: search_source(current, features["search"]["reference"]["publication"]))
            yield check_time

    while True:
        try:
            result = publish(authority.directory(root), common, features, prepare, guard)
            return {**result, **measurements, "features": {key: item["state"] for key, item in features.items()}}
        except OptionalFeatureChanged as error:
            # Each retry removes one independent optional source; a core failure still propagates.
            if features[error.name]["state"] != "ready":
                raise
            features[error.name] = binding(error.state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_scope_arguments(parser)
    parser.add_argument("--serving-root", required=True, type=Path)
    parser.add_argument("--industry-profile", type=Path)
    parser.add_argument("--industry-captures", type=Path)
    parser.add_argument("--industry-generation")
    parser.add_argument("--search-root", type=Path)
    parser.add_argument("--search-snapshot", action="append", type=Path, default=[])
    parser.add_argument("--search-publication")
    args = parser.parse_args()
    if bool(args.industry_profile) != bool(args.industry_captures):
        parser.error("Provide both the I01 profile and its captures")
    if args.search_snapshot and not args.search_root:
        parser.error("Provide the F01 root with its original snapshot paths")
    scope = scope_from_arguments(args)
    authority = Authority(scope.inputs, scope.parent_dir, scope.mode, scope.active,
                          IndustryLocation(args.industry_profile, args.industry_captures) if args.industry_profile else None,
                          SearchLocation(args.search_root, tuple(args.search_snapshot)) if args.search_root else None)
    spark = SparkSession.builder.appName("nabi-topic-serving").getOrCreate()
    try:
        result = publish_read_model(spark, authority, args.serving_root, scope.parent_generation,
                                    industry_generation=args.industry_generation, search_publication=args.search_publication)
        print(json.dumps(result, sort_keys=True))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
