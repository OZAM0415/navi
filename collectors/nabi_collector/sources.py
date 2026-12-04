from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Protocol

from .models import SourceRecord


class Collector(Protocol):
    @property
    def source(self) -> str: ...

    def collect(self) -> Iterable[SourceRecord]: ...


class MockCollector:
    source = "mock"

    def collect(self) -> Iterable[SourceRecord]:
        yield SourceRecord(
            record_type="news",
            source_record_id="mock-news-001",
            target_region="KR",
            language="ko",
            event_region="KR",
            event_time=datetime(2025, 1, 15, 0, 0, tzinfo=UTC),
            published_at=datetime(2025, 1, 15, 1, 0, tzinfo=UTC),
            payload={
                "title": "[가상 뉴스] 별빛시, 전기버스 시범 노선 발표",
                "body": "별빛시가 시민을 대상으로 전기버스 시범 운행 계획을 발표했다.",
            },
        )
        yield SourceRecord(
            record_type="video",
            source_record_id="mock-video-001",
            target_region="KR",
            language="ko",
            published_at=datetime(2025, 1, 15, 3, 0, tzinfo=UTC),
            payload={
                "title": "[가상 영상] 별빛시 전기버스 시범 노선 소개",
                "duration_seconds": 180,
            },
        )
