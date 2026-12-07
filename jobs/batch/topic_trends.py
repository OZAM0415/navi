"""Aggregate pinned, rights-checked Topic documents without widening corpus counts."""
import math

from pyspark.sql import DataFrame, functions as F

from jobs.batch.scoring import Settings, score_windows
from jobs.batch.trends import window_epoch

DOC_KEY = ["dataset", "source", "doc_id"]
REVISION_KEY = [*DOC_KEY, "revision_id"]
SOURCE_KEY = ["window_epoch", "source"]
PUBLISHER_KEY = ["window_epoch", "publisher_id"]
TABLES = ("topics", "topic_windows", "topic_window_sources", "topic_window_publishers",
          "corpus_windows", "corpus_window_sources", "corpus_window_publishers")
COMPLETE_STATES = ("complete", "source_empty", "filtered_empty")
COVERAGE_SCHEMA = (
    "source string, window_epoch long, coverage_status string, coverage_generation string, "
    "collection_observed_count long, collected_rows long, silver_rows long, quarantined_rows long, "
    "rights_excluded_documents long, embedding_pending_documents long, processing_status string"
)


def duplicate_keys(frame: DataFrame, keys: list[str]) -> DataFrame:
    return frame.groupBy(*keys).count().where("count > 1")


def validate_inputs(
    documents: DataFrame, topics: DataFrame, membership: DataFrame, coverage: DataFrame,
    publisher_scope: DataFrame,
) -> None:
    invalid = [
        (duplicate_keys(documents, DOC_KEY), "document"),
        (duplicate_keys(topics, ["topic_id"]), "Topic"),
        (duplicate_keys(membership, ["topic_id", *DOC_KEY]), "membership"),
        (membership.join(documents.select(*REVISION_KEY), REVISION_KEY, "left_anti"), "membership revision"),
        (membership.join(topics.select("topic_id"), "topic_id", "left_anti"), "membership Topic"),
        (duplicate_keys(coverage, SOURCE_KEY), "Coverage"),
        (documents.where("publisher_id IS NOT NULL")
         .join(publisher_scope, ["source", "publisher_id"], "left_anti"), "publisher scope"),
    ]
    failures = invalid[0][0].select(F.lit(invalid[0][1]).alias("kind"))
    for frame, kind in invalid[1:]:
        failures = failures.union(frame.select(F.lit(kind).alias("kind")))
    problem = failures.take(1)
    if problem:
        raise ValueError(f"Invalid Topic Gold {problem[0].kind}")


def document_counts(frame: DataFrame, keys: list[str]) -> DataFrame:
    return frame.groupBy(*keys).agg(
        F.count("*").alias("eligible"),
        F.sum(F.col("assigned").cast("long")).alias("assigned"),
    )


def source_windows(
    calendar: DataFrame, sources: DataFrame, feed: DataFrame, undated: DataFrame, coverage: DataFrame,
) -> DataFrame:
    return (calendar.crossJoin(sources).join(coverage, SOURCE_KEY, "left")
            .join(feed, SOURCE_KEY, "left").join(undated, "source", "left")
            .fillna({"eligible": 0, "assigned": 0, "undated_eligible_documents": 0,
                     "coverage_status": "unknown", "processing_status": "unknown"})
            .withColumn("source_covered", F.col("coverage_status").isin(*COMPLETE_STATES)
                        & (F.col("processing_status") == "complete"))
            .select(*SOURCE_KEY, "collection_scope", "coverage_status", "coverage_generation",
                    "collection_observed_count", "collected_rows", "silver_rows", "quarantined_rows",
                    "rights_excluded_documents", "embedding_pending_documents", "undated_eligible_documents",
                    "processing_status", "source_covered", F.col("eligible").alias("source_observed_eligible_documents"),
                    F.col("assigned").alias("source_observed_assigned_documents"))
            .withColumns({
                "source_eligible_documents": F.when(F.col("source_covered"), F.col("source_observed_eligible_documents")),
                "source_assigned_documents": F.when(F.col("source_covered"), F.col("source_observed_assigned_documents")),
                "source_unassigned_documents": F.when(F.col("source_covered"),
                    F.col("source_observed_eligible_documents") - F.col("source_observed_assigned_documents")),
            }))


def publisher_windows(calendar: DataFrame, scope: DataFrame, dated: DataFrame, sources: DataFrame) -> DataFrame:
    unknown = dated.where("publisher_id IS NULL").groupBy(*SOURCE_KEY).count()
    observed = document_counts(dated, PUBLISHER_KEY).fillna({"publisher_id": ""})
    known = (scope.crossJoin(calendar).join(sources.select(*SOURCE_KEY, "source_covered"), SOURCE_KEY)
             .join(unknown, SOURCE_KEY, "left").fillna({"count": 0})
             .groupBy(*PUBLISHER_KEY).agg(F.min(F.col("source_covered") & (F.col("count") == 0)).alias("complete")))
    unidentified = observed.where("publisher_id = ''").select(
        *PUBLISHER_KEY, F.lit(False).alias("complete"))
    return (known.unionByName(unidentified).join(observed, PUBLISHER_KEY, "left")
            .fillna({"eligible": 0, "assigned": 0})
            .select(*PUBLISHER_KEY,
                    F.when(F.col("publisher_id") == "", "unidentified").when(F.col("complete"), "complete")
                    .otherwise("incomplete").alias("publisher_status"),
                    F.col("eligible").alias("publisher_observed_eligible_documents"),
                    F.when(F.col("complete"), F.col("eligible")).alias("publisher_eligible_documents"),
                    F.when(F.col("complete"), F.col("assigned")).alias("publisher_assigned_documents"),
                    F.when(F.col("complete"), F.col("eligible") - F.col("assigned")).alias("publisher_unassigned_documents")))


