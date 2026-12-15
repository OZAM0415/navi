"""Build the six Topic industry facts with revision-pinned Spark joins."""
import json
from collections import Counter

from pyspark.sql import DataFrame, Window, functions as F

from analysis.events import digest
from analysis.industry import TradeTable
from analysis.industry_mapping import path_rows
from analysis.real_preview import topic_source
from analysis.topic_industry_mapping import IndustrySettings, ProfileSet, shortlist
from jobs.batch.industry_mapping import PATH_SCHEMA
from jobs.batch.topic_gold_inputs import member_ref
from jobs.batch.topic_industry_publication import EVIDENCE_KEY, KEYS, MAP_KEY, TABLES, TOPIC_KEY
from jobs.batch.topic_trends import DOC_KEY, REVISION_KEY, duplicate_keys



def verified_topics_and_members(catalog: dict, members: list[dict]) -> tuple[list, list]:
    eligible = {member_ref(item): item for item in members}
    if (len(eligible) != len(members) or len({(m["source"], m["doc_id"]) for m in members}) != len(members)
            or len({m["embedding_key"] for m in members}) != len(members)):
        raise ValueError("Duplicate Topic Input document or embedding")
    topics = {row["topic_id"]: row for row in catalog["topics"]}
    if len(topics) != len(catalog["topics"]):
        raise ValueError("Duplicate Catalog Topic")
    links, counts, keys = [], Counter(), set()
    for link in catalog["members"]:
        topic_id = link["topic_id"]
        ref = member_ref(link["document"])
        member = eligible.get(ref)
        key = (topic_id, *ref[:2])
        if topic_id not in topics or member is None or key in keys:
            raise ValueError("Invalid Catalog membership or exact revision reference")
        keys.add(key)
        counts[topic_id] += 1
        if "scope_generation" in member:
            proof = digest([member["scope_generation"], member["dataset"], ref])
        else:
            proof = member["decisions"]["analyze"]["decision_id"]
        links.append((topic_id, member["dataset"], *ref, proof))
    for topic_id, item in topics.items():
        if (item["eligible_count"] != counts[topic_id] or item["status"] not in ("active", "inactive")
                or (item["status"] == "active") != (item["centroid"] is not None)
                or (item["status"] == "active" and not counts[topic_id])):
            raise ValueError("Invalid Catalog Topic state or membership count")
    return [(key, row["status"], counts[key]) for key, row in topics.items()], links


def validate_gold_topics(gold_topics: DataFrame, catalog_topics: DataFrame, generation: str, dataset: str) -> None:
    columns = ["topic_id", "status", "catalog_document_count"]
    listed = gold_topics.select(*columns)
    if (gold_topics.where(~F.col("generation_id").eqNullSafe(F.lit(generation))
                          | ~F.col("dataset").eqNullSafe(F.lit(dataset))).take(1)
            or listed.exceptAll(catalog_topics).unionByName(catalog_topics.exceptAll(listed)).take(1)):
        raise ValueError("Gold Topics differ from the pinned Catalog, dataset or generation")


