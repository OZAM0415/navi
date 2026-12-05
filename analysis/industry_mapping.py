"""Match event representatives to BOK products and trace observed trade routes."""
import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass

from analysis.events import Catalog, EmbeddingSpace, cosine, digest, require_space, unit
from analysis.industry import SOURCE_URL, SHEET_NAME, TradeTable, Transaction, trade_paths

ALGORITHM = "event-industry-cosine-v1"
CLASSIFICATION = "BOK_2020_NATIONAL_PRODUCT_LARGE_CLASS"
UNIT = "million_KRW"
LIMITATIONS = (
    "bok_2020_structure",
    "intermediate_transactions_at_producer_prices",
    "semantic_relevance_only",
    "no_causal_effect_estimate",
)


@dataclass(frozen=True)
class Profile:
    code: str
    description: str
    description_ref: str
    vector: tuple[float, ...]


def read_profiles(data: bytes, table: TradeTable, space: EmbeddingSpace) -> dict[str, Profile]:
    raw = json.loads(data)
    if raw.get("schema_version") != 1 or raw.get("classification") != CLASSIFICATION:
        raise ValueError("Expected a versioned BOK product embedding set")
    if EmbeddingSpace(**raw["space"]) != space:
        raise ValueError("Industry profiles and events belong to different embedding spaces")
    known = {product.code for product in table.products}
    profiles: dict[str, Profile] = {}
    for record in raw["profiles"]:
        profile = Profile(**record)
        if profile.code not in known or profile.code in profiles:
            raise ValueError("Unknown or duplicate BOK product code")
        if not all(isinstance(value, str) and value.strip() for value in (profile.description, profile.description_ref)):
            raise ValueError("A description and its reference are required")
        if len(profile.vector) != space.dimension or any(type(value) not in (int, float) for value in profile.vector):
            raise ValueError("Invalid industry vector dimension or component type")
        profiles[profile.code] = Profile(profile.code, profile.description, profile.description_ref, unit(profile.vector))
    if not profiles:
        raise ValueError("Expected at least one industry profile")
    return profiles


def mapping_rows(
    catalog: Catalog, table: TradeTable, profiles: dict[str, Profile], min_score: float, max_matches: int,
) -> Iterator[dict]:
    if not 0 < min_score <= 1 or type(max_matches) is not int or not 1 <= max_matches <= len(table.products):
        raise ValueError("Invalid experiment threshold or maximum matches")
    names = {product.code: product.name for product in table.products}
    for event in catalog.events:
        doc = event.representative
        require_space(catalog.space, doc)
        evidence = {
            "event_id": event.event_id, "doc_id": doc.doc_id, "revision_id": doc.revision_id,
            "profile_count": len(profiles), "official_product_count": len(table.products),
        }
        if not event.members:
            yield {**evidence, "mapping_status": "no_current_members"}
            continue
        scores = sorted(((cosine(doc.vector, profile.vector), profile.code) for profile in profiles.values()),
                        key=lambda pair: (-pair[0], pair[1]))
        qualified = [(score, code) for score, code in scores if score >= min_score][:max_matches]
        if not qualified:
            yield {**evidence, "mapping_status": "no_match"}
        for position, (score, code) in enumerate(qualified, 1):
            profile = profiles[code]
            yield {
                **evidence, "mapping_status": "mapped", "industry_code": code, "industry_name": names[code],
                "relevance_score": score, "rank": position, "description": profile.description,
                "description_ref": profile.description_ref,
            }


def path_rows(table: TradeTable, anchors: set[str], max_hops: int) -> Iterator[dict]:
    codes = {product.code for product in table.products}
    if anchors - codes:
        raise ValueError("Unknown BOK anchor code")
    if max_hops not in (1, 2):
        raise ValueError("Maximum hops must be one or two")
    if not anchors:
        return
    for supplier in sorted(codes):
        for route in trade_paths(table, supplier, max_hops):
            end = route[-1].using_code
            if supplier == end and supplier in anchors:
                yield format_path(supplier, "within_industry", route)
            else:
                if supplier in anchors:
                    yield format_path(supplier, "supply_downstream", route)
                if end in anchors:
                    yield format_path(end, "demand_upstream", route)


def format_path(anchor: str, direction: str, route: tuple[Transaction, ...]) -> dict:
    route_codes = [route[0].supplier_code, *(edge.using_code for edge in route)]
    return {
        "industry_code": anchor, "direction": direction, "hop_count": len(route), "path_codes": route_codes,
        "route_id": digest([anchor, direction, route_codes, [edge.cell for edge in route]]),
        "links": [asdict(edge) for edge in route],
    }


def table_evidence(table: TradeTable) -> dict:
    return {"publisher": "한국은행", "distributor": "KOSIS", "source_url": SOURCE_URL, "source_sha256": table.source_sha256,
            "reference_year": 2020, "price_basis": "producer_price", "unit": UNIT, "sheet": SHEET_NAME}
