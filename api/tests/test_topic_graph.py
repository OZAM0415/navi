import pytest

from api.topic_graph import industry_graph

WORKBOOK = "a" * 64
OTHER_WORKBOOK = "b" * 64
PROVENANCE = {
    "publisher": "한국은행", "distributor": "KOSIS", "source_url": "https://example.invalid/trade",
    "source_sha256": WORKBOOK, "reference_year": 2020, "price_basis": "producer_price",
    "unit": "million_KRW", "sheet": "fixture-sheet",
}
DEFAULT_LIMITS = {"max_hops": 2, "node_limit": 40, "edge_limit": 150, "path_limit": 100}


def _node(code, *, mapped=False):
    return {"industry_code": code, "industry_name": f"Industry {code}", "is_mapped": mapped}


def _edge(cell, start, end, amount, *, workbook=WORKBOOK):
    return {"source_sha256": workbook, "cell": cell, "supplier_code": start, "using_code": end,
            "amount_million_krw": amount}


def _path(route, codes, cells, direction="supply_downstream"):
    return {"route_id": route, "path_codes": codes, "cells": cells, "hop_count": len(cells),
            "direction": direction, "anchor_industry_code": "A"}


@pytest.fixture
def parts():
    rows = {
        "status": [{"mapping_status": "mapped", "reason_code": None, "eligible_document_count": 1,
                    "profile_count": 1, "official_product_count": 4, "candidate_count": 1, "mapped_count": 1}],
        "nodes": [_node("D"), _node("B"), _node("A", mapped=True), _node("C")],
        "edges": [
            _edge("E7", "A", "B", 999, workbook=OTHER_WORKBOOK), _edge("G9", "B", "D", 733),
            _edge("F8", "C", "A", 100), _edge("E7", "A", "B", -10), _edge("D1", "A", "A", 12),
        ],
        "paths": [
            _path("long", ["A", "B", "D"], ["E7", "G9"]),
            _path("up", ["C", "A"], ["F8"], "demand_upstream"),
            _path("direct", ["A", "B"], ["E7"]),
            _path("self", ["A", "A"], ["D1"], "within_industry"),
        ],
        "evidence": [{"industry_code": "A", "source": "mock", "doc_id": "doc", "revision_id": "rev",
                      "document_relevance_score": 0.9, "evidence_rank": 1, "analysis_decision_id": "private"}],
    }
    return {
        **{f"topic_industry_{name}": {"rows": items} for name, items in rows.items()},
        "topic_industries": {"rows": [{"industry_code": "A", "rank": 1, "relevance_score": 0.8}]},
    }


def test_graph_joins_ordered_segments_with_exact_workbook_cells_and_signed_amount(parts):
    graph = industry_graph(parts, PROVENANCE, **DEFAULT_LIMITS)
    assert [node.id for node in graph.nodes] == ["A", "B", "C", "D"]
    assert [edge.cell for edge in graph.edges] == ["D1", "E7", "F8", "G9"]
    assert [path.route_id for path in graph.paths] == ["self", "direct", "up", "long"]
    assert graph.paths[0].path_codes == ("A", "A")
    assert graph.paths[2].path_codes == ("C", "A")
    assert graph.paths[3].edge_ids == (f"{WORKBOOK}:E7", f"{WORKBOOK}:G9")
    assert graph.edges[1].amount_million_krw == -10
    assert not graph.truncated
    assert graph.provenance.source_sha256 == WORKBOOK
    evidence, = graph.mappings[0].evidence
    assert evidence.model_dump() == {"source": "mock", "doc_id": "doc", "revision_id": "rev",
                                     "document_relevance_score": 0.9, "evidence_rank": 1}


def test_hop_filter_defines_pre_cap_totals_without_truncating(parts):
    graph = industry_graph(parts, PROVENANCE, **{**DEFAULT_LIMITS, "max_hops": 1})
    assert (graph.total_nodes, graph.total_edges, graph.total_paths) == (3, 3, 3)
    assert not graph.truncated
    assert [node.id for node in graph.nodes] == ["A", "B", "C"]
    assert all(path.hop_count == 1 for path in graph.paths)


@pytest.mark.parametrize("limits", [
    {"node_limit": 2, "edge_limit": 1}, {"node_limit": 2}, {"edge_limit": 2}, {"path_limit": 1},
])
def test_caps_preserve_endpoints_and_path_references(parts, limits):
    graph = industry_graph(parts, PROVENANCE, **{**DEFAULT_LIMITS, **limits})
    assert (graph.total_nodes, graph.total_edges, graph.total_paths) == (4, 4, 4)
    assert graph.truncated
    assert len(graph.nodes) <= graph.node_limit
    assert len(graph.edges) <= graph.edge_limit
    assert len(graph.paths) <= graph.path_limit
    assert len(graph.mappings) == 1
    node_ids = {node.id for node in graph.nodes}
    edges = {edge.id: edge for edge in graph.edges}
    assert all({edge.source, edge.target} <= node_ids for edge in edges.values())
    for path in graph.paths:
        assert [(edges[edge_id].source, edges[edge_id].target) for edge_id in path.edge_ids] == list(
            zip(path.path_codes, path.path_codes[1:])
        )


@pytest.mark.parametrize("fault", ["missing_edges", "different_direction", "missing_node"])
def test_inconsistent_pinned_graph_fails_closed(parts, fault):
    if fault == "missing_edges":
        parts["topic_industry_edges"]["rows"] = [
            row for row in parts["topic_industry_edges"]["rows"]
            if row["source_sha256"] != WORKBOOK or row["cell"] != "E7"
        ]
    elif fault == "different_direction":
        edge = next(row for row in parts["topic_industry_edges"]["rows"] if row["cell"] == "G9")
        edge.update(supplier_code="D", using_code="B")
    else:
        parts["topic_industry_nodes"]["rows"] = [row for row in parts["topic_industry_nodes"]["rows"]
                                                 if row["industry_code"] != "B"]
    with pytest.raises(ValueError, match="Pinned industry"):
        industry_graph(parts, PROVENANCE, **DEFAULT_LIMITS)


def test_known_no_match_is_ready_and_empty(parts):
    for name, part in parts.items():
        if name != "topic_industry_status":
            part["rows"] = []
    parts["topic_industry_status"]["rows"][0].update(mapping_status="no_match", candidate_count=0, mapped_count=0)
    graph = industry_graph(parts, PROVENANCE, **DEFAULT_LIMITS)
    assert graph.status.mapping_status == "no_match"
    assert graph.nodes == graph.edges == graph.paths == graph.mappings == []
    assert (graph.total_nodes, graph.total_edges, graph.total_paths, graph.truncated) == (0, 0, 0, False)
