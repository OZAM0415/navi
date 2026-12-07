"""Reproduce Topic Gold → Topic Industry Gold with a local official BOK workbook."""
import argparse
import json
import time
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from analysis.events import EmbeddingSpace
from analysis.industry_mapping import CLASSIFICATION
from jobs.batch.topic_gold import generation_identity, output_profile as topic_profile, run as run_gold
from jobs.batch.topic_gold_inputs import capture_inputs, read_capture
from jobs.batch.topic_input import decisions
from jobs.batch.topic_industry_gold import (
    capture_assets, generation_identity_for, guard_generation, load_assets, output_profile, read_asset_capture,
    read_current, read_result, run,
)
from jobs.batch.topic_industry_publication import read_generation
from tests.topic_gold_scenario import run_scenario


def run_industry_scenario(root: Path, workbook: Path, *, explain=False):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    space = EmbeddingSpace("mock", "nabi/mock-embedding", "mock-v1", "title-v1", "mock", 1024)
    profiles, settings = root / "profiles.json", root / "settings.json"
    profiles.write_text(json.dumps({
        "schema_version": 1, "classification": CLASSIFICATION, "space": asdict(space),
        "profile_version": "industry-scenario-v1", "generation_method": "synthetic_fixture",
        "profiles": [{"code": code, "description": f"합성 설명 {code}", "description_ref": f"fixture:{code}",
                      "vector": [*vector, *([0.0] * 1022)]}
                     for code, vector in (("A", (1.0, 0.0)), ("C01", (0.8, 0.6)), ("C05", (0.0, 1.0)))],
    }))
    settings.write_text(json.dumps({"candidate_min_score": 0.8, "evidence_min_score": 0.79,
                                    "max_candidates": 3, "max_hops": 2}))
    assets = load_assets(workbook, profiles, settings, space)
    capture = capture_assets(root / "industry-captures", assets, space)
    next_capture = capture_assets(capture.parent, assets, space)
    industry = root / "industry-gold"

    def verify(spark, inputs, gold, current, backfill):
        parent, parent_snapshot, parent_identity = current
        active_dir = topic_profile(gold, parent_identity, True)
        started = time.monotonic()
        published = run(spark, inputs, assets, capture, active_dir, parent, industry, mode="pit", active=True, explain=explain)
        first_seconds = time.monotonic() - started
        replay = run(spark, inputs, assets, capture, active_dir, parent, industry, mode="pit", active=True)
        assert (replay["generation"], replay["reused"], replay["promoted"]) == (published["generation"], True, False)
        result = read_current(inputs, assets, capture, active_dir, parent, industry, mode="pit", active=True)
        assert result["manifest"]["generation"] == published["generation"] and not result["previous"]
        capture_record = read_asset_capture(capture, assets, space)
        directory = output_profile(industry, generation_identity_for(parent_identity, parent, capture_record, True))
        path = directory / "generations" / published["generation"]
        manifest = read_generation(directory, published["generation"])
        load = lambda name: spark.read.parquet(str(path / f"topic_industry_{name}"))
        evidence = load("evidence").select("industry_code", "doc_id").collect()
        assert {row.industry_code for row in evidence} == {"A", "C01"}
        summary = load("status").first()
        assert (summary.eligible_document_count, summary.mapped_count, summary.profile_count) == (3, 2, 3)
        edges = load("edges")
        assert edges.where("amount_million_krw < 0").count() == 9
        assert edges.where("cell IN ('E7', 'I9')").count() == 2
        source_cells = {edge.cell: edge for edge in assets.table.transactions}
        for edge in edges.select("cell", "supplier_code", "using_code", "amount_million_krw").toLocalIterator():
            native = source_cells[edge.cell]
            assert (edge.supplier_code, edge.using_code, edge.amount_million_krw) == (
                native.supplier_code, native.using_code, native.amount_million_krw,
            )
        route = load("paths").where("anchor_industry_code = 'A' AND path_codes = array('A', 'C01', 'C05')").first()
        assert route.cells == ["E7", "I9"] and route.direction == "supply_downstream"
        newer = run(spark, inputs, assets, next_capture, active_dir, parent, industry, mode="pit", active=True)
        assert newer["promoted"] and newer["generation"] != published["generation"]
        next_capture.write_text("{")
        recovered = read_result(inputs, assets, capture.parent, active_dir, parent, industry, mode="pit", active=True)
        assert recovered["fallback"] and recovered["previous"] and recovered["generation"] == published["generation"]
        assert read_result(inputs, assets, capture.parent, active_dir, parent, industry, mode="pit", active=True,
                           industry_generation=newer["generation"]) is None
        active_pointer = (directory / "current.json").read_bytes()

        # A fresh capture is too late for the existing PIT, but can be used for Backfill.
        later = capture_assets(root / "industry-captures", assets, space)
        try:
            run(spark, inputs, assets, later, active_dir, parent, industry, mode="pit", active=True)
        except ValueError as error:
            assert "Industry PIT evidence" in str(error)
        else:
            raise AssertionError("Late industry evidence was admitted to PIT")
        backfill_generation, _, backfill_identity = backfill
        backfill_dir = topic_profile(gold, backfill_identity, False)
        archived = run(spark, inputs, assets, later, backfill_dir, backfill_generation, industry, mode="backfill")
        assert archived["generation"] != published["generation"]
        for seconds in (1, 2):
            horizon = datetime.fromisoformat(backfill_identity["analysis_as_of"]) + timedelta(seconds=seconds)
            another = read_capture(capture_inputs(inputs, parent_snapshot["profile"], root / "archive-g01-captures",
                                                 analysis_as_of=horizon.isoformat()))
            newer_gold = run_gold(spark, inputs, another, gold, mode="backfill")
            another_dir = topic_profile(gold, generation_identity(another, "backfill", False), False)
            assert run(spark, inputs, assets, later, another_dir, newer_gold["generation"], industry,
                       mode="backfill")["promoted"]
        by_parent = read_result(inputs, assets, later.parent, backfill_dir, backfill_generation, industry, mode="backfill")
        exact = read_result(inputs, assets, later.parent, backfill_dir, backfill_generation, industry,
                            mode="backfill", industry_generation=archived["generation"])
        assert by_parent["generation"] == exact["generation"] == archived["generation"]
        assert (directory / "current.json").read_bytes() == active_pointer

        # Confirm on-disk input hash rejection without changing the captured source.
        altered = root / "different-profiles.json"
        altered.write_bytes(profiles.read_bytes() + b"\n")
        different = load_assets(workbook, altered, settings, space)
        try:
            read_asset_capture(capture, different, space)
        except ValueError as error:
            assert "checksum mismatch" in str(error)
        else:
            raise AssertionError("Changed profile accepted against fixed capture")
        newest_snapshot = read_capture(capture_inputs(inputs, parent_snapshot["profile"], root / "later-g01-capture"))
        newest = run_gold(spark, inputs, newest_snapshot, gold, mode="pit", active=True)
        assert newest["promoted"] and newest["generation"] != parent
        assert read_current(inputs, assets, capture, active_dir, parent, industry, mode="pit", active=True) is None

        # Rebuild the current Topic Input after revoking exactly one unselected Centroid contributor.
        catalog = inputs.catalog.read(parent_snapshot["topic_catalog_generation"])
        named = {row.doc_id for row in evidence}
        unselected = next(row["document"] for row in catalog["members"] if row["document"]["doc_id"] not in named)
        rights = inputs.source.rights.load()
        policy, = rights.policies
        override = {**policy, "doc_id": unselected["doc_id"], "revision_id": unselected["revision_id"],
                    "policy_id": "i01-specific-revocation", "revoked": True}
        updated = inputs.source.rights.replace({"schema_version": 1, "policies": [policy, override]})
        generation = parent_snapshot["topic_input_generation"]
        current_input, prior_members = inputs.source._read(generation)
        values = [json.loads(line) for line in (inputs.source.root / "generations" / generation / "vectors.jsonl").read_text().splitlines()]
        allowed = [(m, v) for m, v in zip(prior_members, values, strict=True) if m["doc_id"] != unselected["doc_id"]]
        at = datetime.now(UTC)
        inputs.source.publish(current_input["identity"]["silver_snapshot"], current_input["identity"]["silver_as_of"],
                              updated, [{**m, "decisions": decisions(updated, m, at)} for m, _ in allowed],
                              [v for _, v in allowed])
        archived_identity = generation_identity_for(backfill_identity, backfill_generation,
                                                     read_asset_capture(later, assets, space), False)
        try:
            with guard_generation(inputs, backfill_dir, backfill_identity, archived_identity,
                                  parent_generation=backfill_generation, active=False, assets=assets,
                                  capture_root=later.parent):
                raise AssertionError("Unselected contributor revocation was missed")
        except PermissionError as error:
            assert "catalog contribution" in str(error)
        print(json.dumps({
            "active_g01_change_blocked": True, "unselected_contributor_revocation_blocked": True,
            "exact_archive_lookup_after_three_publications": True, "corrupt_capture_fallback": True,
            "event": "topic_industry_scenario", "first_seconds": round(first_seconds, 6), "generation": published,
            "backfill": archived["generation"], "replayed": replay["reused"],
            "tables": {name: {"rows": row["row_count"],
                              "parquet_files": sum(file.endswith(".parquet") for file in row["files"]),
                              "parquet_bytes": sum((path / name / file).stat().st_size for file in row["files"]
                                                   if file.endswith(".parquet"))}
                       for name, row in manifest["tables"].items()},
        }, sort_keys=True), flush=True)

        def verify_revoked():
            assert read_current(inputs, assets, capture, active_dir, parent, industry, mode="pit", active=True) is None
            print(json.dumps({"event": "topic_industry_revoked_read_blocked"}), flush=True)

        return verify_revoked

    run_scenario(root / "g01", verify_downstream=verify)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    run_industry_scenario(args.root.resolve(), args.workbook.resolve(), explain=args.explain)
