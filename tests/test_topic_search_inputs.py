from datetime import UTC, datetime

import pytest

from analysis.events import digest
from analysis.source_rights import RightsSnapshot
from jobs.batch.topic_search_inputs import eligible_projection, profile_capture, verify_profile_capture

AT = datetime(2026, 1, 2, tzinfo=UTC)


def policy(permissions, expires=None):
    return {"policy_id": "source", "evidence_ref": "synthetic/right", "dataset": "mock", "source": "mock",
            "effective_from": "2026-01-01T00:00:00+00:00", "expires_at": expires, "permissions": permissions}


def test_projection_excludes_topic_with_unapproved_nonrepresentative_and_keeps_unassigned():
    members = [{"dataset": "mock", "source": "mock", "doc_id": name, "revision_id": "r1",
                "embedding_key": digest(name), "vector_sha256": digest([name])} for name in ("A", "B", "C")]
    links = [{"topic_id": "T", "document": {k: v for k, v in doc.items() if k != "dataset"}} for doc in members[:2]]
    catalog = {"topics": [{"topic_id": "T", "status": "active", "eligible_count": 2, "centroid": [1.0]}],
               "members": links}
    rights = RightsSnapshot.parse({"schema_version": 1, "policies": [
        policy({"index_search": ["vector"]}),
        {**policy({"index_search": None}), "policy_id": "exception", "doc_id": "B", "revision_id": "r1"},
    ]})
    selected, topics, bridge = eligible_projection(members, catalog, rights, rights, AT, AT)
    assert [row["doc_id"] for row in selected] == ["A", "C"]
    assert topics == bridge == []
    with pytest.raises(ValueError, match="pinned"):
        eligible_projection(members[1:], catalog, rights, rights, AT, AT)


def test_profile_capture_does_not_make_late_configuration_pit_eligible(tmp_path):
    path = profile_capture(tmp_path)
    record = verify_profile_capture(path)
    assert record["available_at"] > AT.isoformat()
    with pytest.raises(ValueError, match="PIT"):
        verify_profile_capture(path, pit_at=AT)
    assert profile_capture(tmp_path) == path


def test_expiration_changes_search_decision_under_same_policy_hash():
    from jobs.batch.topic_search_inputs import search_allowed

    rules = RightsSnapshot.parse({"schema_version": 1, "policies": [
        policy({"index_search": ["vector"]}, "2026-01-02T00:00:00+00:00"),
    ]})
    ref = {"dataset": "mock", "source": "mock", "doc_id": "A", "revision_id": "r1"}
    assert search_allowed(rules, ref, datetime(2026, 1, 1, 12, tzinfo=UTC))
    assert not search_allowed(rules, ref, AT)


@pytest.mark.parametrize("version", [True, 1.0])
def test_profile_capture_rejects_equivalent_noninteger_version(tmp_path, version):
    import json

    path = profile_capture(tmp_path)
    value = json.loads(path.read_bytes())
    value["record"]["profile"]["contract_version"] = version
    value["sha256"] = digest(value["record"])
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="profile"):
        verify_profile_capture(path)
