"""UID/GID registration and startup checks shared by data services."""

import json
import sys
from types import SimpleNamespace

import pytest

from infra import container_identity as identity
from infra.ops import entrypoint


@pytest.mark.parametrize("value", ["0", "-1", "1000:1000", "01000", " 1000", "4294967295"])
def test_identity_values_must_be_canonical_non_root_ids(value):
    with pytest.raises(identity.IdentityError, match="NABI_DATA_UID"):
        identity.parse_id(value, "NABI_DATA_UID")


@pytest.fixture
def fake_nss(monkeypatch):
    users = {}
    groups = {}
    monkeypatch.setattr(identity.pwd, "getpwnam", lambda name: users[name])
    monkeypatch.setattr(identity.pwd, "getpwuid", lambda uid: users[uid])
    monkeypatch.setattr(identity.grp, "getgrnam", lambda name: groups[name])
    monkeypatch.setattr(identity.grp, "getgrgid", lambda gid: groups[gid])
    return users, groups


def test_account_registration_uses_the_requested_ids_and_writable_home(fake_nss, monkeypatch, tmp_path):
    calls = []
    marker = tmp_path / "identity"
    monkeypatch.setattr(identity, "BUILT_IDS", marker)
    monkeypatch.setattr(identity.subprocess, "run", lambda args, *, check: calls.append(args))
    identity.register("24001", "24002")
    assert calls == [
        ["groupadd", "--gid", "24002", "nabi"],
        ["useradd", "--uid", "24001", "--gid", "24002", "--home-dir", "/tmp",
         "--no-create-home", "--no-log-init", "--shell", "/usr/sbin/nologin", "nabi"],
    ]
    assert marker.read_text() == "24001:24002\n"


@pytest.mark.parametrize("conflict", ["uid", "gid", "username", "groupname"])
def test_registration_fails_before_modifying_nss_on_conflict(fake_nss, monkeypatch, conflict):
    users, groups = fake_nss
    index, key = {
        "uid": (users, 24001), "gid": (groups, 24002),
        "username": (users, "nabi"), "groupname": (groups, "nabi"),
    }[conflict]
    index[key] = object()
    monkeypatch.setattr(identity.subprocess, "run", lambda *args, **kwargs: pytest.fail("registered conflicting identity"))
    with pytest.raises(identity.IdentityError, match="already registered"):
        identity.register("24001", "24002")


@pytest.fixture
def registered_identity(fake_nss, monkeypatch, tmp_path):
    marker = tmp_path / "identity"
    marker.write_text("24001:24002\n")
    monkeypatch.setattr(identity, "BUILT_IDS", marker)
    users, groups = fake_nss
    users["nabi"] = users[24001] = SimpleNamespace(pw_uid=24001, pw_gid=24002, pw_dir="/tmp")
    groups["nabi"] = groups[24002] = SimpleNamespace(gr_gid=24002)
    monkeypatch.setattr(identity.os, "getuid", lambda: 24001)
    monkeypatch.setattr(identity.os, "geteuid", lambda: 24001)
    monkeypatch.setattr(identity.os, "getgid", lambda: 24002)
    monkeypatch.setattr(identity.os, "getegid", lambda: 24002)
    monkeypatch.delenv("NABI_DATA_UID", raising=False)
    monkeypatch.delenv("NABI_DATA_GID", raising=False)


def test_registered_alternate_identity_matches_without_compose_override(registered_identity):
    identity.require_identity()


def test_runtime_mismatch_reports_the_image_and_process_ids(registered_identity, monkeypatch):
    monkeypatch.setattr(identity.os, "getegid", lambda: 1000)
    with pytest.raises(identity.IdentityError, match=r"24001:24002.*24001:1000"):
        identity.require_identity()


def test_runtime_rejects_inconsistent_compose_ids(registered_identity, monkeypatch):
    monkeypatch.setenv("NABI_DATA_UID", "1000")
    monkeypatch.setenv("NABI_DATA_GID", "1000")
    with pytest.raises(identity.IdentityError, match=r"1000:1000.*24001:24002"):
        identity.require_identity()


def test_runtime_does_not_accept_a_replaced_passwd(registered_identity, fake_nss):
    users, _ = fake_nss
    users["nabi"] = users[24001] = SimpleNamespace(pw_uid=24001, pw_gid=24002, pw_dir="/root")
    with pytest.raises(identity.IdentityError, match="user and group registration"):
        identity.require_identity()


@pytest.mark.parametrize("args", [["exec", "spark-class"], ["cron", "process"], ["once", "index"], ["health"]])
def test_operational_identity_failure_precedes_data_or_java(args, registered_identity, monkeypatch, capsys):
    monkeypatch.setattr(identity.os, "getuid", lambda: 1000)
    monkeypatch.setattr(entrypoint, "volume", lambda: pytest.fail("touched data after identity mismatch"))
    monkeypatch.setattr(sys, "argv", ["entrypoint.py", *args])
    assert entrypoint.main() == 2
    reason = json.loads(capsys.readouterr().err)["reason"]
    assert "identity" in reason and "24001:24002" in reason


def test_backend_requires_the_configured_data_volume_before_exec(registered_identity, monkeypatch, capsys, tmp_path):
    mounts = tmp_path / "mountinfo"
    mounts.write_text("")
    monkeypatch.setattr(identity, "MOUNTINFO", mounts)
    monkeypatch.setenv("NABI_DATA_VOLUME_ID", "fixture")
    monkeypatch.setattr(identity.os, "execvp", lambda *args: pytest.fail("exec with missing data volume"))
    monkeypatch.setattr(sys, "argv", ["container_identity.py", "exec", "backend"])
    assert identity.main() == 2
    assert "bind mount" in json.loads(capsys.readouterr().err)["reason"]
