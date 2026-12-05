import json
from dataclasses import asdict, replace

import pytest

from analysis.event_catalog import CatalogStore
from analysis.events import Catalog, Document, EmbeddingSpace, Policy, rebuild
from analysis.industry import Product, TradeTable, Transaction
from analysis.industry_mapping import CLASSIFICATION, mapping_rows, path_rows, read_profiles
from jobs.batch.gold import publish, read_current

SPACE = EmbeddingSpace("mock", "fixture/industry", "v1", "title-v1", "fixture", 3)
STYLE = Policy(0.8, 0.85, 24)
NOW = "2026-12-05T09:00:00Z"
TABLE = TradeTable("fixture", tuple(Product(code, f"합성 상품 {code}") for code in "ABCD"), (
    Transaction("A", "A", 8, "C7"),
    Transaction("A", "B", -7, "D7"),
    Transaction("B", "A", 3, "C8"),
    Transaction("B", "C", 21, "E8"),
    Transaction("C", "D", 0, "F9"),
    Transaction("D", "A", 4, "C10"),
    Transaction("C", "A", 9, "C9"),
))


def raw_profiles():
    return {"schema_version": 1, "classification": CLASSIFICATION, "space": asdict(SPACE), "profiles": [
        {"code": code, "description": f"합성 산업 설명 {code}", "description_ref": "fixture:descriptions", "vector": vector}
        for code, vector in (("A", [1, 0, 0]), ("B", [0.8, 0.6, 0]), ("C", [0, 1, 0]))
    ]}


def catalog_docs():
    return [
        Document(SPACE, f"{group}-{index}", "v1", NOW, vector, place_id=group, actor_id=group)
        for group, vector in (("multi", (1, 0, 0)), ("single", (0, 1, 0)), ("none", (0, 0, 1))) for index in range(2)
    ]


def test_relevance_multi_single_unmatched_and_evidence():
    catalog = rebuild(Catalog(SPACE, STYLE), catalog_docs())
    profiles = read_profiles(json.dumps(raw_profiles()).encode(), TABLE, SPACE)
    results = list(mapping_rows(catalog, TABLE, profiles, 0.8, 3))
    by_title = {name: [row for row in results if row["doc_id"].startswith(name)] for name in ("multi", "single", "none")}
    assert [row["industry_code"] for row in by_title["multi"]] == ["A", "B"]
    assert [row["relevance_score"] for row in by_title["multi"]] == [1.0, 0.8]
    assert by_title["single"][0]["industry_code"] == "C" and len(by_title["single"]) == 1
    assert by_title["none"][0]["mapping_status"] == "no_match"
    assert by_title["none"][0]["profile_count"] == 3 and by_title["none"][0]["official_product_count"] == 4
    assert by_title["multi"][0]["description_ref"] == "fixture:descriptions"


@pytest.mark.parametrize("field", ["model_revision", "preprocessing_version", "inference_mode"])
def test_model_identity_conflicts_fail(field):
    raw = raw_profiles()
    raw["space"][field] = "mock" if field == "inference_mode" else "other"
    with pytest.raises(ValueError, match="different embedding spaces"):
        read_profiles(json.dumps(raw).encode(), TABLE, SPACE)


@pytest.mark.parametrize("code", ["Q", "B"])
def test_invalid_or_duplicate_code_fails(code):
    raw = raw_profiles()
    raw["profiles"][0]["code"] = code
    with pytest.raises(ValueError, match="Unknown or duplicate"):
        read_profiles(json.dumps(raw).encode(), TABLE, SPACE)


def test_signed_directed_routes_and_self_loop():
    routes = list(path_rows(TABLE, {"A", "C"}, 2))
    direct = next(row for row in routes if row["industry_code"] == "A" and row["path_codes"] == ["A", "B"])
    assert direct["direction"] == "supply_downstream"
    assert direct["links"] == [asdict(Transaction("A", "B", -7, "D7"))]
    upstream = next(row for row in routes if row["industry_code"] == "A" and row["path_codes"] == ["B", "C", "A"])
    assert upstream["direction"] == "demand_upstream"
    assert [edge["cell"] for edge in upstream["links"]] == ["E8", "C9"]
    assert [row["direction"] for row in routes if row["path_codes"] == ["A", "A"]] == ["within_industry"]
    assert len({r["route_id"] for r in routes}) == len(routes)
    assert all(len(set(r["path_codes"])) == 3 for r in routes if r["hop_count"] == 2)
    assert all(link["amount_million_krw"] for r in routes for link in r["links"])
    assert all(r["hop_count"] == 1 for r in path_rows(TABLE, {"A"}, 1))


def test_committed_gold_can_pin_an_old_catalog_after_update(tmp_path):
    store = CatalogStore(tmp_path, SPACE, STYLE)
    store.ingest(catalog_docs())
    first = store.publish()["catalog_generation"]
    old = store.read_generation(first)
    updated = Document(SPACE, "multi-new", "v1", NOW, (1, 0, 0), place_id="multi", actor_id="multi")
    store.ingest([updated])
    assert store.publish()["catalog_generation"] != first
    assert store.read_generation(first) == old and store.read()[1] != old


def test_distinct_industry_generation_reuses_publication(tmp_path):
    tables = ("event_industries", "industry_paths")
    identity = {"analysis_as_of": NOW, "catalog_generation": "fixture", "gold_generation": "pinned"}
    def write(stage, _):
        for name in tables:
            (stage / name).mkdir()
            (stage / name / "_SUCCESS").touch()
    first = publish(tmp_path, identity, write, tables=tables)
    replay = publish(tmp_path, identity, write, tables=tables)
    assert first["generation"] == replay["generation"] and replay["reused"]
    assert read_current(tmp_path, tables=tables)["identity"]["gold_generation"] == "pinned"


def test_spark_join_retains_unmatched_and_deduplicates_edges():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession

    from jobs.batch.industry_mapping import build_outputs

    session = (
        SparkSession.builder.master("local[2]").appName("industry-tests")
        .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "2").getOrCreate()
    )
    try:
        catalog = rebuild(Catalog(SPACE, STYLE), catalog_docs())
        profiles = read_profiles(json.dumps(raw_profiles()).encode(), TABLE, SPACE)
        identifiers = [(event.event_id, "gold-1", "cat-1", "mock") for event in catalog.events]
        gold = session.createDataFrame(identifiers, "event_id STRING, generation_id STRING, catalog_generation STRING, dataset STRING")
        mappings, paths, edges, nodes = build_outputs(gold, catalog, TABLE, profiles, "cat-1", "gold-1", 0.8, 3, 2)
        rows = mappings.collect()
        assert len(rows) == 4 and sum(row.mapping_status == "no_match" for row in rows) == 1
        actual_edges = edges.collect()
        assert len(actual_edges) == len({(edge.event_id, edge.cell) for edge in actual_edges})
        assert any(edge.amount_million_krw == -7 for edge in actual_edges)
        assert paths.where("hop_count = 2").count() > 0
        assert nodes.where("is_mapped").count() == 3
        with pytest.raises(ValueError, match="inconsistent"):
            build_outputs(gold, catalog, TABLE, profiles, "cat-other", "gold-1", 0.8, 3, 2)
    finally:
        session.stop()
