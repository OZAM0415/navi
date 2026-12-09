"""Construct the server-selected, Spark-free active Topic repository."""

from pathlib import Path
from threading import Lock
from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from analysis.real_preview import validate_topic_space
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topic_serving_inputs import Authority, IndustryLocation, SearchLocation
from analysis.topic_serving_store import INVALID
from analysis.topics import load_policy, load_space
from api.topic_serving import TopicServingRepository, TopicServingView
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
        if any(not path.is_absolute() for path in self.paths()):
            raise ValueError("Topic profile requires absolute paths")
        return self

    def paths(self, *, collection_at: Path | None = None) -> tuple[Path, ...]:
        paths = (value for name, value in self
                 if name != "search_snapshots" and value is not None
                 and (name != "collections" or value != collection_at))
        return (*paths, *self.search_snapshots)

    def repository(self, *, real_preview_root: Path | None = None) -> TopicServingRepository:
        dataset = "mock" if real_preview_root is None else "real"
        if real_preview_root is not None:
            if any(real_preview_root not in path.parents or path.resolve() != path
                   for path in self.paths(collection_at=real_preview_root)):
                raise ValueError("Topic preview paths must be inside the isolated root without symlinks")
            if self.silver.parts[-2:] != ("v1", "real"):
                raise ValueError("Topic preview requires the v1/real Silver partition")
        space = load_space(self.space)
        if space.dataset != dataset or self.topic_gold_profile.parts[-4:-1] != ("v1", dataset, "active"):
            raise ValueError("Topic HTTP requires the server-selected active dataset profile")
        validate_topic_space(space)
        inputs = Inputs(self.silver, self.collections,
                        TopicInputs(self.input, RightsStore(self.rights), space),
                        TopicCatalog(self.catalog, space, load_policy(self.policy)))
        industry = IndustryLocation(self.industry_profile, self.industry_captures) if self.industry_profile else None
        search = SearchLocation(self.search_root, self.search_snapshots) if self.search_root else None
        return TopicServingRepository(self.serving_root, Authority(
            inputs, self.topic_gold_profile, "pit", True, industry, search,
        ))


class RealTopicRepository:
    """Open the writer-published profile and keep each request on one repository."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = Lock()
        self._contents: bytes | None = None
        self._repository: TopicServingRepository | None = None

    def open_active(self, *, allow_fallback: bool = False) -> TopicServingView | None:
        with self._lock:
            try:
                root = self.root
                profile = root / "topic-profile.json"
                if (not root.is_absolute() or root.resolve() != root
                        or profile.is_symlink() or not profile.is_file()):
                    raise ValueError("Real Topic profile must be local to its configured root")
                contents = profile.read_bytes()
                if contents != self._contents:
                    self._repository = TopicProfile.model_validate_json(contents).repository(real_preview_root=root)
                    self._contents = contents
            except (*INVALID, RuntimeError):
                self._contents = self._repository = None
            repository = self._repository
        return repository.open_active(allow_fallback=allow_fallback) if repository else None
