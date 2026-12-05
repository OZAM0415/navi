"""Budgeted policy-news historical probe using the existing Bronze v1 writer."""
import argparse
import fcntl
import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .config import PolicyNewsSettings, policy_news_settings
from .models import SourceRecord
from .policy_news import PolicyNewsError, ResponseAudit, _download, _eligible_records, _response_items
from .runner import run_collection

DATE_VALUE = re.compile(
    r"(?P<day>\d{4}[-/]\d{2}[-/]\d{2}|\d{2}/\d{2}/\d{4}|\d{8})"
    r"(?:[ T](?P<clock>\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?)(?P<offset>Z|[+-]\d{2}:?\d{2})?)?"
)
LIMITS = {1: 4, 2: 30}


def approval(value: str) -> tuple[date, str, bool]:
    match = DATE_VALUE.fullmatch(value)
    if not match:
        raise PolicyNewsError("unverified_approval_date_format")
    raw = match["day"]
    try:
        if "/" in raw:
            day = datetime.strptime(raw, "%Y/%m/%d" if len(raw.split("/")[0]) == 4 else "%m/%d/%Y").date()
        else:
            day = date.fromisoformat(raw)
        clock, offset = match["clock"], match["offset"]
        if clock:
            datetime.fromisoformat(day.isoformat() + "T" + clock + (offset or ""))
    except ValueError:
        raise PolicyNewsError("unverified_approval_date_format") from None
    precision = "day" if not clock else "subsecond" if "." in clock else "second" if len(clock) == 8 else "minute"
    return day, precision, bool(offset)


