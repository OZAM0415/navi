"""Local synthetic pipeline with separate Spark and Backend/FAISS processes."""
import argparse
import json
from dataclasses import asdict, replace
from pathlib import Path

from analysis.events import EmbeddingSpace, canonical
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topic_serving_inputs import Authority, IndustryLocation, SearchLocation
from analysis.topics import load_policy
from jobs.batch.topic_gold_inputs import Inputs
from jobs.batch.topic_input import TopicInputs

SPACE = EmbeddingSpace("mock", "nabi/mock-embedding", "mock-v1", "title-v1", "mock", 1024)
POLICY = Path(__file__).resolve().parents[1] / "analysis/topic_policy.synthetic.json"


def prepare(root, workbook):
    from analysis.industry_mapping import CLASSIFICATION
    from jobs.batch import topic_gold, topic_industry_gold
    from jobs.batch.topic_search_inputs import Scope, profile_capture
    from jobs.batch.topic_search_snapshot import export
    from tests.topic_gold_scenario import run_scenario

    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    profiles, settings = root / "profiles.json", root / "industry-settings.json"
    profiles.write_bytes(canonical({
        "schema_version": 1, "classification": CLASSIFICATION, "space": asdict(SPACE),
        "profile_version": "s01-fixture", "generation_method": "synthetic_fixture",
        "profiles": [{"code": code, "description": code, "description_ref": f"fixture:{code}",
                      "vector": [*vector, *([0.0] * 1022)]}
                     for code, vector in (("A", (1.0, 0.0)), ("C01", (0.8, 0.6)))],
    }))
    settings.write_bytes(canonical({"candidate_min_score": 0.8, "evidence_min_score": 0.79,
                                   "max_candidates": 3, "max_hops": 2}))
    assets = topic_industry_gold.load_assets(workbook, profiles, settings, SPACE)
    capture = topic_industry_gold.capture_assets(root / "industry-captures", assets, SPACE)
    capture_record = topic_industry_gold.read_asset_capture(capture, assets, SPACE)
    receipt = profile_capture(root / "search-settings")

    def downstream(spark, inputs, gold_root, current, backfill):
        history = topic_gold.run(spark, inputs, current[1], gold_root, mode="pit")
        scenarios = []
        for namespace, mode, active, item in (
            ("active", "pit", True, current), ("pit", "pit", False, (history["generation"], *current[1:])),
            ("backfill", "backfill", False, backfill),
        ):
            generation = item[0]
            gold_dir = topic_gold.output_profile(gold_root, topic_gold.generation_identity(item[1], mode, active), active)
            scope = Scope(inputs, gold_dir, generation, mode, active)
            industry_root = root / "industry-out"
            result = topic_industry_gold.run(spark, inputs, assets, capture, gold_dir, generation,
                                             industry_root, mode=mode, active=active)
            industry_identity = topic_industry_gold.generation_identity_for(scope.parent(), generation, capture_record, active)
            industry_dir = topic_industry_gold.output_profile(industry_root, industry_identity)
            snapshot = root / f"{namespace}-snapshot"
            search = export(spark, scope, receipt, snapshot)
            assert search["rows"] == {"documents": 5, "topics": 1, "topic_documents": 3}
            scenarios.append({
                "namespace": namespace, "mode": mode, "active": active, "generation": generation,
                "gold": str(gold_dir), "industry": str(industry_dir), "industry_generation": result["generation"],
                "snapshot": str(snapshot),
            })
        (root / "serving-scenario.json").write_bytes(canonical(scenarios))

    run_scenario(root, verify_downstream=downstream, search_rights=True, display_rights=True)


def scenarios(root):
    inputs = Inputs(root / "silver/v1/mock", root / "collection",
                    TopicInputs(root / "topic-input", RightsStore(root / "rights.json"), SPACE),
                    TopicCatalog(root / "catalog", SPACE, load_policy(POLICY)))
    for row in json.loads((root / "serving-scenario.json").read_bytes()):
        authority = Authority(inputs, Path(row["gold"]), row["mode"], row["active"],
                              IndustryLocation(Path(row["industry"]), root / "industry-captures"),
                              SearchLocation(root / "search-out", (Path(row["snapshot"]),)))
        yield row, authority


