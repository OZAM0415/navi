"""Count route fan-out and comparison cardinality from fixed synthetic assumptions."""
import argparse
import json
from pathlib import Path

from analysis.industry import load_trade_table
from analysis.industry_mapping import path_rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--topics", type=int, nargs="+", default=[1, 10, 100])
    parser.add_argument("--members", type=int, default=3, help="Catalog memberships per hypothetical Topic")
    args = parser.parse_args()
    if args.members < 1 or any(count < 1 for count in args.topics):
        parser.error("Positive Topic and membership counts are required")
    table = load_trade_table(args.workbook)
    anchors = {"A", "C01"}
    for max_hops in (1, 2):
        routes = list(path_rows(table, anchors, max_hops))
        edges = {edge["cell"] for route in routes for edge in route["links"]}
        nodes = {code for route in routes for code in route["path_codes"]} | anchors
        for topics in args.topics:
            print(json.dumps({
                "max_hops": max_hops, "topics": topics, "members_per_topic": args.members,
                "graph_nodes": topics * len(nodes), "graph_routes": topics * len(routes),
                "edge_occurrences": topics * sum(route["hop_count"] for route in routes),
                "unique_edges_per_topic_summed": topics * len(edges), "distinct_official_cells": len(edges),
                "centroid_comparisons": topics * len(table.products),
                "candidate_document_comparisons": topics * len(anchors) * args.members,
                "all_industry_document_comparisons": topics * len(table.products) * args.members,
            }))


if __name__ == "__main__":
    main()
