"""Capture local industry inputs, then publish or read a pinned Topic Industry Gold."""
import argparse
import fcntl
import json
import time
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, functions as F

from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, digest, utc
from analysis.industry import TradeTable, load_trade_table
from analysis.industry_mapping import CLASSIFICATION, table_evidence
from analysis.search_contract import HASH, fsync_directory
from analysis.source_rights import RightsSnapshot, RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topic_industry_mapping import ALGORITHM, IndustrySettings, ProfileSet, load_profile_set
from analysis.topics import TopicDocument, load_policy
from jobs.batch import topic_gold_publication as upstream
from jobs.batch import topic_industry_publication as publication
from jobs.batch.topic_gold import generation_identity
from jobs.batch.topic_gold_inputs import Inputs, current_rights, instant, json_file, pinned_inputs
from jobs.batch.topic_industry_mapping import KEYS, build_outputs
from jobs.batch.topic_input import TopicInputs, decisions
from jobs.batch.topic_trends import REVISION_KEY, duplicate_keys
from jobs.batch.trends import read_current_documents
from jobs.streaming.topic_assignment import load_space, require_separate

APPROVED_BOK_SHA256 = "52ead6419ade844a6db720885bf8ef9e8212f73b3459f9cb6174879a1c2b3858"

TABLE_COLUMNS = {
    "topic_industry_status": (
        "mapping_status string, reason_code string, eligible_document_count bigint, profile_count int, "
        "official_product_count int, candidate_count int, mapped_count int"
    ),
    "topic_industries": "industry_code string, profile_version string, description_ref string, relevance_score double, rank int",
    "topic_industry_evidence": (
        "industry_code string, source string, doc_id string, revision_id string, embedding_key string, vector_sha256 string, "
        "analysis_decision_id string, document_relevance_score double, evidence_rank int"
    ),
    "topic_industry_nodes": "industry_code string, industry_name string, is_mapped boolean",
    "topic_industry_edges": "source_sha256 string, cell string, supplier_code string, using_code string, amount_million_krw bigint",
    "topic_industry_paths": (
        "route_id string, anchor_industry_code string, direction string, hop_count int, "
        "path_codes array<string>, cells array<string>"
    ),
}
COMMON_COLUMNS = "schema_version int, dataset string, generation_id string, topic_gold_generation string"


@dataclass(frozen=True)
class Assets:
    table: TradeTable
    profiles: ProfileSet
    settings: IndustrySettings

    def reference(self) -> dict:
        return {
            "algorithm": ALGORITHM, "settings": asdict(self.settings), "classification": CLASSIFICATION,
            "table": table_evidence(self.table),
            "profiles": {
                "version": self.profiles.version, "sha256": self.profiles.sha256,
                "generation_method": self.profiles.generation_method,
                "official_product_count": len(self.table.products), "profile_count": len(self.profiles.profiles),
                "description_refs": {code: profile.description_ref for code, profile in self.profiles.profiles.items()},
            },
        }


def load_assets(workbook: Path, profiles: Path, settings: Path, space: EmbeddingSpace) -> Assets:
    table = load_trade_table(workbook)
    if table.source_sha256 != APPROVED_BOK_SHA256:
        raise ValueError("BOK workbook checksum does not match the registered official source")
    return Assets(table, load_profile_set(profiles.read_bytes(), table, space), IndustrySettings(**json_file(settings)))


def capture_assets(root: Path, assets: Assets, space: EmbeddingSpace) -> Path:
    record = {"schema_version": 1, "available_at": utc(datetime.now(UTC).isoformat()),
              "space": asdict(space), "industry_inputs": assets.reference()}
    upstream.private_directory(root)
    path = root / f"{digest(record)}.json"
    atomic_json(path, record)
    fsync_directory(root)
    return path


def read_asset_capture(path: Path, assets: Assets, space: EmbeddingSpace) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a local industry input capture")
    record = json_file(path)
    if (path.name != f"{digest(record)}.json" or record["schema_version"] != 1
            or record["space"] != asdict(space) or record["industry_inputs"] != assets.reference()
            or instant(record["available_at"]) > datetime.now(UTC)):
        raise ValueError("Industry input capture, profile or configuration checksum mismatch")
    return record


