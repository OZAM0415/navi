import json

import pytest

from tests.test_topic_industry import SETTINGS, SPACE, TABLE, profile_payload


def test_evidence_uses_the_exact_revision_and_routes_deduplicate_shared_cells():
    pytest.importorskip("pyspark")
    from pyspark.sql import SparkSession, functions as F

    from analysis.topic_industry_mapping import load_profile_set
    from jobs.batch.topic_industry_mapping import build_outputs

    spark = (SparkSession.builder.master("local[2]").appName("i01-mapping-test")
             .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "2").getOrCreate())
    cached = []
    try:
        docs = [
            {"dataset": "mock", "source": "mock", "doc_id": doc, "revision_id": revision,
             "embedding_key": doc, "vector_sha256": doc, "decisions": {"analyze": {"decision_id": doc}}}
            for doc, revision in [("a", "v2"), ("b", "v1"), ("c", "v1"), ("d", "v1")]
        ]
        vectors = spark.createDataFrame(
            [("a", [1.0, 0.0, 0.0]), ("b", [0.8, 0.6, 0.0]), ("c", [0.8, -0.6, 0.0]), ("d", [0.0, 0.0, 1.0])],
            "embedding_key string, vector array<double>",
        )
        gold = spark.createDataFrame(
            [(key, state, count, "g01", "mock") for key, state, count in
             [("T1", "active", 2), ("T2", "active", 1), ("T3", "inactive", 0), ("T4", "active", 1),
              ("T5", "active", 2)]],
            "topic_id string, status string, catalog_document_count long, generation_id string, dataset string",
        )
        catalog = {"topics": [
            {"topic_id": key, "status": state, "eligible_count": count, "centroid": centroid}
            for key, state, count, centroid in [
                ("T1", "active", 2, [0.9486832980505138, 0.31622776601683794, 0.0]),
                ("T2", "active", 1, [1.0, 0.0, 0.0]), ("T3", "inactive", 0, None),
                ("T4", "active", 1, [0.0, 0.0, 1.0]), ("T5", "active", 2, [1.0, 0.0, 0.0]),
            ]],
            "members": [{"topic_id": key, "document": docs[index]} for key, index in
                        [("T1", 0), ("T1", 1), ("T2", 0), ("T4", 3), ("T5", 1), ("T5", 2)]],
        }
        latest = spark.createDataFrame([tuple(doc[field] for field in ("dataset", "source", "doc_id", "revision_id"))
                                        for doc in docs], "dataset string, source string, doc_id string, revision_id string")
        profiles = load_profile_set(json.dumps(profile_payload()).encode(), TABLE, SPACE)

        def cache(frame):
            cached.append(frame.persist())
            return frame

        frames = build_outputs(gold, latest, vectors, catalog, docs, "g01", TABLE, profiles, SETTINGS, cache=cache)
        summary = {row.topic_id: (row.mapping_status, row.mapped_count)
                   for row in frames["topic_industry_status"].collect()}
        assert summary == {"T1": ("mapped", 2), "T2": ("mapped", 1), "T3": ("inactive", 0),
                           "T4": ("no_match", 0), "T5": ("mapped", 1)}
        assert {(r.topic_id, r.industry_code, r.doc_id, r.revision_id)
                for r in frames["topic_industry_evidence"].collect()} == {
                    ("T1", "A", "a", "v2"), ("T1", "B", "b", "v1"), ("T2", "A", "a", "v2"),
                    ("T5", "B", "b", "v1"),
                }
        edges = frames["topic_industry_edges"].collect()
        assert len(edges) == len({(r.topic_id, r.cell) for r in edges})
        assert {r.topic_id for r in edges if r.cell == "D7" and r.amount_million_krw == -7} == {"T1", "T2", "T5"}
        assert not any(r.cell == "E7" for r in edges)
        assert frames["topic_industry_paths"].where("topic_id = 'T1' AND hop_count = 2").count() > 0

        old = latest.withColumn("revision_id", F.lit("old"))
        with pytest.raises(ValueError, match="latest pinned Silver"):
            build_outputs(gold, old, vectors, catalog, docs, "g01", TABLE, profiles, SETTINGS)

        axial = profile_payload()
        axial["profiles"] = [axial["profiles"][0]]
        profiles = load_profile_set(json.dumps(axial).encode(), TABLE, SPACE)
        frames = build_outputs(gold, latest, vectors, catalog, docs, "g01", TABLE, profiles, SETTINGS, cache=cache)
        assert frames["topic_industry_status"].where("topic_id = 'T5'").first().mapping_status == "insufficient_evidence"
    finally:
        for frame in reversed(cached):
            frame.unpersist()
        spark.stop()
