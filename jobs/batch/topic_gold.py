"""Capture, aggregate and publish Topic trends on the local filesystem."""
import argparse
import json
import time
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, functions as F

from analysis.events import digest
from analysis.real_preview import topic_source
from analysis.search_contract import checksum
from analysis.source_rights import RightsSnapshot, RightsStore
from analysis.source_scope import captured_eligibility, permits
from analysis.topic_catalog import TopicCatalog
from analysis.topics import load_policy, load_space
from jobs.batch import topic_gold_publication as publication
from jobs.batch.topic_gold_inputs import (
    Inputs, PitEvidenceUnavailable, capture_inputs, collection_paths, current_rights, cutoff_for_capture, generation_identity, instant, json_file,
    member_ref, permitted,
    pinned_inputs, read_capture, scoring_settings, window_bounds,
)
from jobs.batch.topic_input import TopicInputs
from jobs.batch.topic_trends import DOC_KEY, REVISION_KEY, SOURCE_KEY, build_topic_gold, duplicate_keys
from jobs.batch.trends import window_epoch
from jobs.streaming.bronze_to_silver import read_current_documents
from jobs.streaming.topic_assignment import require_separate

FILE_KEY = ["file_key", "bronze_sha256"]
COVERAGE_EVIDENCE = (
    "source string, window_epoch long, coverage_status string, coverage_generation string, "
    "collection_observed_count long"
)
INPUT_SCHEMA = "dataset string, source string, doc_id string, revision_id string, allow_publisher boolean"


def file_key(column):
    path = F.regexp_replace(column, r"^file:/+", "/")
    return F.url_decode(F.regexp_replace(path, r"\+", "%2B"))


def article_inputs(spark, inputs, snapshot, batches, members, catalog):
    cutoff = instant(snapshot["silver_as_of"])
    dataset = snapshot["dataset"]
    source = topic_source(dataset)
    basis = scoring_settings(snapshot["profile"], dataset).time_basis
    latest = (read_current_documents(spark, inputs.silver, batches=batches, observed_through=cutoff)
              .where(F.col("is_mock") == (dataset == "mock"))
              .withColumn("dataset", F.lit(dataset)).select(
                  *REVISION_KEY, "published_at", "event_time", "event_time_basis", "collected_at", "publisher",
              ))
    lineage = (spark.read.parquet(*(str(batch / "lineage") for batch in batches))
               .withColumn("dataset", F.lit(dataset)).withColumn("file_key", file_key(F.col("bronze_file"))))
    if dataset == "real":
        # The isolated, frozen Silver contains actual observations, but no provider coverage attestations.
        latest = latest.where(F.col("source") == source)
        scope_lineage = lineage.where((F.col("source") == source) & (F.col("collected_at") <= F.lit(cutoff)))
    else:
        scope_ids = spark.createDataFrame(
            [(scope["source"], scope["collection_id"]) for scope in snapshot["scope_collections"]],
            "source string, collection_id string",
        )
        scope_lineage = lineage.join(scope_ids, ["source", "collection_id"], "left_semi")
    scoped = scope_lineage.select(*DOC_KEY).distinct()
    if basis == "collected_at":
        first = scope_lineage.where(F.col("collected_at") <= F.lit(cutoff)).groupBy(*DOC_KEY).agg(
            F.min("collected_at").alias("first_observed"))
        latest = (latest.join(first, DOC_KEY, "left").drop("collected_at")
                  .withColumnRenamed("first_observed", "collected_at"))

    rights = captured_eligibility(snapshot)
    at = instant(snapshot["input_as_of"])
    authorized = [
        (dataset, row["source"], row["doc_id"], row["revision_id"], permitted(rights, row, "publisher", at, dataset))
        for row in members if permitted(rights, row, basis, at, dataset)
    ]
    member_rows = spark.createDataFrame(authorized, INPUT_SCHEMA)
    all_refs = spark.createDataFrame(
        [(dataset, row["source"], row["doc_id"], row["revision_id"]) for row in members],
        "dataset string, source string, doc_id string, revision_id string",
    )
    if all_refs.join(latest, REVISION_KEY, "left_anti").limit(1).count():
        raise ValueError("Topic Input does not match the latest pinned Silver revisions")
    refs = {member_ref(row) for row in members}
    if any(member_ref(row["document"]) not in refs for row in (*catalog["members"], *catalog["pending"])):
        raise ValueError("Topic Catalog document does not match its pinned input")
    institutions = spark.createDataFrame(
        [(source, label, key) for key, mappings in snapshot["profile"].get("publishers", {}).items()
         for source, labels in mappings.items() for label in labels],
        "source string, publisher string, publisher_id string",
    )
    eligible = (latest.join(scoped, DOC_KEY, "left_semi").join(member_rows, REVISION_KEY)
                .join(institutions, ["source", "publisher"], "left")
                .withColumn("publisher_id", F.when(F.col("allow_publisher"), F.col("publisher_id")))
                .drop("allow_publisher", "publisher"))
    membership = spark.createDataFrame([
        (row["topic_id"], dataset, row["document"]["source"], row["document"]["doc_id"], row["document"]["revision_id"])
        for row in catalog["members"]
    ], "topic_id string, dataset string, source string, doc_id string, revision_id string")
    membership = membership.join(eligible.select(*REVISION_KEY), REVISION_KEY, "left_semi")
    topics = spark.createDataFrame(
        [(row["topic_id"], row["status"], row["eligible_count"]) for row in catalog["topics"]],
        "topic_id string, status string, catalog_document_count long",
    )
    return latest, lineage, eligible, topics, membership


