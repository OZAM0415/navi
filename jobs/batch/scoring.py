"""Spark expressions for experimental trend scoring over a dense calendar."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pyspark.sql import DataFrame

SCORING_VERSION = "trend-v1"
COMPONENTS = ("volume", "growth", "diversity", "persistence", "recency")
TIME_BASES = ("event_time", "published_at", "collected_at")


@dataclass(frozen=True)
class Settings:
    time_basis: str
    sources: tuple[str, ...]
    window_seconds: int
    report_windows: int
    baseline_windows: int
    min_baseline_windows: int
    min_baseline_documents: int
    persistence_windows: int
    allowed_lateness_seconds: int
    volume_cap: int
    growth_prior: float
    weights: dict[str, float] = field(default_factory=lambda: dict(zip(COMPONENTS, (0.4, 0.25, 0.15, 0.1, 0.1))))

    def __post_init__(self) -> None:
        if self.time_basis not in TIME_BASES or not isinstance(self.sources, (tuple, list)) or not self.sources:
            raise ValueError("Expected a time basis and unique source cohort")
        if any(not isinstance(source, str) or not source.strip() for source in self.sources):
            raise ValueError("Source codes must be nonempty strings")
        if len(set(self.sources)) != len(self.sources):
            raise ValueError("Source cohort contains duplicates")
        positive = (self.window_seconds, self.report_windows, self.baseline_windows, self.min_baseline_windows,
                    self.min_baseline_documents, self.persistence_windows, self.volume_cap)
        if any(type(value) is not int or value <= 0 for value in positive):
            raise ValueError("Window and sample sizes must be positive integers")
        if (type(self.allowed_lateness_seconds) is not int or self.allowed_lateness_seconds < 0
                or self.min_baseline_windows > self.baseline_windows
                or type(self.growth_prior) not in (float, int) or not math.isfinite(self.growth_prior)
                or self.growth_prior <= 0):
            raise ValueError("Invalid lateness, sample minimum, or growth prior")
        if (set(self.weights) != set(COMPONENTS)
                or any(type(value) not in (int, float) or not 0 <= value <= 1 for value in self.weights.values())
                or not math.isclose(sum(self.weights.values()), 1, rel_tol=0, abs_tol=1e-9)):
            raise ValueError("Expected five named weights summing to one")
        object.__setattr__(self, "sources", tuple(sorted(self.sources)))
        object.__setattr__(self, "weights", {name: self.weights[name] for name in COMPONENTS})


def score_windows(frame: DataFrame, settings: Settings, entity_key: str = "event_id") -> DataFrame:
    from pyspark.sql import Window, functions as F

    ordered = Window.partitionBy(entity_key).orderBy("window_epoch")
    history = ordered.rowsBetween(-settings.baseline_windows, -1)
    persistence = ordered.rowsBetween(1 - settings.persistence_windows, 0)
    complete = F.col("coverage_complete")
    observed = F.when(complete, F.col("document_count"))
    # The baseline counts eligible mentions in the pinned catalog after its first dated evidence.
    historical = F.when(
        complete & (F.col("window_epoch") >= F.col("first_dated_window"))
        & F.lit(settings.time_basis != "collected_at"), F.col("document_count"),
    )
    result = frame.withColumns({
        "baseline_windows_observed": F.count(historical).over(history),
        "baseline_total_documents": F.sum(historical).over(history),
        "baseline_mean": F.avg(historical).over(history),
        "persistence_windows_observed": F.count(observed).over(persistence),
        "active_windows": F.sum(F.when(observed > 0, 1).otherwise(0)).over(persistence),
    })
    result = result.withColumn("baseline_status", (
        F.when(F.lit(settings.time_basis == "collected_at"), F.lit("observation_only"))
        .when(F.col("baseline_windows_observed") < settings.min_baseline_windows, F.lit("insufficient_baseline"))
        .when(F.col("baseline_total_documents") == 0, F.lit("observed_zero"))
        .when(F.col("baseline_total_documents") < settings.min_baseline_documents, F.lit("insufficient_baseline"))
        .otherwise(F.lit("available"))
    ))
    usable_baseline = F.col("baseline_status").isin("available", "observed_zero")
    baseline = F.col("baseline_mean")
    count = F.col("document_count")
    relative = (count - baseline) / (baseline + F.lit(float(settings.growth_prior)))
    result = result.withColumns({
        "growth_raw_ratio": F.when(complete & (F.col("baseline_status") == "available"), F.try_divide(count - baseline, baseline)),
        "volume_score": F.when(complete, F.least(F.lit(1.0), F.log1p(count) / math.log1p(settings.volume_cap))),
        "growth_score": F.when(complete & usable_baseline, 0.5 + 0.5 * F.greatest(F.lit(-1.0), F.least(F.lit(1.0), relative))),
        "diversity_score": F.when(complete & (F.col("source_cohort_size") >= 2) & (count > 0), F.col("source_entropy")),
        "persistence_score": F.when(F.col("persistence_windows_observed") == settings.persistence_windows,
                                     F.col("active_windows") / settings.persistence_windows),
        "recency_score": F.when(complete & F.col("last_mention_epoch").isNotNull(),
                               (F.col("last_mention_epoch") - F.col("window_epoch")) / settings.window_seconds),
        "diversity_status": (F.when(~complete, F.lit("coverage_incomplete"))
                             .when(F.col("source_cohort_size") < 2, F.lit("single_source_cohort"))
                             .when(count == 0, F.lit("no_mentions"))
                             .when(F.col("source_count") == 1, F.lit("one_observed_source"))
                             .otherwise(F.lit("available"))),
    })
    complete_score = F.lit(True)
    total = F.lit(0.0)
    for name, weight in settings.weights.items():
        if weight > 0:
            column = F.col(f"{name}_score")
            complete_score = complete_score & column.isNotNull()
            total = total + float(weight) * column
    coverage_ratio = F.col("covered_sources") / F.col("source_cohort_size")
    history_ratio = F.col("baseline_windows_observed") / settings.baseline_windows
    support = F.coalesce(F.col("baseline_total_documents"), F.lit(0)) + count
    reliability = F.try_divide(support, support + float(settings.growth_prior))
    return result.withColumns({
        "trend_score": F.when(complete_score, F.round(total * 100, 6)),
        "analysis_status": (F.when(~complete, F.lit("coverage_incomplete"))
                            .when(complete_score, F.lit("scored"))
                            .when(~usable_baseline, F.col("baseline_status"))
                            .otherwise(F.lit("incomplete_components"))),
        "confidence": F.round(coverage_ratio * history_ratio * reliability, 6),
        "scoring_version": F.lit(SCORING_VERSION),
    })