def verify_availability(parent: dict, capture: dict) -> None:
    if parent["analysis_mode"] == "pit" and instant(capture["available_at"]) > instant(parent["input_as_of"]):
        raise ValueError("Industry PIT evidence was unavailable at the pinned G01 input cutoff")


def read_parent(directory: Path, generation: str, mode: str, active: bool) -> dict:
    parent = upstream.read_generation(directory, generation)["identity"]
    namespace = "active" if active else mode
    expected = ("v1", "mock", namespace, parent["settings_id"])
    if (tuple(directory.parts[-4:]) != expected
            or parent != generation_identity(parent["input_capture"], mode, active)):
        raise ValueError("Topic Gold generation, profile or mode mismatch")
    return parent


def industry_scope(parent: dict, industry_inputs: dict, active: bool) -> dict:
    return {
        "namespace": "active" if active else parent["analysis_mode"],
        "topic_gold_settings_id": parent["settings_id"],
        "embedding_space": parent["input_capture"]["embedding_space"],
        "industry_inputs": industry_inputs,
    }


def generation_identity_for(
    parent: dict, parent_generation: str, capture: dict, active: bool,
) -> dict:
    verify_availability(parent, capture)
    input_capture = parent["input_capture"]
    return {
        "contract_version": 1, "dataset": "mock", "analysis_scope": "catalog_membership",
        **industry_scope(parent, capture["industry_inputs"], active),
        "analysis_mode": parent["analysis_mode"], "analysis_as_of": parent["analysis_as_of"],
        "input_as_of": parent["input_as_of"], "topic_gold_generation": parent_generation,
        "topic_gold_capture_sha256": parent["input_capture_sha256"],
        "topic_catalog_generation": input_capture["topic_catalog_generation"],
        "topic_input_generation": input_capture["topic_input_generation"],
        "silver_snapshot": input_capture["silver_snapshot"], "coverage_snapshot": input_capture["coverage_snapshot"],
        "rights_generation": input_capture["rights_generation"],
        "topic_policy_key": input_capture["topic_policy_key"], "industry_capture_sha256": digest(capture),
        "industry_available_at": capture["available_at"],
    }


def output_profile(root: Path, identity: dict) -> Path:
    settings_id = digest([identity["topic_gold_settings_id"], identity["embedding_space"], identity["industry_inputs"]])
    return root / "v1" / "mock" / identity["namespace"] / settings_id


