"""Construct the server-selected, Spark-free active Topic repository."""

from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topic_serving_inputs import Authority, IndustryLocation, SearchLocation
from analysis.topics import load_policy, load_space
from api.topic_serving import TopicServingRepository
from jobs.batch.topic_gold_inputs import Inputs
from jobs.batch.topic_input import TopicInputs


class TopicProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    serving_root: Path
    topic_gold_profile: Path
    silver: Path
    collections: Path
    input: Path
    catalog: Path
    rights: Path
    space: Path
    policy: Path
    industry_profile: Path | None = None
    industry_captures: Path | None = None
    search_root: Path | None = None
    search_snapshots: tuple[Path, ...] = ()

    @model_validator(mode="after")
    def check_paths(self) -> Self:
        if (self.industry_profile is None) != (self.industry_captures is None):
            raise ValueError("I01 requires its profile and captures")
        if (self.search_root is not None) != bool(self.search_snapshots):
            raise ValueError("F01 requires its root and exact source snapshots")
        paths = (value for name, value in self if name != "search_snapshots" and value is not None)
        if any(not path.is_absolute() for path in (*paths, *self.search_snapshots)):
            raise ValueError("Topic profile requires absolute paths")
        return self

    def repository(self) -> TopicServingRepository:
        space = load_space(self.space)
        if space.dataset != "mock" or self.topic_gold_profile.parts[-4:-1] != ("v1", "mock", "active"):
            raise ValueError("Topic HTTP requires an active mock profile")
        inputs = Inputs(self.silver, self.collections,
                        TopicInputs(self.input, RightsStore(self.rights), space),
                        TopicCatalog(self.catalog, space, load_policy(self.policy)))
        industry = IndustryLocation(self.industry_profile, self.industry_captures) if self.industry_profile else None
        search = SearchLocation(self.search_root, self.search_snapshots) if self.search_root else None
        return TopicServingRepository(self.serving_root, Authority(
            inputs, self.topic_gold_profile, "pit", True, industry, search,
        ))
