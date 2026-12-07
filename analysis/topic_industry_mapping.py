"""Synthetic Topic industry candidate selection in a single validated space."""
import json
import math
from dataclasses import dataclass
from hashlib import sha256

from analysis.events import EmbeddingSpace, cosine
from analysis.industry import TradeTable
from analysis.industry_mapping import Profile, read_profiles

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
                raise ValueError("Expected explicit synthetic thresholds in (0, 1]")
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


def load_profile_set(data: bytes, table: TradeTable, space: EmbeddingSpace) -> ProfileSet:
    raw = json.loads(data)
    version = raw.get("profile_version")
    method = raw.get("generation_method")
    if (space.dataset != "mock" or method != "synthetic_fixture"
            or not isinstance(version, str) or not version.strip()):
        raise ValueError("Expected versioned synthetic industry profiles")
    return ProfileSet(version, method, sha256(data).hexdigest(), read_profiles(data, table, space))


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