def coverage_files(spark, root: Path, items: list[dict]):
    attachments = {}
    for row in items:
        epoch = int(instant(row["window_start"]).timestamp())
        for name, expected in row["files"].items():
            path = (root / name).resolve()
            if not path.is_relative_to(root) or checksum(path) != expected:
                raise ValueError("Coverage Bronze evidence checksum mismatch")
            key = (row["source"], epoch)
            if path in attachments and attachments[path] != key:
                raise ValueError("Coverage file belongs to conflicting analysis windows")
            attachments[path] = key
    paths = sorted(attachments)
    links = spark.createDataFrame(
        [(path.as_uri(), *attachments[path]) for path in paths], "uri string, source string, window_epoch long",
    ).select(file_key(F.col("uri")).alias("file_key"), *SOURCE_KEY)
    return paths, links


def processed_coverage(spark, inputs, snapshot, batches, latest, lineage, eligible):
    dataset = snapshot["dataset"]
    settings = scoring_settings(snapshot["profile"], dataset)
    coverage = snapshot["coverage"]
    for row in coverage:
        configured = snapshot["profile"]["collections"].get(row["source"])
        if (configured != {"scope": row["collection_scope"], "mode": row["mode"]}
                or row["dataset"] != dataset or row["time_basis"] != settings.time_basis
                or (instant(row["window_end"]) - instant(row["window_start"])).total_seconds() != settings.window_seconds
                or int(instant(row["window_start"]).timestamp()) % settings.window_seconds):
            raise ValueError("Coverage range differs from the Topic Gold profile")

    stated = spark.createDataFrame([
        (row["source"], int(instant(row["window_start"]).timestamp()), row["status"],
         row["coverage_generation"], row["observed_count"]) for row in coverage
    ], COVERAGE_EVIDENCE)
    paths, links = coverage_files(spark, inputs.collections, coverage)
    raw = (spark.read.text([str(path) for path in paths]).select(
        file_key(F.input_file_name()).alias("file_key"), F.sha2("value", 256).alias("bronze_sha256"))
        if paths else spark.createDataFrame([], "file_key string, bronze_sha256 string"))
    raw = raw.groupBy(*FILE_KEY).count().withColumnRenamed("count", "collected")
    seen = lineage.join(links.select("file_key"), "file_key", "left_semi")
    silver = seen.groupBy(*FILE_KEY).count().withColumnRenamed("count", "silver")
    quarantine = (spark.read.parquet(*(str(batch / "quarantine") for batch in batches))
                  .withColumn("file_key", file_key(F.col("bronze_file")))
                  .join(links.select("file_key"), "file_key", "left_semi").groupBy(*FILE_KEY).count()
                  .withColumnRenamed("count", "quarantined"))
    rows = (raw.join(silver, FILE_KEY, "full").join(quarantine, FILE_KEY, "full").join(links, "file_key")
            .fillna({"collected": 0, "silver": 0, "quarantined": 0})
            .groupBy(*SOURCE_KEY).agg(
                F.sum("collected").alias("collected_rows"), F.sum("silver").alias("silver_rows"),
                F.sum("quarantined").alias("quarantined_rows"),
                F.count_if(F.col("collected") != F.col("silver") + F.col("quarantined")).alias("unreconciled"),
            ))
    # A matching Bronze hash is a per-row proof. A source-level count alone cannot prove processing.
    expected = seen.join(links.select("file_key", "window_epoch"), "file_key").select(*SOURCE_KEY, "doc_id").distinct()
    eligible_keys = eligible.select(*REVISION_KEY).withColumn("eligible", F.lit(True))
    rights = captured_eligibility(snapshot)
    at = instant(snapshot["input_as_of"])

    def allowed(source, doc_id=None, revision_id=None):
        fields = (("persist_vector", "vector"), ("analyze", "vector"), ("analyze", settings.time_basis))
        return all(permits(rights, dataset, source, doc_id, revision_id, purpose, (field,), at=at)
                   for purpose, field in fields)

    defaults = spark.createDataFrame(
        [(source, allowed(source)) for source in settings.sources], "source string, default_allowed boolean",
    )
    exception_keys = sorted({
        (row["source"], row["doc_id"], row["revision_id"]) for row in (
            rights.policies if isinstance(rights, RightsSnapshot) else ())
        if row["dataset"] == dataset and row["source"] in settings.sources and "doc_id" in row
    })
    exceptions = spark.createDataFrame(
        [(dataset, source, doc_id, revision, allowed(source, doc_id, revision))
         for source, doc_id, revision in exception_keys],
        "dataset string, source string, doc_id string, revision_id string, exception_allowed boolean",
    )
    selected_time = F.col(settings.time_basis)
    if settings.time_basis == "event_time":
        selected_time = F.when(F.col("event_time_basis") == "source_event_time", selected_time)
    dated_latest = latest.select(*REVISION_KEY, selected_time.alias("selected_time"))
    unresolved = (expected.join(dated_latest, ["source", "doc_id"], "left")
                  .join(eligible_keys, REVISION_KEY, "left")
                  .join(exceptions, REVISION_KEY, "left").join(defaults, "source", "left")
                  .withColumn("status", F.when(F.col("eligible"), "eligible")
                              .when(F.col("revision_id").isNull(), "pending")
                              .when(~F.coalesce("exception_allowed", "default_allowed"), "excluded")
                              .otherwise("pending"))
                  .groupBy(*SOURCE_KEY).agg(
                      F.count_if(F.col("status") == "excluded").alias("rights_excluded_documents"),
                      F.count_if(F.col("status") == "pending").alias("embedding_pending_documents"),
                      F.count_if((F.col("status") == "eligible") & F.col("selected_time").isNull())
                      .alias("unresolved_time"),
                  ))
    outside = (eligible.withColumn("window_epoch", window_epoch(F.col(settings.time_basis), settings.window_seconds))
               .select(*SOURCE_KEY, "doc_id").join(expected, [*SOURCE_KEY, "doc_id"], "left_anti")
               .groupBy(*SOURCE_KEY).count().withColumnRenamed("count", "outside_evidence"))
    return (stated.join(rows, SOURCE_KEY, "left").join(unresolved, SOURCE_KEY, "left").join(outside, SOURCE_KEY, "left")
            .fillna({"unreconciled": 0, "outside_evidence": 0})
            .withColumn("processing_status", F.when(
                F.col("coverage_status").isin("source_empty", "filtered_empty") & (F.col("outside_evidence") == 0),
                "complete").when(
                (F.col("coverage_status") == "complete") & (F.col("outside_evidence") == 0)
                & (F.col("collected_rows") > 0) & (F.col("unreconciled") == 0)
                & (F.coalesce(F.col("embedding_pending_documents"), F.lit(0)) == 0)
                & (F.coalesce(F.col("unresolved_time"), F.lit(0)) == 0), "complete").when(
                (F.col("coverage_status") == "complete") & ((F.col("unreconciled") > 0)
                 | (F.col("embedding_pending_documents") > 0) | F.col("collected_rows").isNull()), "pending")
                .otherwise("unknown"))
            .drop("unreconciled", "outside_evidence", "unresolved_time"))