def index(root):
    from jobs.batch.topic_search import build
    results = {}
    for row, authority in scenarios(root):
        found = build(authority.scope(row["generation"]), Path(row["snapshot"]), root / "search-out")
        results[row["namespace"]] = found["publication"]
    (root / "search-publications.json").write_bytes(canonical(results))


def verify_relationship_projection(spark, authority, generation):
    from jobs.batch.topic_serving import relations

    parent = authority.parent(generation)[0]
    batches, members, catalog = authority.pinned(parent)
    basis = catalog["members"][0]
    second = "s01-synthetic-second-topic"
    event = "f" * 64
    linked = {
        **catalog, "topics": [*catalog["topics"], {
            **catalog["topics"][0], "topic_id": second, "eligible_count": 1,
        }],
        "members": [*catalog["members"], {**basis, "topic_id": second}],
        "event_generation": event, "topic_events": [
            {"topic_id": second, "event_generation": event, "event_id": "fixture-event",
             "evidence": [basis["document"]]},
        ],
    }
    with authority.guard(generation, parent, active=True) as rights:
        pass
    frames, counts = relations(spark, authority, parent, batches, members, linked, rights)
    assert counts == {"documents": 5, "topic_documents": 4, "topic_events": 1}
    links = frames["topic_documents"].where(frames["topic_documents"].doc_id == basis["document"]["doc_id"])
    assert {row.topic_id for row in links.collect()} == {basis["topic_id"], second}
    evidence = frames["topic_events"].first()
    assert evidence.event_generation == event and evidence.evidence[0].revision_id == basis["document"]["revision_id"]
    linked["topic_events"][0]["evidence"] = [{**basis["document"], "revision_id": "wrong"}]
    try:
        relations(spark, authority, parent, batches, members, linked, rights)
    except KeyError:
        pass
    else:
        raise AssertionError("A different revision was accepted as fixed Event evidence")


def project(root):
    from pyspark.sql import SparkSession
    from jobs.batch.topic_serving import publish_read_model
    spark = SparkSession.builder.appName("nabi-topic-serving-scenario").getOrCreate()
    results = {}
    search = json.loads((root / "search-publications.json").read_bytes())
    try:
        for row, authority in scenarios(root):
            namespace = row["namespace"]
            result = publish_read_model(spark, authority, root / "serving-out", row["generation"],
                                        industry_generation=row["industry_generation"], search_publication=search[namespace])
            assert result["features"] == {"industry": "ready", "search": "ready"}, result
            results[namespace] = result
            if row["active"]:
                verify_relationship_projection(spark, authority, row["generation"])
                for name, partial in {
                    "core": replace(authority, industry_location=None, search_location=None),
                    "industry": replace(authority, search_location=None),
                    "search": replace(authority, industry_location=None),
                }.items():
                    additional = publish_read_model(spark, partial, root / f"partial-{name}", row["generation"],
                                                    industry_generation=row["industry_generation"],
                                                    search_publication=search[namespace])
                    assert additional["features"] == {
                        feature: "ready" if feature == name else "not_ready" for feature in ("industry", "search")
                    }, additional
        (root / "serving-publications.json").write_bytes(canonical(results))
        print(json.dumps(results, sort_keys=True))
    finally:
        spark.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "index", "project", "verify"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--workbook", type=Path)
    parser.add_argument("--read-only", action="store_true", help="verify without fault injection")
    args = parser.parse_args()
    if args.step == "prepare":
        if args.workbook is None:
            parser.error("prepare requires the registered local BOK workbook")
        prepare(args.root, args.workbook)
    elif args.step == "verify":
        from tests.topic_serving_verify import verify
        verify(args.root, run_faults=not args.read_only)
    else:
        {"index": index, "project": project}[args.step](args.root)


if __name__ == "__main__":
    main()