def build_topic_gold(
    documents: DataFrame, topics: DataFrame, membership: DataFrame, coverage: DataFrame,
    settings: Settings, cutoff: int, scopes: dict[str, str], publishers: dict[str, tuple[str, ...]],
    *, cache=lambda frame: frame,
) -> dict[str, DataFrame]:
    """Use one current row per document. Only the Topic bridge may multiply rows."""
    spark = documents.sparkSession
    if set(scopes) != set(settings.sources):
        raise ValueError("Source scopes must match the scoring cohort")
    scope = spark.createDataFrame(
        [(publisher, source) for publisher, sources in sorted(publishers.items()) for source in sources],
        "publisher_id STRING NOT NULL, source STRING NOT NULL",
    )
    membership = membership.select("topic_id", *REVISION_KEY).distinct()
    validate_inputs(documents, topics, membership, coverage, scope)
    seconds = settings.window_seconds
    report_start = cutoff - settings.report_windows * seconds
    floor = report_start - max(settings.baseline_windows, settings.persistence_windows - 1) * seconds
    calendar = spark.range(floor, cutoff, seconds).select(F.col("id").alias("window_epoch"))
    sources = spark.createDataFrame(sorted(scopes.items()), "source STRING, collection_scope STRING")

    basis = F.col(settings.time_basis)
    if settings.time_basis == "event_time":
        basis = F.when(F.col("event_time_basis") == "source_event_time", basis)
    selected = documents.where(F.col("source").isin(*settings.sources)).select(
        *REVISION_KEY, "publisher_id", F.unix_seconds(basis).alias("mention_epoch"),
        window_epoch(basis, seconds).alias("window_epoch"),
    )
    assigned = membership.select(*REVISION_KEY).distinct().withColumn("assigned", F.lit(True))
    dated = cache(selected.where((F.col("window_epoch") >= floor) & (F.col("window_epoch") < cutoff))
             .join(assigned, REVISION_KEY, "left").fillna({"assigned": False}))
    mentions = cache(dated.join(membership, REVISION_KEY))
    undated = selected.where("mention_epoch IS NULL").groupBy("source").agg(
        F.count("*").alias("undated_eligible_documents"))
    source = cache(source_windows(calendar, sources, document_counts(dated, SOURCE_KEY), undated, coverage))
    publisher = cache(publisher_windows(calendar, scope, dated, source))

    corpus = (source.groupBy("window_epoch").agg(
        F.sum("source_observed_eligible_documents").alias("observed_eligible_documents"),
        F.sum("source_observed_assigned_documents").alias("observed_assigned_documents"),
        F.sum(F.col("source_covered").cast("long")).alias("covered_sources"),
    ).withColumns({
        "observed_unassigned_documents": F.col("observed_eligible_documents") - F.col("observed_assigned_documents"),
        "source_cohort_size": F.lit(len(settings.sources)).cast("long"),
        "coverage_complete": F.col("covered_sources") == len(settings.sources),
    }))
    corpus = corpus.withColumns({
        label: F.when(F.col("coverage_complete"), F.col(field)) for label, field in (
            ("eligible_document_count", "observed_eligible_documents"),
            ("assigned_document_count", "observed_assigned_documents"),
            ("unassigned_document_count", "observed_unassigned_documents"),
        )
    })

    topic_keys = topics.select("topic_id")
    source_mentions = mentions.groupBy("topic_id", *SOURCE_KEY).agg(
        F.count("*").alias("source_observed_mentions"), F.max("mention_epoch").alias("source_last"))
    topic_sources = (topic_keys.crossJoin(source).join(source_mentions, ["topic_id", *SOURCE_KEY], "left")
                     .fillna({"source_observed_mentions": 0})
                     .withColumns({
                         "source_document_count": F.when(F.col("source_covered"), F.col("source_observed_mentions")),
                         "source_relative_rate": F.when(F.col("source_covered"),
                             F.try_divide("source_observed_mentions", "source_eligible_documents")),
                     }))
    rate = F.col("source_relative_rate")
    topic_windows = topic_sources.groupBy("topic_id", "window_epoch").agg(
        F.sum("source_observed_mentions").alias("document_count"),
        F.count_if(F.col("source_observed_mentions") > 0).alias("source_count"),
        F.max("source_last").alias("last_mention_epoch"),
        F.sum(F.col("source_covered").cast("long")).alias("covered_sources"),
        F.sum(rate).alias("rate_total"), F.sum(F.when(rate > 0, rate * F.log(rate))).alias("rate_log_total"),
    )
    count = len(settings.sources)
    entropy = F.log("rate_total") - F.try_divide("rate_log_total", "rate_total")
    topic_windows = topic_windows.withColumns({
        "coverage_complete": F.col("covered_sources") == count,
        "source_cohort_size": F.lit(count).cast("long"),
        "source_entropy": F.when((F.col("rate_total") > 0) & F.lit(count > 1),
                                 F.greatest(F.lit(0.0), F.least(F.lit(1.0), entropy / math.log(max(count, 2))))),
    })
    first = selected.where(F.col("window_epoch") < cutoff).join(membership, REVISION_KEY).groupBy("topic_id").agg(
        F.min("window_epoch").alias("first_dated_window"))
    undated_topic = selected.where("mention_epoch IS NULL").join(membership, REVISION_KEY).groupBy("topic_id").agg(
        F.count("*").alias("undated_eligible_document_count"))
    if "catalog_document_count" not in topics.columns:
        topics = topics.join(membership.groupBy("topic_id").count().withColumnRenamed("count", "catalog_document_count"),
                             "topic_id", "left")
    summary = (topics.join(first, "topic_id", "left").join(undated_topic, "topic_id", "left")
               .fillna({"catalog_document_count": 0, "undated_eligible_document_count": 0})
               .withColumn("first_dated_window", F.timestamp_seconds("first_dated_window")))
    scored = score_windows(topic_windows.join(first, "topic_id", "left"), settings, entity_key="topic_id")
    scored = (scored.withColumnRenamed("document_count", "observed_document_count")
              .withColumnRenamed("source_count", "observed_source_count")
              .withColumns({
                  "document_count": F.when(F.col("coverage_complete"), F.col("observed_document_count")),
                  "last_mention_at": F.timestamp_seconds("last_mention_epoch"),
              }).drop("rate_total", "rate_log_total", "source_entropy", "last_mention_epoch", "first_dated_window"))

    by_publisher = mentions.fillna({"publisher_id": ""}).groupBy("topic_id", *PUBLISHER_KEY).agg(
        F.count("*").alias("publisher_observed_mentions"))
    topic_publishers = (topic_keys.crossJoin(publisher).join(by_publisher, ["topic_id", *PUBLISHER_KEY], "left")
                        .fillna({"publisher_observed_mentions": 0})
                        .withColumns({
                            "publisher_document_count": F.when(F.col("publisher_status") == "complete",
                                                               F.col("publisher_observed_mentions")),
                            "publisher_relative_rate": F.when(F.col("publisher_status") == "complete",
                                F.try_divide("publisher_observed_mentions", "publisher_eligible_documents")),
                        }))
    participation = topic_publishers.where("publisher_id <> ''").groupBy("topic_id", "window_epoch").agg(
        F.count_if(F.col("publisher_observed_mentions") > 0).alias("verified_publisher_count"),
        F.count_if(F.col("publisher_status") == "complete").alias("complete_publishers"),
    )
    size = len(publishers)
    scored = (scored.join(participation, ["topic_id", "window_epoch"], "left")
              .fillna({"verified_publisher_count": 0, "complete_publishers": 0})
              .withColumns({
                  "participating_publisher_count": F.col("verified_publisher_count"),
                  "publisher_cohort_size": F.lit(size).cast("long"),
                  "publisher_participation_rate": F.when(
                      F.lit(size > 0) & (F.col("complete_publishers") == size),
                      F.try_divide("verified_publisher_count", F.lit(size))),
                  "publisher_participation_status": F.when(F.lit(size == 0), "unconfigured")
                  .when(F.col("complete_publishers") == size, "complete").otherwise("incomplete"),
              }).drop("complete_publishers"))

    def report(frame: DataFrame, *, topic: bool = False, institution: bool = False) -> DataFrame:
        output = frame.where(F.col("window_epoch") >= report_start).withColumns({
            "window_start": F.timestamp_seconds("window_epoch"),
            "window_end": F.timestamp_seconds(F.col("window_epoch") + seconds),
        })
        if topic:
            identity = F.struct("topic_id", F.lit(settings.time_basis).alias("time_basis"), "window_epoch",
                                F.lit(seconds).alias("window_seconds"))
            output = output.withColumn("topic_window_id", F.sha2(F.to_json(identity), 256))
        if institution:
            output = output.withColumn("publisher_id", F.nullif("publisher_id", F.lit("")))
        return output.drop("window_epoch")

    return dict(zip(TABLES, (
        summary, report(scored, topic=True),
        report(topic_sources.select("topic_id", *SOURCE_KEY, "source_observed_mentions",
                                    "source_document_count", "source_relative_rate"), topic=True).drop("topic_id"),
        report(topic_publishers.select("topic_id", *PUBLISHER_KEY, "publisher_observed_mentions",
                                       "publisher_document_count", "publisher_relative_rate"),
               topic=True, institution=True).drop("topic_id"),
        report(corpus), report(source.drop("source_observed_assigned_documents")), report(publisher, institution=True),
    ), strict=True))