def output_profile(root: Path, identity: dict, active: bool) -> Path:
    namespace = "active" if active else identity["analysis_mode"]
    return root / "v1" / identity["dataset"] / namespace / identity["settings_id"]


def write_output(spark: SparkSession, frames: dict[str, DataFrame], directory: Path, generation: str, dataset: str) -> dict:
    metadata = {}
    for table, frame in frames.items():
        started = time.monotonic()
        output = frame.withColumns({"schema_version": F.lit(1), "dataset": F.lit(dataset),
                                    "generation_id": F.lit(generation)})
        path = str(directory / table)
        output.write.parquet(path)
        loaded = spark.read.parquet(path)
        keys = list(publication.KEYS[table])
        if duplicate_keys(loaded, keys).limit(1).count():
            raise ValueError(f"Duplicate key in Topic Gold table {table}")
        if table == "corpus_windows" and loaded.where(
                (F.col("observed_eligible_documents") != F.col("observed_assigned_documents")
                 + F.col("observed_unassigned_documents"))
                | (F.col("coverage_complete") & (F.col("eligible_document_count") !=
                   F.col("assigned_document_count") + F.col("unassigned_document_count")))).limit(1).count():
            raise ValueError("Unbalanced Topic Gold corpus")
        metadata[table] = {"schema": loaded.schema.jsonValue(), "row_count": loaded.count()}
        print(json.dumps({"event": "topic_gold_table", "table": table, "rows": metadata[table]["row_count"],
                          "seconds": round(time.monotonic() - started, 4)}), flush=True)
    return metadata


