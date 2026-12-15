"""Build small immutable S01 publications for controlled Topic HTTP tests."""

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from ai.contract import DIMENSION, MOCK_MODEL_ID, MOCK_REVISION, PREPROCESSING
from analysis.event_catalog import atomic_json
from analysis.events import EmbeddingSpace, digest
from analysis.source_rights import RightsSnapshot
from analysis.topic_serving_store import PublicationRef, binding, publish, read_manifest, stage_table, tables_for, verify_table
from api.topic_serving import TopicServingRepository
from tests.topic_serving_verify import FixtureAuthority

DATASET = "mock"
PARENT = "a" * 64
INDUSTRY_GENERATION = "b" * 64
EVENT_GENERATION = "c" * 64
SOURCE_HASH = "d" * 64
START = "2026-01-01T10:00:00Z"
MID = "2026-01-01T11:00:00Z"
END = "2026-01-01T12:00:00Z"
SPACE = EmbeddingSpace(DATASET, MOCK_MODEL_ID, MOCK_REVISION, PREPROCESSING, "mock", DIMENSION)
DOC_A = {"dataset": DATASET, "source": "mock-a", "doc_id": "doc-a", "revision_id": "rev-2"}
DOC_B = {"dataset": DATASET, "source": "mock-b", "doc_id": "doc-b", "revision_id": "rev-1"}
DOC_C = {"dataset": DATASET, "source": "mock-b", "doc_id": "doc-c", "revision_id": "rev-1"}
DISPLAY = ["title", "canonical_url", "source", "doc_id", "revision_id"]
PERMISSIONS = {"display_evidence": DISPLAY, "persist_metadata": DISPLAY, "index_search": ["vector"]}
INDUSTRY_REF = {
    "generation": INDUSTRY_GENERATION,
    "profile": digest("fixture-industry-profile"),
    "manifest_sha256": digest("fixture-industry-manifest"),
    "capture_sha256": digest("fixture-industry-capture"),
    "available_at": START,
    "assets": {
        "algorithm": "topic-industry-centroid-evidence-v1",
        "classification": "BOK_2020_NATIONAL_PRODUCT_LARGE_CLASS",
        "profiles": {"version": "fixture", "profile_count": 1, "official_product_count": 3},
        "table": {
            "publisher": "한국은행", "distributor": "KOSIS", "reference_year": 2020,
            "price_basis": "producer_price", "unit": "million_KRW", "source_sha256": SOURCE_HASH,
            "sheet": "Synthetic transaction table", "source_url": "https://example.invalid/workbook",
        },
    },
}


def display_rights(*overrides: dict, display: bool = True) -> RightsSnapshot:
    """Apply exact revision exceptions over both synthetic source policies."""
    common = {"dataset": DATASET, "evidence_ref": "synthetic-fixture", "effective_from": "2025-01-01T00:00:00Z",
              "expires_at": None, "permissions": PERMISSIONS}
    source_permissions = PERMISSIONS if display else {**PERMISSIONS, "display_evidence": None}
    return RightsSnapshot.parse({
        "schema_version": 1,
        "policies": [
            *({**common, "source": source, "policy_id": source, "permissions": source_permissions}
              for source in ("mock-a", "mock-b")),
            *({**common, **override} for override in overrides),
        ],
    })


class TopicFixtureAuthority(FixtureAuthority):
    industry_available = True
    common_available = True
    search_available = True
    search_reference: dict | None = None

    @contextmanager
    def guard(self, generation: str, parent: dict, *, active: bool) -> Iterator[RightsSnapshot]:
        with super().guard(generation, parent, active=active) as rights:
            if not self.common_available:
                raise PermissionError("Synthetic common inputs are ineligible")
            yield rights

    def industry(self, generation: str, parent: dict, exact: str) -> tuple[dict, Path]:
        if not self.industry_available:
            raise ValueError("Synthetic industry artifact is corrupt")
        if exact != INDUSTRY_GENERATION:
            raise ValueError("Unexpected industry generation")
        return INDUSTRY_REF, self.path

    def search(self, generation: str, parent: dict, exact: str) -> tuple[dict, Path] | None:
        if not self.search_available:
            raise ValueError("Synthetic search artifact is corrupt")
        reference = self.search_reference
        if reference is None:
            return None
        if exact != reference["publication"]:
            raise ValueError("Unexpected search publication")
        return reference, self.path


