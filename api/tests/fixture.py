"""Small generated Serving and FAISS states for controlled HTTP scenarios."""

from pathlib import Path

import numpy as np

from ai.contract import DIMENSION, MOCK_MODEL_ID, MOCK_REVISION, PREPROCESSING
from analysis.events import EmbeddingSpace, digest
from analysis.search_contract import References
from analysis.search_store import publish as publish_index
from analysis.vector_search import Evidence, Record, build_index
from api.serving import Identity, pin_search, publish

SPACE = EmbeddingSpace("mock", MOCK_MODEL_ID, MOCK_REVISION, PREPROCESSING, "mock", DIMENSION)
WEIGHTS = {"volume": 0.4, "growth": 0.25, "diversity": 0.15, "persistence": 0.1, "recency": 0.1}
START = "2026-12-05T10:00:00+00:00"
END = "2026-12-05T11:00:00+00:00"
KOSIS = {"publisher": "한국은행", "distributor": "KOSIS", "source_url": "https://kosis.kr/",
         "source_sha256": "fixture-sha", "reference_year": 2020, "price_basis": "producer_price", "unit": "million_KRW",
         "sheet": "A표_총거래표(생산자)", "classification": "BOK_2020", "limitations": ["synthetic_fixture"]}


def stage(root: Path, number: int = 1, *, empty=False, empty_index=False, bad_ref=False, index_blocked=False, partial=False):
    refs = References(digest([number, "silver"]), digest([number, "gold"]), digest([number, "catalog"]))
    industry = digest([number, "industry"])
    sources = [{"source": "mock-a", "name": "합성 원천", "dataset": "mock", "collection_state": "synthetic",
                "analysis_state": "gold_available", "embedding_state": "eligible"},
               {"source": "policy-news", "name": "정책브리핑", "dataset": "real", "collection_state": "historical_probe_stopped",
                "analysis_state": "insufficient_baseline", "embedding_state": "blocked_source_rights", "metadata_count": 125}]
    tables = {key: [] for key in ("events", "documents", "event_windows", "event_window_sources", "event_industries",
                                  "industry_nodes", "industry_edges", "industry_paths")}
    ready = []
    for pos, name in enumerate(() if empty else ("a", "b", "c")):
        event_id, doc_id = f"event-{name}", f"doc-{name}"
        source = "mock-a" if pos != 1 else "mock-b"
        rights = "blocked_source_rights" if pos == 2 else "eligible"
        evidence = Evidence(doc_id, doc_id, "v1", source, f"upstream-{name}", "run-1", f"sha-{name}", event_id=event_id)
        tables["events"].append({"event_id": event_id, "title": f"합성 사건 {name} / {number}",
                                 "status": "active" if pos < 2 else "dormant", "representative_doc_id": doc_id,
                                 "representative_revision_id": "v1", "first_observed_at": START,
                                 "last_observed_at": END, "document_count": 1, "catalog_document_count": 1, "sources": [source]})
        tables["documents"].append({**{key: value for key, value in vars(evidence).items() if key != "key"},
                                    "title": f"합성 문서 {name}", "embedding_rights": rights, "collected_at": END})
        vector = np.zeros(DIMENSION, dtype=np.float32)
        vector[pos] = 1.0
        if not empty_index and (rights == "eligible" or index_blocked):
            ready.append((evidence, vector))
        window = {"event_id": event_id, "event_window_id": f"window-{name}", "window_start": START, "window_end": END,
                  "generation_id": "0" * 64 if bad_ref else refs.gold_generation, "catalog_generation": refs.catalog_generation,
                  "document_count": 1, "source_count": 1, "covered_sources": 2, "source_cohort_size": 2,
                  "coverage_complete": True, "baseline_status": "available" if pos == 1 else "insufficient_baseline",
                  "baseline_windows_observed": 1 if pos == 1 else 0, "baseline_mean": 1 if pos == 1 else None,
                  "growth_score": 0.5 if pos == 1 else None, "volume_score": 0.1, "confidence": 0.05,
                  "analysis_status": "scored" if pos == 1 else "insufficient_baseline", "trend_score": 40 if pos == 1 else None}
        tables["event_windows"].append(window)
        tables["event_window_sources"].append({"event_id": event_id, "event_window_id": window["event_window_id"],
                                              "generation_id": refs.gold_generation, "catalog_generation": refs.catalog_generation,
                                              "source": source, "source_covered": True, "source_document_count": 1,
                                              "source_observed_mentions": 1, "source_feed_documents": 2})
    if not empty:
        refs_fields = {**KOSIS, "analysis_generation": industry, "gold_generation": refs.gold_generation,
                       "catalog_generation": refs.catalog_generation, "event_id": "event-a"}
        tables["event_industries"].append({**refs_fields, "industry_code": "A", "industry_name": "공급",
                                           "relevance_score": 0.91, "mapping_algorithm_version": "fixture",
                                           "doc_id": "doc-a", "revision_id": "v1", "rank": 1, "profile_count": 3,
                                           "official_product_count": 33, "mapping_status": "mapped", "description_ref": "fixture:a"})
        tables["industry_nodes"] = [{**refs_fields, "industry_code": code, "industry_name": name, "is_mapped": code == "A"}
                                    for code, name in [("A", "공급"), ("C01", "사용"), ("C05", "간접")] ]
        links = [{"supplier_code": "A", "using_code": "C01", "cell": "E7", "amount_million_krw": -10},
                 {"supplier_code": "C01", "using_code": "C05", "cell": "I9", "amount_million_krw": 100}]
        tables["industry_edges"] = [{**refs_fields, **link} for link in links]
        tables["industry_paths"] = [{**refs_fields, "route_id": f"route-{size}", "anchor_industry_code": "A",
                                     "direction": "supply_downstream", "hop_count": size,
                                     "path_codes": ["A", "C01", "C05"][:size+1], "links": links[:size]} for size in (1, 2)]
    binding = None
    if partial:
        industry = None
        for table in ("event_industries", "industry_nodes", "industry_edges", "industry_paths"):
            del tables[table]
    else:
        docs = build_index(SPACE, "documents", [Record(SPACE, evidence, vector, "eligible") for evidence, vector in ready])
        events = build_index(SPACE, "events", [Record(SPACE, Evidence(**{**vars(evidence), "key": evidence.event_id}), vector, "eligible")
                                              for evidence, vector in ready])
        publish_index(root / "index", SPACE, refs, docs, events)
        binding = pin_search(root / "index", refs, SPACE)
    identity = Identity(refs, SPACE, f"2026-12-05T12:{number:02}:00.000000+00:00", "event_time", "trend-v1",
                        WEIGHTS, digest(sources), industry, binding)
    return publish(root / "serving", identity, {**tables, "sources": sources})["generation"]
