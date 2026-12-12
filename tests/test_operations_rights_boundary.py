"""Synthetic collection configuration checks at the durable Bronze boundary."""

import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest

from jobs import operations_collection as collection


def test_collection_blocks_when_disabled_after_response_evidence(tmp_path, monkeypatch):
    now = datetime.now(UTC)
    approval = tmp_path / "approval.json"
    approval.write_text(json.dumps({
        "schema_version": 1, "source": "policy-news", "forward_only": True,
        "evidence_ref": "synthetic:approval", "provider_conditions_ref": "synthetic:provider",
        "effective_from": (now - timedelta(days=1)).isoformat(),
        "expires_at": (now + timedelta(days=1)).isoformat(), "daily_calls": 2,
        "other_account_calls_reserved": 0, "quota_timezone": "UTC",
    }))
    monkeypatch.setenv("NABI_POLICY_NEWS_END_POINT", "https://example.invalid")
    monkeypatch.setenv("NABI_POLICY_NEWS_SERVICE_KEY", "synthetic-token")
    evidence = tmp_path / "state/request.json"
    atomic_json = collection.atomic_json

    def publish_evidence(path, row):
        atomic_json(path, row)
        if path == evidence and row["status"] == "prepared":
            current = json.loads(approval.read_bytes())
            atomic_json(approval, {**current, "forward_only": False})

    monkeypatch.setattr(collection, "atomic_json", publish_evidence)

    def receive(_, day, audit):
        body = (
            "<response><header><resultCode>00</resultCode></header><body><totalCount>1</totalCount>"
            "<NewsItem><NewsItemId>fixture</NewsItemId><Title>Synthetic title</Title>"
            "<OriginalUrl>https://www.korea.kr/article</OriginalUrl>"
            f"<ApproveDate>{day.isoformat()}</ApproveDate><KoglType>1</KoglType>"
            "</NewsItem></body></response>"
        ).encode()
        audit.http_status = 200
        audit.response_sha256 = sha256(body).hexdigest()
        return body

    target = tmp_path / "collection"
    try:
        with pytest.raises(PermissionError, match="collection_approval_unavailable"):
            collection.one_slot(approval, target, "fixture", now.date(), evidence, receive=receive)
    finally:
        assert not list((target / "bronze").rglob("*.jsonl"))
        assert not list((target / "state").rglob("*.json"))
    assert json.loads(evidence.read_bytes())["status"] == "failed"
