import argparse
import json
import os
import sys
from collections.abc import Sequence

from .config import data_directory
from .runner import run_collection
from .sources import Collector, MockCollector


def main(argv: Sequence[str] | None = None) -> int:
    sources: dict[str, Collector] = {MockCollector.source: MockCollector()}
    parser = argparse.ArgumentParser(description="Collect one batch into the local Bronze layer.")
    parser.add_argument("--source", choices=sources, default="mock")
    parser.add_argument("--collection-id", required=True, help="stable identifier for this collection")
    parser.add_argument("--data-dir", help="override NABI_DATA_DIR and the local .data directory")
    args = parser.parse_args(argv)

    try:
        data_dir = data_directory(args.data_dir, os.environ)
        result = run_collection(sources[args.source], data_dir, args.collection_id)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        details: dict[str, str | int] = {
            "event": "collection_failed",
            "source": args.source,
            "error_type": type(error).__name__,
        }
        if isinstance(error, OSError) and error.errno is not None:
            details["errno"] = error.errno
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
