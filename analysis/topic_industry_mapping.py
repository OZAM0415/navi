"""Topic industry candidate selection and verified profile inputs."""
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import urlsplit

from ai.contract import MAX_TEXT
from analysis.events import EmbeddingSpace, cosine, digest, utc
from analysis.industry import TradeTable
from analysis.industry_mapping import CLASSIFICATION, Profile, read_profiles
from analysis.real_preview import validate_topic_space
from analysis.source_rights import nonempty, unique_fields
from analysis.topic_industry_rights import PROFILE_FIELDS, REAL_METHOD, profile_revision, valid_hash

ALGORITHM = "topic-industry-centroid-evidence-v1"


@dataclass(frozen=True)
class IndustrySettings:
    candidate_min_score: float
    evidence_min_score: float
    max_candidates: int
    max_hops: int

    def __post_init__(self) -> None:
        for threshold in (self.candidate_min_score, self.evidence_min_score):
            if type(threshold) not in (float, int) or not 0 < threshold <= 1:
                raise ValueError("Expected explicit industry thresholds in (0, 1]")
        if type(self.max_candidates) is not int or not 1 <= self.max_candidates <= 33:
            raise ValueError("max_candidates must be between 1 and 33")
        if type(self.max_hops) is not int or self.max_hops not in (1, 2):
            raise ValueError("max_hops must be 1 or 2")


@dataclass(frozen=True)
class ProfileSet:
    version: str
    generation_method: str
    sha256: str
    profiles: dict[str, Profile]
    verification: dict[str, dict] | None = None


def load_profile_set(data: bytes, table: TradeTable, space: EmbeddingSpace) -> ProfileSet:
    raw = json.loads(data, object_pairs_hook=unique_fields)
    if not isinstance(raw, dict):
        raise ValueError("Expected a versioned industry profile object")
    version = raw.get("profile_version")
    method = raw.get("generation_method")
    if space.dataset == "real":
        validate_topic_space(space)
        return load_verified_profiles(raw, data, table, space)
    if method != "synthetic_fixture" or not isinstance(version, str) or not version.strip():
        raise ValueError("Expected versioned synthetic industry profiles")
    return ProfileSet(version, method, sha256(data).hexdigest(), read_profiles(data, table, space))


def valid_source_reference(value: dict) -> bool:
    if (not isinstance(value, dict) or set(value) != {"url", "locator", "sha256"}
            or not nonempty(value["url"]) or not nonempty(value["locator"]) or not valid_hash(value["sha256"])):
        return False
    url = urlsplit(value["url"])
    return url.scheme == "https" and bool(url.hostname) and url.username is None and url.password is None


def profile_text_records(raw: dict, table: TradeTable, space: EmbeddingSpace):
    if (type(raw.get("schema_version")) is not int or raw["schema_version"] != 1
            or raw.get("classification") != CLASSIFICATION or raw.get("generation_method") != REAL_METHOD
            or raw.get("trade_table_sha256") != table.source_sha256 or not nonempty(raw.get("profile_version"))
            or EmbeddingSpace(**raw["space"]) != space):
        raise ValueError("Expected approved BOK industry profiles in the pinned CUDA space")
    known = {product.code: product.name for product in table.products}
    records = raw["profiles"]
    if (not isinstance(records, list) or len(known) != 33 or len(records) != 33
            or {record["code"] for record in records} != known.keys()):
        raise ValueError("Verified industry profiles must cover each of the 33 official BOK codes exactly once")
    for record in records:
        code = record["code"]
        name, definition, scope, products = (record[key] for key in PROFILE_FIELDS)
        sources = record["source_references"]
        if (name != known[code] or not nonempty(definition) or not nonempty(scope)
                or not isinstance(products, list) or not products
                or not all(map(nonempty, products)) or set(sources) != set(PROFILE_FIELDS)
                or not all(valid_source_reference(ref) for ref in sources.values())
                or not all(nonempty(record[key]) for key in ("reviewed_by", "review_ref", "description_ref"))):
            raise ValueError("Expected the official industry name and reviewed definitions, scope and source references")
        description = "\n".join((name.strip(), definition.strip(), scope.strip(), *(p.strip() for p in products)))
        if len(description) > MAX_TEXT or record["description"] != description:
            raise ValueError("Invalid real industry profile text")
        yield record, description, profile_revision(raw["profile_version"], raw["trade_table_sha256"], record)


def load_verified_profiles(raw: dict, data: bytes, table: TradeTable, space: EmbeddingSpace) -> ProfileSet:
    profiles, verification = {}, {}
    for record, description, revision in profile_text_records(raw, table, space):
        code = record["code"]
        vector = record["vector"]
        inferred = record["inference"]
        inferred_at = utc(inferred["inferred_at"])
        if (len(vector) != space.dimension or any(type(value) not in (int, float) for value in vector)
                or not math.isclose(math.hypot(*vector), 1, rel_tol=0, abs_tol=1e-5)
                or inferred_at > utc(datetime.now(UTC).isoformat())
                or not all(valid_hash(inferred[key]) for key in ("request_sha256", "response_sha256"))
                or inferred["text_sha256"] != digest(description) or inferred["vector_sha256"] != digest(vector)):
            raise ValueError("Invalid real industry profile text, unit vector or inference evidence")
        profiles[code] = Profile(code, description, record["description_ref"], tuple(vector))
        verification[code] = {
            "revision_id": revision,
            "review_ref": record["review_ref"], "inferred_at": inferred_at,
            **{key: inferred[key] for key in ("text_sha256", "vector_sha256", "request_sha256", "response_sha256")},
        }
    return ProfileSet(raw["profile_version"], REAL_METHOD, sha256(data).hexdigest(), profiles, verification)


def shortlist(
    centroid: list[float] | None, profiles: dict[str, Profile], settings: IndustrySettings,
) -> list[tuple[str, float]]:
    if centroid is None:
        return []
    dimension = len(next(iter(profiles.values())).vector)
    if (len(centroid) != dimension or any(type(value) not in (int, float) for value in centroid)
            or not math.isclose(math.hypot(*centroid), 1, rel_tol=0, abs_tol=1e-5)):
        raise ValueError("Expected a finite unit Topic centroid in the profile space")
    scored = [(code, cosine(tuple(centroid), profile.vector)) for code, profile in profiles.items()]
    return sorted(((code, score) for code, score in scored if score >= settings.candidate_min_score),
                  key=lambda row: (-row[1], row[0]))[:settings.max_candidates]
