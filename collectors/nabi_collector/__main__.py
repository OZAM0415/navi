import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import date

from .config import data_directory
from .policy_news import PolicyNewsCollector, PolicyNewsError
from .runner import run_collection
from .sources import MockCollector


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect one batch into the local Bronze layer.")
    parser.add_argument("--source", choices=(MockCollector.source, PolicyNewsCollector.source), default="mock")
    parser.add_argument("--collection-id", required=True, help="stable identifier for this collection")
    parser.add_argument("--data-dir", help="override NABI_DATA_DIR and the local .data directory")
    parser.add_argument("--date", metavar="YYYY-MM-DD", help="required for a one-day policy-news request")
    args = parser.parse_args(argv)

    if args.source == PolicyNewsCollector.source:
        if not args.date:
            parser.error("--date is required for policy-news")
        try:
            day = date.fromisoformat(args.date)
            if day.isoformat() != args.date:
                raise ValueError
        except ValueError:
            parser.error("--date must be a calendar date in YYYY-MM-DD format")
        collector = PolicyNewsCollector(day)
    else:
        if args.date is not None:
            parser.error("--date is supported for policy-news")
        collector = MockCollector()

    try:
        data_dir = data_directory(args.data_dir, os.environ)
        result = run_collection(collector, data_dir, args.collection_id)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        details: dict[str, str | int] = {
            "event": "collection_failed",
            "source": args.source,
            "error_type": type(error).__name__,
        }
        if isinstance(error, OSError) and error.errno is not None:
            details["errno"] = error.errno
        if isinstance(error, PolicyNewsError):
            details["reason"] = str(error)
        print(json.dumps(details), file=sys.stderr)
        return 1

    details = {
        "event": "collection_completed",
        "source": args.source,
        "collection_id": args.collection_id,
        "status": result.status,
        "ingest_date": result.completion.ingest_date.isoformat(),
        "record_count": result.completion.record_count,
    }
    print(json.dumps(details))
    return 0


if __name__ == "__main__":
    sys.exit(main())