@contextmanager
def guard_generation(
    inputs: Inputs, parent_dir: Path, parent: dict, identity: dict, *, parent_generation: str, active: bool,
    assets: Assets, capture_root: Path,
):
    capture_hash = identity["industry_capture_sha256"]
    if not isinstance(capture_hash, str) or not HASH.fullmatch(capture_hash):
        raise ValueError("Invalid industry capture identity")
    capture = read_asset_capture(capture_root / f"{capture_hash}.json", assets, inputs.source.space)
    if identity != generation_identity_for(parent, parent_generation, capture, active):
        raise ValueError("Industry generation does not match the requested G01 generation and inputs")
    with ExitStack() as locks:
        if active:
            # G01 takes its own writer lock before the upstream locks. Match that order.
            handle = locks.enter_context((parent_dir / ".writer.lock").open("rb"))
            fcntl.flock(handle.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            if upstream.pointer(parent_dir)[0] != parent_generation:
                raise ValueError("Active G01 generation changed before Topic industry publication or reading")
        locks.enter_context(current_rights(inputs, parent, exact_head=active))
        yield


def validate_vectors(path: Path, space: EmbeddingSpace, members: list[dict], snapshot: dict) -> None:
    rights = RightsSnapshot.parse(snapshot["rights"])
    at = instant(snapshot["input_as_of"])
    with path.open("rb") as stream:
        for member, line in zip(members, stream, strict=True):
            blob = json.loads(line)
            authorization = decisions(rights, member, at)
            if (blob["embedding_key"] != member["embedding_key"] or authorization is None
                    or authorization != member["decisions"]):
                raise ValueError("Invalid pinned vector reference or historical analysis rights")
            TopicDocument.from_input(space, member, blob["vector"])


def validate_links(tables: dict[str, DataFrame], table: TradeTable) -> None:
    mapped = tables["topic_industries"]
    evidence = tables["topic_industry_evidence"]
    paths, edges, nodes = (tables[f"topic_industry_{name}"] for name in ("paths", "edges", "nodes"))
    hits = mapped.select("topic_id", "industry_code")
    mapping_key = ["topic_id", "industry_code"]
    expected = tables["topic_industry_status"].select("topic_id", "mapped_count")
    counts = hits.groupBy("topic_id").count().withColumnRenamed("count", "actual")
    if expected.join(counts, "topic_id", "full").fillna({"actual": 0}).where(
        F.col("mapped_count").isNull() | (F.col("mapped_count") != F.col("actual"))
    ).take(1):
        raise ValueError("Topic industry status and mapping counts disagree")
    evidence_counts = evidence.groupBy(*mapping_key).count()
    graph_codes = nodes.select(*mapping_key)
    endpoints = (edges.select("topic_id", F.col("supplier_code").alias("industry_code"))
                 .union(edges.select("topic_id", F.col("using_code").alias("industry_code"))))
    if paths.where(
        ~F.col("hop_count").isin(1, 2)
        | (F.size("path_codes") != F.col("hop_count") + 1) | (F.size("cells") != F.col("hop_count"))
        | F.exists("path_codes", lambda code: code.isNull()) | F.exists("cells", lambda cell: cell.isNull())
        | ((F.col("hop_count") == 2) & (F.size(F.array_distinct("path_codes")) != 3))
        | ~(
            ((F.col("direction") == "supply_downstream") & (F.col("anchor_industry_code") == F.get("path_codes", 0))
             & (F.get("path_codes", 0) != F.get("path_codes", -1 + F.size("path_codes"))))
            | ((F.col("direction") == "demand_upstream")
               & (F.col("anchor_industry_code") == F.get("path_codes", -1 + F.size("path_codes")))
               & (F.get("path_codes", 0) != F.get("path_codes", -1 + F.size("path_codes"))))
            | ((F.col("direction") == "within_industry") & (F.col("hop_count") == 1)
               & (F.get("path_codes", 0) == F.get("path_codes", 1))
               & (F.col("anchor_industry_code") == F.get("path_codes", 0)))
        )
    ).take(1):
        raise ValueError("Invalid Topic industry traversal direction or hops")
    official = edges.sparkSession.createDataFrame(
        [(table.source_sha256, item.cell, item.supplier_code, item.using_code, item.amount_million_krw)
         for item in table.transactions if item.amount_million_krw != 0],
        "source_sha256 string, cell string, supplier_code string, using_code string, amount_million_krw long",
    )
    expanded = paths.select("topic_id", "path_codes", F.posexplode("cells").alias("position", "cell")).select(
        "topic_id", "cell", F.get("path_codes", F.col("position")).alias("supplier_code"),
        F.get("path_codes", F.col("position") + 1).alias("using_code"),
    )
    for frame in (
        hits.join(evidence_counts.where("count = 1"), mapping_key, "left_anti"),
        evidence.join(hits, mapping_key, "left_anti"),
        nodes.where("is_mapped").join(hits, mapping_key, "left_anti"),
        hits.join(nodes.where("is_mapped"), mapping_key, "left_anti"),
        endpoints.join(graph_codes, mapping_key, "left_anti"),
        expanded.join(edges, ["topic_id", "cell", "supplier_code", "using_code"], "left_anti"),
        edges.join(F.broadcast(official), official.columns, "left_anti"),
        paths.select("topic_id", F.col("anchor_industry_code").alias("industry_code"))
        .join(hits, mapping_key, "left_anti"),
    ):
        if frame.take(1):
            raise ValueError("Topic industry evidence, node, edge or path reference is invalid")


def write_output(
    spark: SparkSession, frames: dict[str, DataFrame], stage: Path, generation: str, parent_generation: str,
    trade_table: TradeTable,
) -> dict:
    written, metadata = {}, {}
    for table, frame in frames.items():
        started = time.monotonic()
        schema = spark.createDataFrame([], "topic_id string, " + TABLE_COLUMNS[table] + ", " + COMMON_COLUMNS).schema
        output = frame.withColumns({
            "schema_version": F.lit(1), "dataset": F.lit("mock"), "generation_id": F.lit(generation),
            "topic_gold_generation": F.lit(parent_generation),
        }).select(*schema.fieldNames())
        path = str(stage / table)
        output.write.parquet(path)
        loaded = spark.read.parquet(path)
        if loaded.dtypes != output.dtypes or loaded.dtypes != [(field.name, field.dataType.simpleString()) for field in schema]:
            raise ValueError(f"Unexpected Topic industry schema: {table}")
        required = [F.count(column).alias(column) for column in loaded.columns if column != "reason_code"]
        stats = loaded.agg(F.count("*").alias("_rows"), *required).first().asDict()
        row_count = stats.pop("_rows")
        if any(count != row_count for count in stats.values()) or duplicate_keys(loaded, KEYS[table]).take(1):
            raise ValueError(f"Null required field or duplicate Topic industry key: {table}")
        written[table] = loaded
        metadata[table] = {"schema": loaded.schema.jsonValue(), "row_count": row_count}
        print(json.dumps({"event": "topic_industry_table", "table": table, "rows": row_count,
                          "seconds": round(time.monotonic() - started, 6)}), flush=True)
    validate_links(written, trade_table)
    return metadata


def run(
    spark: SparkSession, inputs: Inputs, assets: Assets, capture_path: Path, parent_dir: Path, parent_generation: str,
    root: Path, *, mode: str, active: bool = False, explain: bool = False,
) -> dict:
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    parent = read_parent(parent_dir, parent_generation, mode, active)
    capture = read_asset_capture(capture_path, assets, inputs.source.space)
    identity = generation_identity_for(parent, parent_generation, capture, active)

    def guard(item):
        return guard_generation(inputs, parent_dir, parent, item, parent_generation=parent_generation,
                                active=active, assets=assets, capture_root=capture_path.parent)

    with guard(identity):
        pass
    snapshot = parent["input_capture"]
    batches, members, catalog = pinned_inputs(inputs, snapshot)
    vectors_path = inputs.source.root / "generations" / snapshot["topic_input_generation"] / "vectors.jsonl"
    validate_vectors(vectors_path, inputs.source.space, members, snapshot)
    cached = []

    def cache(frame):
        cached.append(frame.persist())
        return frame

    def write(stage, generation):
        pinned_topics = spark.read.parquet(str(parent_dir / "generations" / parent_generation / "topics"))
        latest = cache(read_current_documents(spark, inputs.silver, batches=batches,
                                               observed_through=instant(snapshot["silver_as_of"]))
                       .where("is_mock").withColumn("dataset", F.lit("mock")).select(*REVISION_KEY))
        vectors = cache(spark.read.schema("embedding_key string, vector array<double>").json(str(vectors_path)))
        frames = build_outputs(pinned_topics, latest, vectors, catalog, members, parent_generation,
                               assets.table, assets.profiles, assets.settings, cache=cache, explain=explain)
        metadata = write_output(spark, frames, stage, generation, parent_generation, assets.table)
        metrics = frames["topic_industry_paths"].groupBy("hop_count").count().collect()
        print(json.dumps({"event": "topic_industry_graph", "hop_rows": {str(row.hop_count): row["count"] for row in metrics},
                          "edges_before_distinct": sum(row.hop_count * row["count"] for row in metrics),
                          "unique_edges": metadata["topic_industry_edges"]["row_count"]}), flush=True)
        return metadata

    try:
        return publication.publish(output_profile(root, identity), identity, write, guard)
    finally:
        for frame in reversed(cached):
            frame.unpersist()


def read_result(
    inputs: Inputs, assets: Assets, capture_root: Path, parent_dir: Path, parent_generation: str, root: Path,
    *, mode: str, active: bool = False, industry_generation: str | None = None, exact_capture: Path | None = None,
) -> dict | None:
    parent = read_parent(parent_dir, parent_generation, mode, active)
    pinned_inputs(inputs, parent["input_capture"])
    profile = output_profile(root, industry_scope(parent, assets.reference(), active))
    if capture_root.is_symlink() or any(path.is_symlink() for path in (profile, *profile.parents[:3])):
        raise ValueError("Expected local Topic industry profile and capture directories")

    def guard(item):
        return guard_generation(inputs, parent_dir, parent, item, parent_generation=parent_generation,
                                active=active, assets=assets, capture_root=capture_root)

    if exact_capture is not None:
        if exact_capture.parent.resolve() != capture_root.resolve():
            raise ValueError("Exact industry capture must belong to the requested capture directory")
        try:
            capture = read_asset_capture(exact_capture, assets, inputs.source.space)
            expected = digest(generation_identity_for(parent, parent_generation, capture, active))
        except publication.READ_INVALID:
            return None
        if industry_generation is not None and industry_generation != expected:
            return None
        industry_generation = expected
    if industry_generation is not None:
        return publication.read_exact(profile, industry_generation, guard)
    if active:
        return publication.read_current(profile, guard)
    return publication.read_archived(profile, parent_generation, guard)


def read_current(
    inputs: Inputs, assets: Assets, capture_path: Path, parent_dir: Path, parent_generation: str,
    root: Path, *, mode: str, active: bool = False,
) -> dict | None:
    """Read the eligible result in scope using the supplied capture directory."""
    return read_result(inputs, assets, capture_path.parent, parent_dir, parent_generation, root,
                       mode=mode, active=active)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("capture", "run", "read"):
        command = commands.add_parser(name)
        for option in ("workbook", "profiles", "settings", "space"):
            command.add_argument(f"--{option}", required=True, type=Path)
        if name == "capture":
            command.add_argument("--capture-root", required=True, type=Path)
            continue
        for option in ("silver-root", "collection-root", "input-root", "catalog", "rights", "policy",
                       "topic-gold-profile", "output-root"):
            command.add_argument(f"--{option}", required=True, type=Path)
        command.add_argument("--topic-gold-generation", required=True)
        command.add_argument("--mode", choices=("pit", "backfill"), default="pit")
        command.add_argument("--active", action="store_true")
        if name == "run":
            command.add_argument("--capture", required=True, type=Path)
            command.add_argument("--explain", action="store_true")
        else:
            scope = command.add_mutually_exclusive_group(required=True)
            scope.add_argument("--capture", type=Path, help="Read exactly the generation derived from this capture")
            scope.add_argument("--capture-root", type=Path, help="Validate each eligible candidate's own capture")
            command.add_argument("--industry-generation", help="Read exactly this Topic industry generation")
    args = parser.parse_args()
    space = load_space(args.space)
    assets = load_assets(args.workbook, args.profiles, args.settings, space)
    if args.command == "capture":
        require_separate(args.capture_root, args.workbook, args.profiles, args.settings, args.space)
        path = capture_assets(args.capture_root, assets, space)
        print(json.dumps({"capture": str(path), "capture_sha256": path.stem}))
        return

    inputs = Inputs(args.silver_root.resolve() / "v1" / "mock", args.collection_root.resolve(),
                    TopicInputs(args.input_root, RightsStore(args.rights), space),
                    TopicCatalog(args.catalog, space, load_policy(args.policy)))
    capture_path = args.capture if args.capture is not None else args.capture_root
    try:
        require_separate(args.output_root, inputs.silver, inputs.collections, inputs.source.root, inputs.catalog.root,
                         args.rights, capture_path, args.topic_gold_profile, args.workbook, args.profiles)
        parent_dir = args.topic_gold_profile.resolve()
    except (*publication.INVALID, RuntimeError) as error:
        if args.command != "read":
            raise
        parser.exit(1, json.dumps({"status": "invalid_read_scope", "detail": str(error)}) + "\n")
    flags = {"mode": args.mode, "active": args.active}
    if args.command == "read":
        capture_root = args.capture_root if args.capture_root is not None else args.capture.parent
        try:
            result = read_result(
                inputs, assets, capture_root, parent_dir, args.topic_gold_generation, args.output_root,
                exact_capture=args.capture, industry_generation=args.industry_generation, **flags,
            )
        except publication.READ_INVALID as error:
            parser.exit(1, json.dumps({"status": "invalid_read_scope", "detail": str(error)}) + "\n")
        if result is None:
            parser.exit(1, json.dumps({"status": "unavailable", "topic_gold_generation": args.topic_gold_generation,
                                       "industry_generation": args.industry_generation}) + "\n")
        print(json.dumps(result, sort_keys=True))
        return

    positional = (inputs, assets, args.capture, parent_dir, args.topic_gold_generation, args.output_root)
    spark = SparkSession.builder.appName("nabi-topic-industry-gold").getOrCreate()
    started = time.monotonic()
    try:
        result = run(spark, *positional, **flags, explain=args.explain)
        print(json.dumps({"event": "topic_industry_complete", "seconds": round(time.monotonic() - started, 6), **result}))
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
