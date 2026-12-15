"""Assemble the capped public graph from finalized I01 parts."""

from collections import defaultdict
from collections.abc import Mapping
from itertools import pairwise

from api.topic_schemas import TopicIndustryGraph


def industry_graph(
    parts: Mapping[str, dict], provenance: dict, *,
    max_hops: int, node_limit: int, edge_limit: int, path_limit: int,
) -> TopicIndustryGraph:
    status, = parts["topic_industry_status"]["rows"]
    nodes = {row["industry_code"]: row for row in parts["topic_industry_nodes"]["rows"]}
    edges = {(row["source_sha256"], row["cell"]): row for row in parts["topic_industry_edges"]["rows"]}
    routes = sorted(
        (row for row in parts["topic_industry_paths"]["rows"] if row["hop_count"] <= max_hops),
        key=lambda row: (row["hop_count"], row["path_codes"], row["route_id"]),
    )
    workbook = provenance["source_sha256"]
    eligible_codes = {code for code, node in nodes.items() if node["is_mapped"]}
    eligible_keys = set()
    route_keys = []
    for route in routes:
        codes = route["path_codes"]
        keys = tuple((workbook, cell) for cell in route["cells"])
        if len(keys) != route["hop_count"] or len(codes) != len(keys) + 1:
            raise ValueError("Pinned industry path has inconsistent segment lengths")
        for key, segment in zip(keys, pairwise(codes), strict=True):
            edge = edges.get(key)
            if edge is None or (edge["supplier_code"], edge["using_code"]) != segment:
                raise ValueError("Pinned industry path has no matching edge")
        route_keys.append((route, keys))
        eligible_keys.update(keys)
        eligible_codes.update(codes)
    if not eligible_codes <= nodes.keys():
        raise ValueError("Pinned industry graph has a missing node")

    ordered_codes = sorted(eligible_codes, key=lambda code: (not nodes[code]["is_mapped"], code))
    ordered_keys = sorted(eligible_keys)
    kept_codes = ordered_codes[:node_limit]
    retained_codes = set(kept_codes)
    kept_keys = [key for key in ordered_keys
                 if {edges[key]["supplier_code"], edges[key]["using_code"]} <= retained_codes][:edge_limit]
    retained_keys = set(kept_keys)
    kept_routes = [(route, keys) for route, keys in route_keys if retained_keys.issuperset(keys)][:path_limit]
    paths = [{**route, "edge_ids": [f"{source}:{cell}" for source, cell in keys]} for route, keys in kept_routes]

    evidence = defaultdict(list)
    for item in parts["topic_industry_evidence"]["rows"]:
        evidence[item["industry_code"]].append(item)
    mappings = [{
        **row, "industry_name": nodes[row["industry_code"]]["industry_name"],
        "evidence": sorted(evidence[row["industry_code"]],
                           key=lambda item: (item["evidence_rank"], item["source"], item["doc_id"], item["revision_id"])),
    } for row in sorted(parts["topic_industries"]["rows"], key=lambda item: (item["rank"], item["industry_code"]))]
    return TopicIndustryGraph(
        status=status, provenance=provenance, mappings=mappings,
        nodes=[nodes[code] for code in kept_codes], edges=[edges[key] for key in kept_keys], paths=paths,
        max_hops=max_hops, node_limit=node_limit, edge_limit=edge_limit, path_limit=path_limit,
        total_nodes=len(ordered_codes), total_edges=len(ordered_keys), total_paths=len(routes),
        truncated=(len(kept_codes) < len(ordered_codes) or len(kept_keys) < len(ordered_keys)
                   or len(kept_routes) < len(routes)),
    )
