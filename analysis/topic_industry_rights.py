"""Validate fixed I01 profile evidence and read legacy policy-bound publications."""
from datetime import datetime

from ai.contract import REAL_PROFILE_SOURCE
from analysis.events import digest, utc
from analysis.search_contract import HASH
from analysis.source_rights import nonempty
from analysis.source_scope import Eligibility, SourceScope

APPROVED_BOK_SHA256 = "52ead6419ade844a6db720885bf8ef9e8212f73b3459f9cb6174879a1c2b3858"
PROFILE_SOURCE = REAL_PROFILE_SOURCE
REAL_METHOD = "approved_bok_cuda"
PROFILE_FIELDS = ("official_name", "definition", "included_scope", "representative_products")


def profile_revision(version: str, table_sha: str, record: dict) -> str:
    """Identify source text and evidence before sending the text to the encoder."""
    return digest([version, table_sha, {k: v for k, v in record.items() if k not in ("vector", "inference")}])


def valid_hash(value: object) -> bool:
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def require_profile_evidence(assets: dict, available_at: str) -> dict:
    profiles = assets["profiles"]
    verified = profiles.get("verification")
    if (profiles["generation_method"] != REAL_METHOD
            or assets["table"]["source_sha256"] != APPROVED_BOK_SHA256
            or profiles["official_product_count"] != 33 or profiles["profile_count"] != 33
            or not isinstance(verified, dict) or len(verified) != 33
            or verified.keys() != profiles["description_refs"].keys() or not valid_hash(profiles["sha256"])):
        raise PermissionError("No complete verified real industry profiles are available")
    captured = datetime.fromisoformat(utc(available_at))
    for code, proof in verified.items():
        inference = datetime.fromisoformat(utc(proof["inferred_at"]))
        if (not nonempty(code) or not nonempty(proof["review_ref"]) or inference > captured
                or not all(valid_hash(proof[key]) for key in (
                    "revision_id", "text_sha256", "vector_sha256", "request_sha256", "response_sha256",
                ))):
            raise ValueError("Invalid captured real industry profile proof")
    return verified


def require_profile_rights(assets: dict, rights: Eligibility, available_at: str, now: datetime) -> None:
    verified = require_profile_evidence(assets, available_at)
    if isinstance(rights, SourceScope):
        if rights.dataset != "real":
            raise ValueError("Real industry profiles require the real dataset")
        return
    captured = datetime.fromisoformat(utc(available_at))
    for code, proof in verified.items():
        inference = datetime.fromisoformat(utc(proof["inferred_at"]))
        ref = ("real", PROFILE_SOURCE, code, proof["revision_id"])
        operations = (
            ("embed", ("description",), inference),
            ("persist_metadata", (*PROFILE_FIELDS, "description_ref"), captured),
            ("persist_vector", ("vector",), captured),
            ("analyze", ("vector",), captured),
            ("persist_metadata", (*PROFILE_FIELDS, "description_ref"), now),
            ("persist_vector", ("vector",), now),
            ("analyze", ("vector",), now),
            ("display_evidence", ("description_ref",), now),
        )
        if any(rights.decide(*ref, purpose, fields, at=at).status != "allowed"
               for purpose, fields, at in operations):
            raise PermissionError("Industry profile use requires verified current and historical rights")
