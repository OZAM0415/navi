"""Read-only queries against one captured Serving view."""

from fastapi import HTTPException

from ai.consumer import EmbeddingClient
from ai.contract import ContractError
from analysis.search_query import SemanticUnavailable, search_text
from api import schemas as s
from api.repository import View


def event(view: View, event_id: str) -> s.EventOverview:
    result = view.events.get(event_id)
    if result is None:
        raise HTTPException(404, "event_not_found")
    return result


def require_industry(view: View) -> None:
    if view.generation.industry_generation is None:
        raise HTTPException(503, "industry_not_ready")


def industry_event_ids(view: View, code: str) -> frozenset[str]:
    require_industry(view)
    return frozenset(event_id for event_id, rows in view.mappings.items() if any(
        row.industry_code == code and row.mapping_status == "mapped" for row in rows
    ))


def list_events(
    view: View, status: str | None, source: str | None, industry_code: str | None, order: str,
) -> list[s.EventOverview]:
    industry_ids = industry_event_ids(view, industry_code) if industry_code is not None else None
    selected = [row for row in view.events.values() if (status is None or status == row.status)
                and (source is None or source in row.sources) and (industry_ids is None or row.event_id in industry_ids)]

    def score(row: s.EventOverview) -> tuple[bool, float, str]:
        value = row.latest_window.trend_score if row.latest_window else None
        return (value is None, -value if value is not None else 0, row.event_id)

    if order == "trend":
        return sorted(selected, key=score)
    if order == "documents":
        return sorted(selected, key=lambda row: (-row.document_count, row.event_id))
    return sorted(selected, key=lambda row: (-row.last_observed_at.timestamp(), row.event_id))


def graph(view: View, event_id: str, max_hops: int, node_limit: int, edge_limit: int, path_limit: int) -> s.IndustryGraph:
    require_industry(view)
    all_paths = view.paths.get(event_id, ())
    paths = sorted((route for route in all_paths if route.hop_count <= max_hops),
                   key=lambda route: (route.hop_count, route.path_codes, route.route_id))
    cells = {link.cell for route in paths for link in route.links}
    all_nodes = view.nodes.get(event_id, ())
    codes = {code for route in paths for code in route.path_codes} | {node.industry_code for node in all_nodes if node.is_mapped}
    nodes = sorted((node for node in all_nodes if node.industry_code in codes), key=lambda row: (not row.is_mapped, row.id))
    edges = sorted((row for row in view.edges.get(event_id, ()) if row.cell in cells), key=lambda row: row.cell)
    retained = {node.id for node in nodes[:node_limit]}
    kept_edges = [row for row in edges if row.source in retained and row.target in retained][:edge_limit]
    kept_cells = {row.cell for row in kept_edges}
    kept_paths = [route for route in paths if all(link.cell in kept_cells for link in route.links)][:path_limit]
    return s.IndustryGraph(mappings=view.mappings.get(event_id, ()), nodes=nodes[:node_limit], edges=kept_edges,
                           paths=kept_paths, node_limit=node_limit, edge_limit=edge_limit, path_limit=path_limit,
                           max_hops=max_hops, total_nodes=len(all_nodes), total_edges=len(view.edges.get(event_id, ())),
                           total_paths=len(all_paths), truncated=(len(retained) < len(all_nodes)
                                                                  or len(kept_paths) < len(all_paths)
                                                                  or len(kept_edges) < len(view.edges.get(event_id, ()))))


def semantic_search(view: View, client: EmbeddingClient | None, request: s.SearchRequest) -> s.SearchResult:
    if view.search is None:
        raise HTTPException(503, "search_index_not_ready")
    if request.event_id is not None:
        event(view, request.event_id)
    eligible = None
    if request.industry_code is not None:
        event_ids = industry_event_ids(view, request.industry_code)
        eligible = (event_ids if request.target == "events" else frozenset(
            document.doc_id for event_id in event_ids for document in view.event_documents.get(event_id, ())
        ))
    index = view.search.documents if request.target == "documents" else view.search.events
    if not index.evidence or eligible == frozenset():
        return s.SearchResult(target=request.target, matches=[])
    if client is None:
        raise HTTPException(503, "embedding_unavailable")
    try:
        hits = search_text(view.search, client, request.target, request.query, request.top_k,
                           sources=frozenset(request.sources) if request.sources else None,
                           event_id=request.event_id, allowed_keys=eligible)
    except SemanticUnavailable as error:
        raise HTTPException(503, str(error)) from None
    except ContractError:
        raise HTTPException(422, "invalid_search_query") from None
    matches = [s.SearchMatch(key=hit.evidence.key, document=view.documents[hit.evidence.doc_id],
                             event_id=hit.evidence.event_id, cosine_similarity=hit.score,
                             event_title=view.events[hit.evidence.event_id].title if hit.evidence.event_id else None) for hit in hits]
    return s.SearchResult(target=request.target, matches=matches)
