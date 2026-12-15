"""Register a data service account at build time and check it before startup."""

import argparse
import grp
import json
import os
import pwd
import re
import subprocess
import sys
from pathlib import Path

ACCOUNT = "nabi"
HOME = "/tmp"
BUILT_IDS = Path("/etc/nabi-data-identity")
DATA = Path("/nabi/data")
MOUNTINFO = Path("/proc/self/mountinfo")


class IdentityError(ValueError):
    """The build or runtime account does not match the data-owner contract."""


class VolumeError(ValueError):
    """The expected persistent data mount is unavailable."""


def parse_id(value: str, field: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value) or int(value) > 2**32 - 2:
        raise IdentityError(f"{field} must be a canonical positive Linux ID")
    return int(value)


def register(uid: str, gid: str) -> None:
    user_id = parse_id(uid, "NABI_DATA_UID")
    group_id = parse_id(gid, "NABI_DATA_GID")
    for lookup, key, field in (
        (pwd.getpwuid, user_id, f"NABI_DATA_UID={user_id}"),
        (grp.getgrgid, group_id, f"NABI_DATA_GID={group_id}"),
        (pwd.getpwnam, ACCOUNT, f"user {ACCOUNT}"),
        (grp.getgrnam, ACCOUNT, f"group {ACCOUNT}"),
    ):
        try:
            lookup(key)
        except KeyError:
            continue
        raise IdentityError(f"{field} is already registered in the base image")
    subprocess.run(["groupadd", "--gid", gid, ACCOUNT], check=True)
    subprocess.run(
        ["useradd", "--uid", uid, "--gid", gid, "--home-dir", HOME, "--no-create-home",
         "--no-log-init", "--shell", "/usr/sbin/nologin", ACCOUNT],
        check=True,
    )
    BUILT_IDS.write_text(f"{user_id}:{group_id}\n", encoding="ascii")
    BUILT_IDS.chmod(0o444)


def require_identity() -> None:
    try:
        raw_uid, raw_gid = BUILT_IDS.read_text(encoding="ascii").strip().split(":")
    except (OSError, ValueError) as error:
        raise IdentityError("Image identity metadata is missing or invalid") from error
    uid = parse_id(raw_uid, "image UID")
    gid = parse_id(raw_gid, "image GID")
    image_ids = f"{uid}:{gid}"
    configured_uid = parse_id(os.environ.get("NABI_DATA_UID", raw_uid), "NABI_DATA_UID")
    configured_gid = parse_id(os.environ.get("NABI_DATA_GID", raw_gid), "NABI_DATA_GID")
    if (configured_uid, configured_gid) != (uid, gid):
        raise IdentityError(f"Configured identity {configured_uid}:{configured_gid} does not match image {image_ids}")
    process_ids = (os.getuid(), os.getgid())
    effective_ids = (os.geteuid(), os.getegid())
    if process_ids != (uid, gid) or effective_ids != (uid, gid):
        raise IdentityError(
            f"Image identity {image_ids} does not match process {process_ids[0]}:{process_ids[1]} "
            f"(effective {effective_ids[0]}:{effective_ids[1]})"
        )
    try:
        account = pwd.getpwnam(ACCOUNT)
        group = grp.getgrnam(ACCOUNT)
        if (account.pw_uid, account.pw_gid, account.pw_dir, group.gr_gid) == (uid, gid, HOME, gid):
            if pwd.getpwuid(uid) == account and grp.getgrgid(gid) == group:
                return
    except KeyError:
        pass
    raise IdentityError(f"Image identity {image_ids} has no matching {ACCOUNT} user and group registration")


def require_data_volume(root: Path, mounts: Path, expected: str) -> None:
    for row in mounts.read_text().splitlines():
        fields = row.split()
        if len(fields) > 5 and fields[4] == str(root):
            break
    else:
        raise VolumeError("Expected persistent data bind mount")
    marker = root / ".nabi-volume-id"
    if (not expected or marker.is_symlink() or not marker.is_file()
            or marker.read_text().strip() != expected):
        raise VolumeError("Persistent data volume identity could not be verified")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    build = actions.add_parser("register")
    build.add_argument("uid")
    build.add_argument("gid")
    actions.add_parser("exec").add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        if args.action == "register":
            register(args.uid, args.gid)
            return 0
        if not args.command:
            parser.error("expected a service command")
        require_identity()
        if "NABI_DATA_VOLUME_ID" in os.environ:
            require_data_volume(DATA, MOUNTINFO, os.environ["NABI_DATA_VOLUME_ID"])
        os.execvp(args.command[0], args.command)
    except (OSError, IdentityError, VolumeError, subprocess.CalledProcessError) as error:
        details = {"event": "container_startup_failed", "action": args.action, "error_type": type(error).__name__}
        if isinstance(error, (IdentityError, VolumeError)):
            details["reason"] = str(error)
        print(json.dumps(details), file=sys.stderr, flush=True)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