def digest(values: list) -> str:
    return hashlib.sha256(json.dumps(sorted(values), ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def inspect_response(
    data: bytes, start: date, end: date, audit: ResponseAudit | None = None,
) -> tuple[dict, list[SourceRecord], str | None]:
    items = _response_items(data, audit)
    by_day: dict[str, list[str]] = {day.isoformat(): [] for day in days(start, end)}
    offsets, unknown, outside = 0, 0, 0
    precision: Counter = Counter()
    all_ids = []
    for item in items:
        item_id = item.findtext("NewsItemId", "").strip()
        all_ids.append(item_id)
        try:
            day, unit, offset = approval(item.findtext("ApproveDate", "").strip())
        except PolicyNewsError:
            unknown += 1
            continue
        precision[unit] += 1
        offsets += offset
        if start <= day <= end:
            by_day[day.isoformat()].append(item_id)
        else:
            outside += 1
    if audit is not None:
        audit.rights_filtered_count = sum(item.findtext("KoglType", "").strip() == "1" for item in items)
    eligible = list(_eligible_records(items))
    if audit is not None:
        audit.deduplicated_count = len({record.source_record_id for record in eligible})
    duplicates = len(all_ids) - len(set(all_ids))
    issue = None
    if unknown or outside or duplicates or "" in all_ids:
        issue = "response_date_or_identity_unverified"
    summary = {
        "raw_count": len(items), "eligible_count": len(eligible), "blank_id_count": all_ids.count(""),
        "offset_count": offsets, "precision": dict(precision), "unknown_date_count": unknown,
        "out_of_range_count": outside, "duplicate_id_count": duplicates,
        "status": "source_reported_zero" if not items else "observed",
        "days": {day: {"count": len(ids), "id_digest": digest(ids)} for day, ids in by_day.items()},
        "eligible_revision_digest": digest(
            [json.dumps(record.payload, sort_keys=True, ensure_ascii=False) for record in eligible]
        ),
    }
    return summary, eligible, issue


def days(start: date, end: date):
    for delta in range((end - start).days + 1):
        yield start + timedelta(days=delta)


@dataclass(frozen=True)
class SnapshotCollector:
    source = "policy-news"
    records: list[SourceRecord]

    def collect(self):
        return iter(self.records)


class Probe:
    def __init__(self, root: Path, end: date, settings: PolicyNewsSettings) -> None:
        self.root, self.end, self.settings = root, end, settings
        self.path = root / "calls.jsonl"
        self.entries = [json.loads(line) for line in self.path.read_text().splitlines()] if self.path.exists() else []
        if self.entries and any(row["end_day"] != end.isoformat() for row in self.entries):
            raise PolicyNewsError("investigation_window_changed")
        self.attempts = Counter(row["stage"] for row in self.entries if row["event"] == "attempt")
        results = [row for row in self.entries if row["event"] == "result"]
        self.results = {row["label"]: row for row in results}
        if self.attempts.total() != len(results) or any(row.get("error") for row in results):
            raise PolicyNewsError("unresolved_previous_attempt")

    def log(self, event: str, **data: object) -> dict:
        result = {"event": event, "end_day": self.end.isoformat(), "time": datetime.now(UTC).isoformat(), **data}
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(result, sort_keys=True) + "\n")
            file.flush()
            os.fsync(file.fileno())
        print(json.dumps(result, sort_keys=True), flush=True)
        return result

    def query(self, stage: int, label: str, start: date, end: date) -> dict:
        if label in self.results:
            return self.results[label]
        if self.attempts[stage] >= LIMITS[stage] or self.attempts.total() >= 34:
            raise PolicyNewsError("investigation_budget_exhausted")
        self.attempts[stage] += 1
        fields = {"stage": stage, "label": label, "start": start.isoformat(), "end": end.isoformat(),
                  "attempt_count": self.attempts.total()}
        self.log("attempt", **fields)
        audit = ResponseAudit()
        summary: dict = {}
        try:
            data = _download(self.settings, start, end, audit=audit)
            summary, eligible, issue = inspect_response(data, start, end, audit)
            if issue:
                raise PolicyNewsError(issue)
            # The range/repeat probes establish evidence; the daily pass publishes canonical files.
            if eligible and (label in ("first", "second") or label.startswith("day-")):
                identifier = f"policy-news-history-{self.end.isoformat()}-{start.isoformat()}"
                summary["collection_id"] = identifier
                audit.bronze_status = "unconfirmed"
                audit.bronze_published_count = None
                result = run_collection(SnapshotCollector(eligible), self.root, identifier)
                audit.bronze_status = result.status
                audit.bronze_collection_count = result.completion.record_count
                audit.bronze_published_count = result.completion.record_count if result.status == "published" else 0
        except Exception as error:
            key = str(error) if isinstance(error, PolicyNewsError) else type(error).__name__
            self.log("result", error=key, **fields, **summary, **asdict(audit))
            raise PolicyNewsError(key) from None
        result = self.log("result", **fields, **summary, **asdict(audit))
        self.results[label] = result
        return result

    def run(self, stage: int, account_limit: int | None, other_known_attempts: int) -> None:
        start = self.end - timedelta(days=27)
        first, second = start + timedelta(days=2), start + timedelta(days=3)
        if stage == 1:
            left = self.query(1, "first", first, first)
            right = self.query(1, "second", second, second)
            if not (left["raw_count"] or right["raw_count"]):
                raise PolicyNewsError("no_historical_articles_in_probe")
            merged = self.query(1, "range", first, second)
            if merged["days"] != {**left["days"], **right["days"]}:
                raise PolicyNewsError("range_differs_from_daily_responses")
            repeated = self.query(1, "repeat", first, first)
            if repeated["days"] != left["days"]:
                raise PolicyNewsError("repeat_differs_from_daily_response")
            if not any(row["event"] == "stage_one_verified" for row in self.entries):
                self.log("stage_one_verified", attempt_count=self.attempts.total(),
                         eligible_content_changed=repeated["eligible_revision_digest"] != left["eligible_revision_digest"])
            return

        if not any(row["event"] == "stage_one_verified" for row in self.entries):
            raise PolicyNewsError("stage_one_not_verified")
        remaining = [day for day in days(start, self.end)
                     if day not in (first, second) and f"day-{day.isoformat()}" not in self.results]
        rechecks = [(f"recheck-{day.isoformat()}", day) for day in (start, self.end)]
        new_rechecks = sum(label not in self.results for label, _ in rechecks)
        planned = len(remaining) + new_rechecks
        if account_limit is None or other_known_attempts + self.attempts.total() + planned > account_limit:
            raise PolicyNewsError("account_quota_not_confirmed")
        for day in remaining:
            self.query(2, f"day-{day.isoformat()}", day, day)
        for label, day in rechecks:
            repeated = self.query(2, label, day, day)
            if repeated["days"] != self.results[f"day-{day.isoformat()}"]["days"]:
                raise PolicyNewsError("repeat_differs_from_daily_response")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True, help="fixed output and call-ledger directory for both stages")
    parser.add_argument("--end-day", type=date.fromisoformat, required=True)
    parser.add_argument("--stage", type=int, choices=(1, 2), required=True)
    parser.add_argument("--account-limit", type=int, help="confirmed account request allowance for stage 2")
    parser.add_argument("--other-known-attempts", type=int, default=0, help="other known calls counted against the account allowance")
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    try:
        if args.other_known_attempts < 0:
            raise PolicyNewsError("invalid_account_attempt_count")
        settings = policy_news_settings(os.environ, args.env_file) if args.env_file else policy_news_settings(os.environ)
        args.data_dir.mkdir(parents=True, exist_ok=True)
        with (args.data_dir / ".history.lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            probe = Probe(args.data_dir, args.end_day, settings)
            try:
                probe.run(args.stage, args.account_limit, args.other_known_attempts)
            except PolicyNewsError as error:
                probe.log("history_stopped", stage=args.stage, reason=str(error), attempt_count=probe.attempts.total())
                return 1
        return 0
    except (ValueError, OSError, PolicyNewsError, KeyError, TypeError) as error:
        safe_error = str(error) if isinstance(error, PolicyNewsError) else type(error).__name__
        print(json.dumps({"event": "history_stopped", "reason": safe_error}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
