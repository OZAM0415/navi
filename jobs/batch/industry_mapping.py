"""Publish an industry Gold generation pinned to events and trend Gold."""
import argparse
import hashlib
import json
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession, functions as F

from analysis.event_catalog import CatalogStore
from analysis.events import Catalog, EmbeddingSpace, Policy, digest
from analysis.industry import TradeTable, load_trade_table
from analysis.industry_mapping import (
    ALGORITHM, CLASSIFICATION, LIMITATIONS, Profile, mapping_rows, path_rows, read_profiles, table_evidence,
)
from jobs.batch.gold import publish, read_current

TABLES = ("event_industries", "industry_paths", "industry_edges", "industry_nodes")
MAPPING_SCHEMA = """
    event_id STRING, doc_id STRING, revision_id STRING, mapping_status STRING, profile_count INT,
    official_product_count INT, industry_code STRING, industry_name STRING, relevance_score DOUBLE,
    rank INT, description STRING, description_ref STRING
"""
PATH_SCHEMA = """
    industry_code STRING, direction STRING, hop_count INT, path_codes ARRAY<STRING>, route_id STRING,
    links ARRAY<STRUCT<supplier_code:STRING,using_code:STRING,amount_million_krw:LONG,cell:STRING>>
"""


def build_outputs(
    gold_events: DataFrame, catalog: Catalog, table: TradeTable, profiles: dict[str, Profile],
    catalog_generation: str, gold_generation: str, min_score: float, max_matches: int, max_hops: int,
) -> tuple[DataFrame, DataFrame, DataFrame, DataFrame]:
    spark = gold_events.sparkSession
    summaries = list(mapping_rows(catalog, table, profiles, min_score, max_matches))
    candidates = spark.createDataFrame(summaries, MAPPING_SCHEMA)
    expected = candidates.select("event_id").distinct()
    gold_ids = gold_events.select("event_id")
    mismatched = gold_events.where(
        ~F.col("generation_id").eqNullSafe(F.lit(gold_generation))
        | ~F.col("catalog_generation").eqNullSafe(F.lit(catalog_generation))
        | ~F.col("dataset").eqNullSafe(F.lit(catalog.space.dataset))
    ).select("event_id")
    duplicates = gold_ids.groupBy("event_id").count().where("count > 1").select("event_id")
    inconsistent = (mismatched.union(duplicates).union(gold_ids.join(expected, "event_id", "left_anti"))
                    .union(expected.join(gold_ids, "event_id", "left_anti")))
    if inconsistent.limit(1).count():
        raise ValueError("Gold events and the pinned catalog generation are inconsistent")

    mappings = gold_ids.join(candidates, "event_id", "inner")
    anchors = {row["industry_code"] for row in summaries if row["mapping_status"] == "mapped"}
    routes = spark.createDataFrame(list(path_rows(table, anchors, max_hops)), PATH_SCHEMA)
    hits = mappings.where("mapping_status = 'mapped'").select("event_id", "industry_code")
    paths = hits.join(routes, "industry_code", "inner").withColumnRenamed("industry_code", "anchor_industry_code")

    # Each source cell becomes one directed edge per event even if several routes use it.
    edges = paths.select("event_id", F.explode("links").alias("edge")).select("event_id", "edge.*").distinct()
    vertices = (
        edges.select("event_id", F.col("supplier_code").alias("industry_code"))
        .union(edges.select("event_id", F.col("using_code").alias("industry_code")))
        .union(hits).distinct()
    )
    products = spark.createDataFrame([(product.code, product.name) for product in table.products],
                                    "industry_code STRING, industry_name STRING")
    nodes = vertices.join(products, "industry_code", "inner").join(
        hits.withColumn("is_mapped", F.lit(True)), ["event_id", "industry_code"], "left",
    ).fillna({"is_mapped": False})
    return mappings, paths, edges, nodes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("gold-root", "catalog-root", "output-root", "workbook", "profiles", "space", "event-policy"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--min-score", type=float, required=True)
    parser.add_argument("--max-matches", type=int, required=True)
    parser.add_argument("--max-hops", type=int, choices=(1, 2), default=2)
    parser.add_argument("--explain", action="store_true")
    args = parser.parse_args()

    roots = [path.resolve() for path in (args.output_root, args.gold_root, args.catalog_root)]
    if any(roots[0].is_relative_to(other) or other.is_relative_to(roots[0]) for other in roots[1:]):
        parser.error("Industry output must be separate from Gold and the event catalog")
    gold = read_current(roots[1])
    if gold is None:
        parser.error("A committed trend Gold generation is required")
    gold_generation = gold["generation"]
    catalog_generation = gold["identity"]["catalog_generation"]
    space = EmbeddingSpace(**json.loads(args.space.read_bytes()))
    if space.dataset != "mock" or gold["identity"]["dataset"] != space.dataset:
        parser.error("Only synthetic inputs in the same Gold dataset are enabled")
    policy = Policy(**json.loads(args.event_policy.read_bytes()))
    catalog = CatalogStore(roots[2], space, policy).read_generation(catalog_generation)
    table = load_trade_table(args.workbook)
    profile_data = args.profiles.read_bytes()
    profiles = read_profiles(profile_data, table, space)
    evidence = table_evidence(table)
    settings = {
        "mapping_algorithm_version": ALGORITHM, "classification": CLASSIFICATION, "embedding_space": vars(space),
        "table": evidence, "profiles_sha256": hashlib.sha256(profile_data).hexdigest(), "min_score": args.min_score,
        "max_matches": args.max_matches, "max_hops": args.max_hops, "limitations": list(LIMITATIONS),
        "gold_settings_id": gold["identity"]["settings_id"],
    }
    identity = {
        **settings, "analysis_as_of": gold["identity"]["analysis_as_of"],
        "gold_generation": gold_generation, "catalog_generation": catalog_generation,
    }
    session = SparkSession.builder.appName("nabi-event-industry-mapping").getOrCreate()
    session.conf.set("spark.sql.session.timeZone", "UTC")
    try:
        events = session.read.parquet(str(roots[1] / "generations" / gold_generation / "events"))
        outputs = build_outputs(events, catalog, table, profiles, catalog_generation, gold_generation,
                                args.min_score, args.max_matches, args.max_hops)
        if args.explain:
            outputs[1].explain(mode="formatted")

        def write(path: Path, generation: str) -> None:
            references = {
                "schema_version": 1, "analysis_generation": generation, "gold_generation": gold_generation,
                "catalog_generation": catalog_generation, "mapping_algorithm_version": ALGORITHM,
                "classification": CLASSIFICATION, **evidence,
            }
            for name, output in zip(TABLES, outputs, strict=True):
                output.withColumns({key: F.lit(value) for key, value in references.items()}).withColumn(
                    "limitations", F.array(*map(F.lit, LIMITATIONS)),
                ).write.parquet(str(path / name))

        result = publish(roots[0] / "v1" / digest(settings), identity, write, tables=TABLES)
        print(json.dumps({"event": "industry_gold_complete", **result}, sort_keys=True), flush=True)
    finally:
        session.stop()


if __name__ == "__main__":
    main()