def core_rows(*, event_links: bool) -> dict[str, list[dict]]:
    common = {"schema_version": 1, "dataset": DATASET, "generation_id": PARENT}
    topics = [
        {**common, "topic_id": "topic-a", "status": "active", "catalog_document_count": 2,
         "undated_eligible_document_count": 0, "first_dated_window": START},
        {**common, "topic_id": "topic-b", "status": "active", "catalog_document_count": 1,
         "undated_eligible_document_count": 0, "first_dated_window": MID},
        {**common, "topic_id": "topic-c", "status": "inactive", "catalog_document_count": 0,
         "undated_eligible_document_count": 0, "first_dated_window": None},
    ]
    earlier = {
        **common, "topic_id": "topic-a", "topic_window_id": digest(["topic-a", START]),
        "window_start": START, "window_end": MID, "observed_document_count": 0, "document_count": None,
        "observed_source_count": 0, "covered_sources": 1, "source_cohort_size": 2, "coverage_complete": False,
        "last_mention_at": None, "baseline_windows_observed": 0, "baseline_total_documents": None,
        "baseline_mean": None, "baseline_status": "insufficient_baseline", "persistence_windows_observed": 1,
        "active_windows": 0, "growth_raw_ratio": None, "volume_score": None, "growth_score": None,
        "diversity_score": None, "persistence_score": None, "recency_score": None, "trend_score": None,
        "confidence": 0.0, "diversity_status": "coverage_incomplete", "analysis_status": "coverage_incomplete",
        "scoring_version": "trend-v1", "verified_publisher_count": 0, "participating_publisher_count": 0,
        "publisher_cohort_size": 1, "publisher_participation_rate": None, "publisher_participation_status": "incomplete",
    }
    latest = {
        **earlier, "topic_window_id": digest(["topic-a", MID]), "window_start": MID, "window_end": END,
        "observed_document_count": 2, "document_count": 2, "observed_source_count": 2, "covered_sources": 2,
        "coverage_complete": True, "last_mention_at": "2026-01-01T11:15:00Z", "active_windows": 1,
        "persistence_windows_observed": 2, "volume_score": 0.2, "diversity_score": 1.0,
        "persistence_score": 0.5, "recency_score": 0.25, "diversity_status": "available",
        "analysis_status": "insufficient_baseline", "verified_publisher_count": 1,
        "participating_publisher_count": 1,
    }
    second_topic = {
        **latest, "topic_id": "topic-b", "topic_window_id": digest(["topic-b", MID]),
        "observed_document_count": 1, "document_count": 1, "observed_source_count": 1,
        "volume_score": 0.13, "diversity_score": 0.0, "diversity_status": "one_observed_source",
        "verified_publisher_count": 0, "participating_publisher_count": 0,
    }

    def source_row(window: dict, source: str, observed: int, count: int | None, rate: float | None) -> dict:
        return {**common, **{key: window[key] for key in ("topic_window_id", "window_start", "window_end")},
                "source": source, "source_observed_mentions": observed, "source_document_count": count,
                "source_relative_rate": rate}

    def publisher_row(window: dict, publisher: str | None, observed: int, count: int | None,
                      rate: float | None) -> dict:
        return {**common, **{key: window[key] for key in ("topic_window_id", "window_start", "window_end")},
                "publisher_id": publisher, "publisher_observed_mentions": observed, "publisher_document_count": count,
                "publisher_relative_rate": rate}

    windows = [earlier, latest, second_topic]
    sources = [
        source_row(earlier, "mock-a", 0, 0, 0.0), source_row(earlier, "mock-b", 0, None, None),
        source_row(latest, "mock-a", 1, 1, 1.0), source_row(latest, "mock-b", 1, 1, 1.0),
        source_row(second_topic, "mock-a", 0, 0, 0.0), source_row(second_topic, "mock-b", 1, 1, 1.0),
    ]
    publishers = [
        publisher_row(earlier, "publisher-a", 0, 0, 0.0), publisher_row(earlier, None, 0, None, None),
        publisher_row(latest, "publisher-a", 1, 1, 1.0), publisher_row(latest, None, 1, None, None),
        publisher_row(second_topic, "publisher-a", 0, 0, 0.0), publisher_row(second_topic, None, 1, None, None),
    ]
    documents = [
        {**key, "title": f"Synthetic {key['doc_id']}", "canonical_url": f"https://example.invalid/{key['doc_id']}",
         "embedding_key": digest(["embedding", key]), "vector_sha256": digest(["vector", key])}
        for key in (DOC_A, DOC_B, DOC_C)
    ]
    memberships = [{"topic_id": topic, **key}
                   for topic, key in (("topic-a", DOC_A), ("topic-a", DOC_B), ("topic-b", DOC_B))]
    events = [{"topic_id": "topic-a", "event_generation": EVENT_GENERATION, "event_id": "event-a",
               "evidence": [DOC_A, DOC_B]}] if event_links else []
    return {"topics": topics, "topic_windows": windows, "topic_latest_windows": [latest, second_topic],
            "topic_window_sources": sources, "topic_window_publishers": publishers, "documents": documents,
            "topic_documents": memberships, "topic_events": events}


