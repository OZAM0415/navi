"""Structured Streaming of immutable Topic notifications into tentative assignment evidence."""

import argparse
import fcntl
import json
from contextlib import ExitStack
from pathlib import Path

from analysis.event_catalog import atomic_json
from analysis.events import digest
from analysis.search_contract import HASH, fsync_directory
from analysis.source_rights import RightsStore
from analysis.topic_catalog import TopicCatalog
from analysis.topic_inputs import InputSuperseded, locked_input
from analysis.topics import assign, load_policy, load_space
from jobs.batch.topic_input import TopicInputs

NOTIFICATION = "input_generation STRING, catalog_generation STRING, policy_key STRING"
MAX_NOTIFICATIONS = 128


def require_separate(*paths: Path | None) -> None:
    resolved = [path.resolve() for path in paths if path is not None]
    for index, left in enumerate(resolved):
        if any(left.is_relative_to(right) or right.is_relative_to(left) for right in resolved[index + 1:]):
            raise ValueError("Topic input, catalog, notification, evidence and checkpoint paths must be separate")


def enqueue(source: TopicInputs, catalog: TopicCatalog, queue: Path) -> str:
    """Expose only a committed, current input snapshot to Spark's file source."""
    with locked_input(source) as view:
        generation, _ = catalog.read_current(view, source.eligibility())
        notice = {"input_generation": view.generation, "catalog_generation": generation, "policy_key": catalog.policy.key}
        key = digest(notice)
        path = queue / f"{key}.json"
        if not path.exists():
            atomic_json(path, notice)
            fsync_directory(queue)
        elif json.loads(path.read_bytes()) != notice:
            raise ValueError("Topic notification ID conflict")
        return key


class AssignmentWriter:
    def __init__(self, source: TopicInputs, catalog: TopicCatalog, evidence: Path) -> None:
        self.source, self.catalog, self.evidence = source, catalog, evidence

    def publish(self, notice: dict) -> dict | None:
        if (set(notice) != {"input_generation", "catalog_generation", "policy_key"}
                or notice["policy_key"] != self.catalog.policy.key
                or not isinstance(notice["input_generation"], str)
                or not HASH.fullmatch(notice["input_generation"])):
            raise ValueError("Invalid Topic assignment notification")
        key = digest(notice)
        path = self.evidence / f"{key}.json"
        try:
            with locked_input(self.source, notice["input_generation"]) as view:
                catalog_generation = notice["catalog_generation"]
                topics = []
                if catalog_generation is not None:
                    data = self.catalog.read(catalog_generation)
                    if not self.catalog.visible(data, view, self.source.eligibility()):
                        raise ValueError("Pinned Topic catalog is no longer eligible")
                    topics = data["topics"]
                committed = {
                    "schema_version": 1, **notice, "rights_generation": view.rights_generation,
                    "decisions": [
                        {"document": document.ref(), "matches": assign(document, topics, self.source.space,
                                                                      self.catalog.policy)}
                        for document in sorted(view.documents.values(), key=lambda doc: doc.order())
                    ],
                }
            # Check again at the commit boundary. Preparation may have outlived the selected input.
            with locked_input(self.source, notice["input_generation"]) as current:
                if current.rights_generation != committed["rights_generation"]:
                    raise ValueError("Rights changed after preparing Topic assignments")
                if catalog_generation is not None and not self.catalog.visible(data, current, self.source.eligibility()):
                    raise ValueError("Pinned Topic catalog is no longer eligible")
                if path.exists():
                    if json.loads(path.read_bytes()) != committed:
                        raise ValueError("Topic assignment evidence ID conflict")
                else:
                    atomic_json(path, committed)
                    fsync_directory(self.evidence)
            return committed
        except InputSuperseded:
            # A newer full input contains the correct current revisions. Keep its notification eligible.
            return None

    def foreach_batch(self, frame, batch_id: int) -> None:
        from pyspark.sql import functions as F

        # Parsing and the bounded take are Spark operations. Cosine and filesystem commits run on Driver.
        rows = (frame.select(F.from_json("value", NOTIFICATION, {"mode": "FAILFAST"}).alias("notification"))
                .select("notification.*").limit(MAX_NOTIFICATIONS + 1).collect())
        if len(rows) > MAX_NOTIFICATIONS:
            raise ValueError("Topic notification micro-batch exceeds its verification bound")
        processed = sum(self.publish(row.asDict()) is not None for row in rows)
        print(json.dumps({"event": "topic_assignment_batch", "batch_id": batch_id,
                          "notifications": len(rows), "processed": processed}), flush=True)


def run(source: TopicInputs, catalog: TopicCatalog, queue: Path, evidence: Path, checkpoint: Path,
        *, available_now: bool = False) -> None:
    from pyspark.sql import SparkSession

    require_separate(source.root, catalog.root, queue, evidence, checkpoint)
    for path in (queue, evidence, checkpoint):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.stat().st_mode & 0o077:
            raise PermissionError("Topic stream storage must be private")
    binding = {"queue": str(queue.resolve()), "evidence": str(evidence.resolve()),
               "input": str(source.root.resolve()), "catalog": str(catalog.root.resolve()),
               "policy_key": catalog.policy.key}
    if source.rights is None:
        binding["source_scope"] = source.scope.generation
    else:
        binding["rights"] = str(source.rights.path)
    with ExitStack() as locks:
        for path in (checkpoint, evidence):
            lock = locks.enter_context((path / ".writer.lock").open("a"))
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Bind both ends so a different query cannot write the same evidence tree.
        for root in (checkpoint, evidence):
            marker = root / "_topic_stream.json"
            if marker.exists():
                if json.loads(marker.read_bytes()) != binding:
                    raise ValueError("Topic checkpoint or evidence has a different stream binding")
            else:
                atomic_json(marker, binding)
        spark = SparkSession.builder.appName("nabi-topic-assignment").getOrCreate()
        try:
            stream = (spark.readStream.option("maxFilesPerTrigger", 1).option("pathGlobFilter", "*.json")
                      .text(str(queue)).writeStream.foreachBatch(AssignmentWriter(source, catalog, evidence).foreach_batch)
                      .option("checkpointLocation", str(checkpoint)))
            query = (stream.trigger(availableNow=True) if available_now else stream.trigger(processingTime="60 seconds")).start()
            try:
                query.awaitTermination()
            finally:
                if query.isActive:
                    query.stop()
        finally:
            spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("enqueue", "stream"))
    for name in ("input-root", "space", "policy", "catalog", "queue"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--rights", type=Path, help=argparse.SUPPRESS)
    for name in ("evidence", "checkpoint"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--available-now", action="store_true")
    args = parser.parse_args()
    space = load_space(args.space)
    source = TopicInputs(args.input_root, RightsStore(args.rights) if args.rights else None, space)
    catalog = TopicCatalog(args.catalog, space, load_policy(args.policy))
    require_separate(args.input_root, args.catalog, args.queue, args.rights)
    if args.command == "enqueue":
        print(enqueue(source, catalog, args.queue))
    else:
        if args.evidence is None or args.checkpoint is None:
            parser.error("stream requires --evidence and --checkpoint")
        require_separate(args.input_root, args.catalog, args.queue, args.rights, args.evidence, args.checkpoint)
        run(source, catalog, args.queue, args.evidence, args.checkpoint, available_now=args.available_now)


if __name__ == "__main__":
    main()
