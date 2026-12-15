"""Read-side regressions using real industry manifests, captures and pointers."""
import json
import sys
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from analysis.event_catalog import atomic_json
from analysis.events import digest, utc
from analysis.source_rights import RightsSnapshot
from analysis.topic_industry_mapping import load_profile_set
from jobs.batch import topic_industry_gold as industry
from jobs.batch import topic_industry_publication as publication
from tests.test_topic_industry import SETTINGS, SPACE, TABLE, profile_payload
from tests.test_topic_industry_publication import writer


@pytest.fixture
def history(tmp_path, monkeypatch):
    space = replace(SPACE, dimension=1024)
    payload = profile_payload()
    payload["space"] = asdict(space)
    for profile in payload["profiles"]:
        profile["vector"].extend([0.0] * (space.dimension - len(profile["vector"])))
    profiles = load_profile_set(json.dumps(payload).encode(), TABLE, space)
    assets = industry.Assets(TABLE, profiles, SETTINGS)
    inputs = SimpleNamespace(source=SimpleNamespace(space=space))
    root, captures = tmp_path / "industry", tmp_path / "captures"
    captures.mkdir()
    parents, blocked = {}, {}
    parent_dir = tmp_path / "gold"

    def add_parent(number, *, mode="backfill", active=False, same_profile=True):
        timestamp = (datetime(2026, 12, 1, 2, tzinfo=UTC) + timedelta(days=number)).isoformat()
        parent = {
            "analysis_mode": mode, "analysis_as_of": timestamp, "input_as_of": timestamp,
            "settings_id": digest("shared-profile" if same_profile else "other-profile"),
            "input_capture_sha256": digest(["G01-capture", timestamp]),
            "input_capture": {"embedding_space": asdict(space), **dict.fromkeys(
                ("topic_catalog_generation", "topic_input_generation", "silver_snapshot",
                 "coverage_snapshot", "rights_generation", "topic_policy_key"), digest("fixed"))},
        }
        generation = digest([parent, active])
        parents[generation] = (parent, active)
        if active:
            parent_dir.mkdir(exist_ok=True)
            (parent_dir / ".writer.lock").touch()
            atomic_json(parent_dir / "current.json", {"current": generation})
        return generation

    def read_parent(directory, generation, mode, active):
        record, is_active = parents[generation]
        if (mode, active) != (record["analysis_mode"], is_active):
            raise ValueError("Topic Gold generation, profile or mode mismatch")
        return record

    @contextmanager
    def rights(_, parent, *, exact_head=False):
        rule, at = blocked.get(parent["input_capture_sha256"], ({}, datetime(2026, 12, 1, tzinfo=UTC)))
        policy = RightsSnapshot.parse({"schema_version": 1, "policies": [{
            "dataset": "mock", "source": "mock", "policy_id": "lookup-test", "evidence_ref": "fixture:rights",
            "effective_from": "2026-11-30T00:00:00Z", "expires_at": None, "permissions": {"analyze": ["vector"]},
            **rule,
        }]})
        decision = policy.decide("mock", "mock", "d1", "r1", "analyze", ("vector",), at=at)
        if decision.status != "allowed":
            raise PermissionError(decision.reason)
        yield

    monkeypatch.setattr(industry, "read_parent", read_parent)
    monkeypatch.setattr(industry, "pinned_inputs", lambda *args: None)
    monkeypatch.setattr(industry, "current_rights", rights)

    def publish(gold, minute, *, source=assets):
        parent, active = parents[gold]
        at = datetime(2026, 12, 1, 1, tzinfo=UTC) + timedelta(minutes=minute)
        capture = {"schema_version": 1, "available_at": utc(at.isoformat()),
                   "space": asdict(space), "industry_inputs": source.reference()}
        receipt = captures / f"{digest(capture)}.json"
        if not receipt.exists():
            atomic_json(receipt, capture)
        identity = industry.generation_identity_for(parent, gold, capture, active)
        directory = industry.output_profile(root, identity)
        result = publication.publish(directory, identity, writer, lambda item: rights(inputs, parent))
        return SimpleNamespace(receipt=receipt, directory=directory, **result)

    def read_current(gold, receipt, *, mode="backfill", active=False):
        return industry.read_current(inputs, assets, receipt, parent_dir, gold, root, mode=mode, active=active)

    def read(gold, *, mode="backfill", active=False, **options):
        return industry.read_result(inputs, assets, captures, parent_dir, gold, root, mode=mode, active=active, **options)

    def deny(gold, rule, at):
        blocked[parents[gold][0]["input_capture_sha256"]] = (rule, at)

    return SimpleNamespace(add_parent=add_parent, publish=publish, read_current=read_current, read=read,
                           deny=deny, assets=assets, parent_dir=parent_dir, root=root, space=space)