def build_outputs(
    gold_topics: DataFrame, latest: DataFrame, vectors: DataFrame, catalog: dict, members: list[dict],
    topic_gold_generation: str, table: TradeTable, profiles: ProfileSet, settings: IndustrySettings,
    *, dataset: str = "mock", cache=lambda frame: frame, explain: bool = False,
) -> dict[str, DataFrame]:
    spark = gold_topics.sparkSession
    source = topic_source(dataset)
    if any((row["dataset"], row["source"]) != (dataset, source) for row in members):
        raise ValueError("Industry members differ from the pinned dataset or source")
    topics, links = verified_topics_and_members(catalog, members)
    topic_rows = spark.createDataFrame(topics, "topic_id string, status string, catalog_document_count long")
    validate_gold_topics(gold_topics, topic_rows, topic_gold_generation, dataset)
    member_rows = spark.createDataFrame(links, (
        "topic_id string, dataset string, source string, doc_id string, revision_id string, embedding_key string, "
        "vector_sha256 string, analysis_decision_id string"
    ))
    if (member_rows.join(latest.select(*REVISION_KEY), REVISION_KEY, "left_anti").take(1)
            or duplicate_keys(latest, DOC_KEY).take(1)):
        raise ValueError("Catalog membership differs from latest pinned Silver revisions")
    if (member_rows.join(vectors.select("embedding_key"), "embedding_key", "left_anti").take(1)
            or duplicate_keys(vectors, ["embedding_key"]).take(1)):
        raise ValueError("Topic Input vector key is missing or duplicated")

    candidates = [(topic["topic_id"], code, score) for topic in catalog["topics"]
                  for code, score in shortlist(topic["centroid"], profiles.profiles, settings)]
    candidate_rows = spark.createDataFrame(candidates, "topic_id string, industry_code string, relevance_score double")
    profile_rows = spark.createDataFrame(
        [(code, item.description_ref, list(item.vector)) for code, item in profiles.profiles.items()],
        "industry_code string, description_ref string, profile_vector array<double>",
    )
    comparisons = (candidate_rows.join(member_rows, "topic_id")
                   .join(vectors.select("embedding_key", "vector"), "embedding_key")
                   .join(F.broadcast(profile_rows), "industry_code"))
    products = F.zip_with("vector", "profile_vector", lambda left, right: left * right)
    dot = F.aggregate(products, F.lit(0.0), lambda total, value: total + value)
    document_score = F.bround(F.greatest(F.lit(-1.0), F.least(F.lit(1.0), dot)), 12)
    by_document = Window.partitionBy(*MAP_KEY).orderBy(
        F.desc("document_relevance_score"), "source", "doc_id", "revision_id",
    )
    ranked_evidence = cache(
        comparisons.withColumn("document_relevance_score", document_score)
        .where(F.col("document_relevance_score") >= settings.evidence_min_score)
        .withColumn("evidence_rank", F.row_number().over(by_document)).where("evidence_rank = 1")
        .select(*EVIDENCE_KEY, "embedding_key", "vector_sha256", "analysis_decision_id",
                "document_relevance_score", "evidence_rank")
    )
    if explain:
        ranked_evidence.explain(mode="formatted")
    by_industry = Window.partitionBy("topic_id").orderBy(F.desc("relevance_score"), "industry_code")
    mappings = cache(
        candidate_rows.join(ranked_evidence.select(*MAP_KEY), MAP_KEY, "left_semi")
        .join(F.broadcast(profile_rows.select("industry_code", "description_ref")), "industry_code")
        .withColumn("profile_version", F.lit(profiles.version))
        .withColumn("rank", F.row_number().over(by_industry))
        .select(*MAP_KEY, "profile_version", "description_ref", "relevance_score", "rank")
    )
    summary = (
        topic_rows.join(candidate_rows.groupBy("topic_id").count().withColumnRenamed("count", "candidate_count"),
                        "topic_id", "left")
        .join(mappings.groupBy("topic_id").count().withColumnRenamed("count", "mapped_count"), "topic_id", "left")
        .fillna({"candidate_count": 0, "mapped_count": 0})
        .withColumn("mapping_status", F.when(F.col("status") == "inactive", "inactive")
                    .when(F.col("mapped_count") > 0, "mapped").when(F.col("candidate_count") > 0, "insufficient_evidence")
                    .otherwise("no_match"))
        .withColumn("reason_code", F.when(F.col("mapping_status") == "inactive", "catalog_inactive")
                    .when(F.col("mapping_status") == "insufficient_evidence", "no_qualified_document")
                    .when((F.col("mapping_status") == "no_match") & (len(profiles.profiles) < len(table.products)),
                          "partial_profile_scope"))
        .select("topic_id", "mapping_status", "reason_code",
                F.col("catalog_document_count").alias("eligible_document_count"),
                F.lit(len(profiles.profiles)).alias("profile_count"),
                F.lit(len(table.products)).alias("official_product_count"), F.col("candidate_count").cast("int"),
                F.col("mapped_count").cast("int"))
    )
    # The dimension enumerates each candidate code's official routes once. Only verified matches join it.
    routes = spark.createDataFrame(list(path_rows(table, {row[1] for row in candidates}, settings.max_hops)),
                                   PATH_SCHEMA)
    hits = mappings.select(*MAP_KEY)
    linked = cache(hits.join(routes, "industry_code"))
    edges = cache(
        linked.select("topic_id", F.explode("links").alias("edge")).select("topic_id", "edge.*").distinct()
        .withColumn("source_sha256", F.lit(table.source_sha256))
        .select("topic_id", "source_sha256", "cell", "supplier_code", "using_code", "amount_million_krw")
    )
    vertices = (edges.select("topic_id", F.col("supplier_code").alias("industry_code"))
                .union(edges.select("topic_id", F.col("using_code").alias("industry_code"))).union(hits).distinct())
    products_by_code = spark.createDataFrame([(item.code, item.name) for item in table.products],
                                              "industry_code string, industry_name string")
    nodes = (vertices.join(F.broadcast(products_by_code), "industry_code")
             .join(hits.withColumn("is_mapped", F.lit(True)), MAP_KEY, "left").fillna({"is_mapped": False})
             .select(*MAP_KEY, "industry_name", "is_mapped"))
    paths = linked.select(
        "topic_id", "route_id", F.col("industry_code").alias("anchor_industry_code"), "direction", "hop_count",
        "path_codes", F.transform("links", lambda edge: edge.cell).alias("cells"),
    )
    if explain:
        paths.explain(mode="formatted")
    member_counts = {topic_id: count for topic_id, _, count in topics}
    print(json.dumps({"event": "topic_industry_input_counts", "topics": len(topics), "memberships": len(links),
           "profile_count": len(profiles.profiles), "centroid_comparisons": len(profiles.profiles) *
           sum(state == "active" for _, state, _ in topics), "candidates": len(candidates),
           "document_comparisons": sum(member_counts[key] for key, _, _ in candidates),
           "all_industry_document_comparisons": len(profiles.profiles) *
           sum(count for _, state, count in topics if state == "active")}), flush=True)
    return dict(zip(TABLES, (summary, mappings, ranked_evidence, nodes, edges, paths), strict=True))