def industry_rows() -> dict[str, list[dict]]:
    common = {"schema_version": 1, "dataset": DATASET, "generation_id": INDUSTRY_GENERATION,
              "topic_gold_generation": PARENT}
    main = {**common, "topic_id": "topic-a"}
    statuses = [
        {**common, "topic_id": topic, "mapping_status": status, "reason_code": reason, "profile_count": 1,
         "official_product_count": 3, "eligible_document_count": count, "candidate_count": mapped,
         "mapped_count": mapped}
        for topic, status, reason, count, mapped in (
            ("topic-a", "mapped", None, 2, 1),
            ("topic-b", "no_match", "partial_profile_scope", 1, 0),
            ("topic-c", "inactive", "catalog_inactive", 0, 0),
        )
    ]
    mappings = [{**main, "industry_code": "A", "profile_version": "fixture", "description_ref": "fixture:A",
                 "relevance_score": 0.9, "rank": 1}]
    evidence = [{**main, **DOC_A, "industry_code": "A", "embedding_key": digest(["embedding", DOC_A]),
                 "vector_sha256": digest(["vector", DOC_A]), "analysis_decision_id": digest("fixture-decision"),
                 "document_relevance_score": 0.9, "evidence_rank": 1}]
    nodes = [{**main, "industry_code": code, "industry_name": name, "is_mapped": code == "A"}
             for code, name in (("A", "공급"), ("C01", "가공"), ("C05", "사용"))]
    edges = [{**main, "source_sha256": SOURCE_HASH, "cell": cell, "supplier_code": supplier, "using_code": user,
              "amount_million_krw": amount}
             for cell, supplier, user, amount in (("E7", "A", "C01", -10), ("I9", "C01", "C05", 7))]
    paths = [{**main, "route_id": digest(["A", "supply_downstream", size]),
              "anchor_industry_code": "A", "direction": "supply_downstream", "hop_count": size,
              "path_codes": ["A", "C01", "C05"][:size + 1], "cells": ["E7", "I9"][:size]}
             for size in (1, 2)]
    return {"topic_industry_status": statuses, "topic_industries": mappings, "topic_industry_evidence": evidence,
            "topic_industry_nodes": nodes, "topic_industry_edges": edges, "topic_industry_paths": paths}


@dataclass
class TopicFixture:
    repository: TopicServingRepository
    authority: TopicFixtureAuthority
    rows: dict[str, list[dict]]
    features: dict
    reference: PublicationRef | None = None

    @property
    def generation(self) -> str:
        assert self.reference is not None
        return self.reference.generation

    @property
    def publication(self) -> str | None:
        assert self.reference is not None
        return self.reference.publication

    @property
    def folder(self) -> Path:
        return self._saved()[0]

    @property
    def manifest(self) -> dict:
        return self._saved()[1]

    def _saved(self) -> tuple[Path, dict]:
        return read_manifest(self.repository.root, self.generation, self.publication)

    def _write(self, stage: Path) -> dict:
        return {name: stage_table(stage, name, self.rows.get(name, ())) for name in sorted(tables_for(self.features))}

    def republish(self) -> PublicationRef:
        saved = publish(self.repository.root, self.authority.common, self.features, self._write, lambda _: nullcontext())
        self.reference = PublicationRef(saved["generation"], saved["publication"])
        return self.reference

    def _install_v1(self) -> None:
        root, parent = self.repository.root, self.authority.common
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        stage = root / "v1-stage"
        stage.mkdir(mode=0o700)
        tables = {name: verify_table(stage, name, proof) for name, proof in self._write(stage).items()}
        identity = {"parent": parent, "features": self.features, "tables": tables}
        generation = digest(identity)
        atomic_json(stage / "manifest.json", {"schema_version": 1, "generation": generation,
                                               "identity": identity, "published_at": END})
        generations = root / "generations"
        generations.mkdir(mode=0o700)
        stage.rename(generations / generation)
        atomic_json(root / "current.json", {
            "parent": PARENT, "current": generation, "previous": None,
            "analysis_as_of": parent["analysis_as_of"], "input_as_of": parent["input_as_of"],
        })
        self.reference = PublicationRef(generation)


def topic_fixture(root: Path, *, version: Literal[1, 2] = 2, industry: bool = True, event_links: bool = True,
                  display: bool = True, empty: bool = False, search_reference: dict | None = None) -> TopicFixture:
    parent = {
        "dataset": DATASET, "namespace": "active", "analysis_mode": "pit", "topic_gold_generation": PARENT,
        "analysis_as_of": END, "input_as_of": END, "embedding_space": asdict(SPACE),
        **{key: digest(key) for key in ("g01_settings_id", "g01_manifest_sha256", "g01_capture_sha256",
                                      "topic_catalog_generation", "topic_input_generation", "silver_snapshot",
                                      "coverage_snapshot", "rights_generation", "topic_policy_key")},
        "silver_batches": ["00000000000000000000"],
    }
    authority = TopicFixtureAuthority(root, parent)
    authority.rights = display_rights(display=display)
    authority.search_reference = search_reference
    features = {"industry": binding("ready", INDUSTRY_REF) if industry else binding("not_ready"),
                "search": binding("ready", search_reference) if search_reference is not None else binding("not_ready")}
    rows = {} if empty else core_rows(event_links=event_links)
    if industry and not empty:
        rows.update(industry_rows())
    fixture = TopicFixture(TopicServingRepository(root, authority), authority, rows, features)
    if version == 1:
        fixture._install_v1()
    else:
        fixture.republish()
    return fixture