def test_first_archived_generation_remains_readable_after_three_publications(history):
    gold = [history.add_parent(i) for i in range(3)]
    first, second, third = [history.publish(parent, index) for index, parent in enumerate(gold)]
    assert publication.pointer(first.directory) == (third.generation, second.generation)
    found = history.read_current(gold[0], first.receipt)
    assert found is not None and found["manifest"]["generation"] == first.generation
    replay = history.publish(gold[0], 0)
    assert replay.reused and not replay.promoted
    assert history.read(gold[0], industry_generation=first.generation)["generation"] == first.generation
    assert publication.pointer(first.directory) == (third.generation, second.generation)


def test_current_read_isolates_corrupt_capture_and_checks_previous(history):
    gold = history.add_parent(0, mode="pit", active=True)
    previous, current = [history.publish(gold, minute) for minute in (0, 1)]
    current.receipt.write_text("{")
    found = history.read_current(gold, current.receipt, mode="pit", active=True)
    assert found["manifest"]["generation"] == previous.generation
    assert found["previous"] and found["fallback"] and found["generation"] == previous.generation


def test_archived_exact_lookup_does_not_change_active_pointer(history):
    active_gold = history.add_parent(0, mode="pit", active=True)
    active = history.publish(active_gold, 0)
    pointer = active.directory / "current.json"
    original = pointer.read_bytes()
    gold = history.add_parent(0)
    older = history.publish(gold, 0)
    newer = history.publish(gold, 1)
    assert history.read(gold)["generation"] == newer.generation
    assert history.read(gold, industry_generation=older.generation)["generation"] == older.generation
    assert history.read(gold, exact_capture=older.receipt)["generation"] == older.generation
    assert history.read(gold, exact_capture=older.receipt, industry_generation=newer.generation) is None
    assert history.read(gold, industry_generation=digest("not-published")) is None
    assert history.read(gold, industry_generation=active.generation) is None
    assert pointer.read_bytes() == original


def test_corruption_never_substitutes_an_exact_request(history):
    gold = history.add_parent(0, mode="pit", active=True)
    older, newer = [history.publish(gold, minute) for minute in (0, 1)]
    newer.receipt.write_text("{")
    flags = {"mode": "pit", "active": True}
    assert history.read(gold, exact_capture=newer.receipt, **flags) is None
    assert history.read(gold, industry_generation=newer.generation, **flags) is None
    assert history.read(gold, **flags)["generation"] == older.generation


@pytest.mark.parametrize("failure", ["capture", "manifest", "parquet"])
def test_no_result_when_both_pointer_candidates_are_corrupt(history, failure):
    gold = history.add_parent(0, mode="pit", active=True)
    older, newer = [history.publish(gold, minute) for minute in (0, 1)]
    newer.receipt.write_text("{")
    generation_dir = older.directory / "generations" / older.generation
    path = {"capture": older.receipt, "manifest": generation_dir / "manifest.json",
            "parquet": generation_dir / publication.TABLES[0] / "part-0.parquet"}[failure]
    path.write_bytes(b"broken")
    assert history.read(gold, mode="pit", active=True) is None


@pytest.mark.parametrize("rule", [{"revoked": True}, {"expires_at": "2026-12-02T00:00:00Z"}],
                         ids=["revoked", "expired"])
def test_archive_fallback_rechecks_current_rights(history, rule):
    gold = history.add_parent(0)
    first, second = [history.publish(gold, minute) for minute in (0, 1)]
    second.receipt.write_text("{")
    assert history.read(gold)["generation"] == first.generation
    history.deny(gold, rule, datetime(2026, 12, 2, tzinfo=UTC))
    assert history.read(gold) is None
    assert history.read(gold, industry_generation=first.generation) is None


def test_archive_cannot_fall_back_to_other_g01_or_other_profile(history):
    gold = [history.add_parent(0), history.add_parent(1)]
    older, newer = [history.publish(parent, index) for index, parent in enumerate(gold)]
    newer.receipt.write_text("{")
    assert history.read(gold[1]) is None
    assert history.read(gold[1], industry_generation=older.generation) is None
    isolated = history.add_parent(1, same_profile=False)
    assert history.read(isolated) is None