def run(spark, inputs: Inputs, snapshot: dict, root: Path, *, mode: str, active: bool = False, explain=False) -> dict:
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    identity = generation_identity(snapshot, mode, active)
    with current_rights(inputs, identity, exact_head=active):
        pass
    batches, members, catalog = pinned_inputs(inputs, snapshot)
    settings = scoring_settings(snapshot["profile"], identity["dataset"])
    _, cutoff = window_bounds(instant(snapshot["analysis_as_of"]), settings)
    cached = []

    def cache(frame):
        cached.append(frame.persist())
        return frame

    def write(directory, generation):
        started = time.monotonic()
        latest, lineage, eligible, topics, membership = article_inputs(spark, inputs, snapshot, batches, members, catalog)
        latest, eligible = cache(latest), cache(eligible)
        coverage = cache(processed_coverage(spark, inputs, snapshot, batches, latest, lineage, eligible))
        profile = snapshot["profile"]
        tables = build_topic_gold(
            eligible, topics, membership, coverage, settings, cutoff,
            {source: conf["scope"] for source, conf in profile["collections"].items()},
            {key: tuple(sources) for key, sources in profile.get("publishers", {}).items()}, cache=cache,
        )
        if explain:
            tables["topic_windows"].explain(mode="formatted")
        print(json.dumps({"event": "topic_gold_inputs", "topic_input_documents": len(members),
                          "membership_rows": len(catalog["members"]),
                          "seconds": round(time.monotonic() - started, 4)}), flush=True)
        return write_output(spark, tables, directory, generation, identity["dataset"])

    try:
        return publication.publish(output_profile(root, identity, active), identity, write,
                                   lambda data: current_rights(inputs, data, exact_head=active))
    finally:
        for frame in reversed(cached):
            frame.unpersist()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("capture", "run", "read"))
    for name in ("silver-root", "collection-root", "input-root", "catalog", "space", "policy"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--rights", type=Path, help=argparse.SUPPRESS)
    for name in ("profile", "capture-root", "capture", "gold-root"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--analysis-as-of", help="A past horizon for a backfill capture")
    parser.add_argument("--mode", choices=("pit", "backfill"), default="pit")
    parser.add_argument("--active", action="store_true")
    parser.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    space = load_space(args.space)
    inputs = Inputs(args.silver_root.resolve() / "v1" / space.dataset, args.collection_root.resolve(),
                    TopicInputs(args.input_root, RightsStore(args.rights) if args.rights else None, space),
                    TopicCatalog(args.catalog, space, load_policy(args.policy)))
    root = args.capture_root if args.command == "capture" else args.gold_root
    if root is None:
        parser.error("Select an output root")
    require_separate(root, inputs.silver, *collection_paths(inputs.collections, space.dataset),
                     inputs.source.root, inputs.catalog.root, args.rights)
    if args.command == "capture":
        if args.profile is None:
            parser.error("Capture requires a profile JSON")
        path = capture_inputs(inputs, json_file(args.profile), root, args.analysis_as_of)
        print(json.dumps({"capture": str(path), "capture_sha256": path.stem}))
        return
    try:
        if args.capture is None:
            raise FileNotFoundError("Select the immutable input capture JSON")
        snapshot = read_capture(args.capture)
        cutoff_for_capture(snapshot, args.mode, args.active)
    except (FileNotFoundError, PitEvidenceUnavailable) as error:
        status = "pit_evidence_unavailable" if args.mode == "pit" else "input_capture_unavailable"
        parser.exit(2, json.dumps({"status": status, "detail": str(error)}) + "\n")
    if args.command == "read":
        identity = generation_identity(snapshot, args.mode, args.active)
        state = publication.read_current(output_profile(root, identity, args.active),
                                         lambda data: current_rights(inputs, data))
        if state is None:
            parser.exit(1, "No currently eligible Topic Gold generation\n")
        print(json.dumps({"generation": state["manifest"]["generation"],
                          "analysis_as_of": state["manifest"]["identity"]["analysis_as_of"],
                          "previous": state["previous"], "stale": state["stale"]}))
        return

    spark = SparkSession.builder.appName("nabi-topic-gold-batch").getOrCreate()
    started = time.monotonic()
    try:
        result = run(spark, inputs, snapshot, root, mode=args.mode, active=args.active, explain=args.explain)
        print(json.dumps({"event": "topic_gold_complete", "seconds": round(time.monotonic() - started, 4), **result}))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