def test_archived_read_rejects_wrong_mode_and_bad_path(history):
    gold = history.add_parent(0)
    item = history.publish(gold, 0)
    with pytest.raises(ValueError, match="mode mismatch"):
        history.read(gold, mode="pit")
    assert history.read(gold, industry_generation="../" + item.generation) is None
    moved = item.directory / "elsewhere"
    (item.directory / "generations").rename(moved)
    (item.directory / "generations").symlink_to(moved, target_is_directory=True)
    assert history.read(gold, industry_generation=item.generation) is None
    assert history.read(gold) is None


def test_read_archived_prefers_newest_verified_capture_for_same_g01(history):
    gold = history.add_parent(0)
    older, newer = [history.publish(gold, minute) for minute in (0, 1)]
    history.publish(history.add_parent(1), 2)
    history.publish(history.add_parent(2), 3)
    assert history.read(gold)["generation"] == newer.generation
    newer.receipt.write_text("{")
    found = history.read(gold)
    assert found["generation"] == older.generation and found["fallback"]


def test_archive_skips_unreadable_manifest_and_rejects_wrong_embedded_parent(history):
    gold = history.add_parent(0)
    older, newer = [history.publish(gold, minute) for minute in (0, 1)]
    generation_dir = newer.directory / "generations" / newer.generation
    manifest_path = generation_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["identity"]["topic_gold_generation"] = digest("wrong-parent")
    atomic_json(manifest_path, manifest)
    assert history.read(gold, industry_generation=newer.generation) is None
    assert history.read(gold)["generation"] == older.generation
    manifest_path.write_text("{")
    assert history.read(gold)["generation"] == older.generation


@pytest.mark.parametrize("damaged", ["capture", "manifest"])
def test_fallback_isolates_json_that_exceeds_parser_nesting(history, damaged):
    gold = history.add_parent(0, mode="pit", active=True)
    earlier, later = [history.publish(gold, minute) for minute in (0, 1)]
    path = (later.receipt if damaged == "capture"
            else later.directory / "generations" / later.generation / "manifest.json")
    path.write_text("[" * 10000 + "]" * 10000)
    assert history.read(gold, mode="pit", active=True)["generation"] == earlier.generation
    assert history.read(gold, mode="pit", active=True, industry_generation=later.generation) is None


def test_cli_separates_exact_capture_from_permitted_fallback(history, tmp_path, monkeypatch, capsys):
    gold = history.add_parent(0, mode="pit", active=True)
    earlier, later = [history.publish(gold, minute) for minute in (0, 1)]
    later.receipt.write_text("{")
    monkeypatch.setattr(industry, "load_space", lambda *_: history.space)
    monkeypatch.setattr(industry, "load_assets", lambda *_: history.assets)
    args = ["read", "--active", "--topic-gold-generation", gold,
            "--topic-gold-profile", str(history.parent_dir), "--output-root", str(history.root),
            "--policy", "analysis/topic_policy.synthetic.json"]
    for name in ("workbook", "profiles", "settings", "space", "silver-root", "collection-root",
                 "input-root", "catalog", "rights"):
        args.extend((f"--{name}", str(tmp_path / name)))

    monkeypatch.setattr(sys, "argv", ["industry", *args, "--capture-root", str(later.receipt.parent)])
    industry.main()
    result = json.loads(capsys.readouterr().out)
    assert (result["generation"], result["fallback"]) == (earlier.generation, True)

    monkeypatch.setattr(sys, "argv", ["industry", *args, "--capture-root", str(later.receipt.parent),
                                      "--industry-generation", earlier.generation])
    industry.main()
    assert json.loads(capsys.readouterr().out)["selection"] == "exact"

    monkeypatch.setattr(sys, "argv", ["industry", *args, "--capture", str(later.receipt)])
    with pytest.raises(SystemExit) as error:
        industry.main()
    assert error.value.code == 1 and json.loads(capsys.readouterr().err)["status"] == "unavailable"

    loop = later.receipt.parent / "cycle.json"
    loop.symlink_to(loop.name)
    monkeypatch.setattr(sys, "argv", ["industry", *args, "--capture", str(loop)])
    with pytest.raises(SystemExit) as error:
        industry.main()
    assert error.value.code == 1 and json.loads(capsys.readouterr().err)["status"] == "invalid_read_scope"
