"""Linux Docker check for publication permissions with three numeric identities."""

import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from ai.consumer import EmbeddingClient, PendingConsumer
from ai.contract import make_item, model_for
from analysis import search_store
from analysis.event_catalog import CatalogStore
from analysis.events import Policy
from api import serving
from api.repository import load_view
from api.tests.fixture import SPACE, stage
from jobs.batch import gold
from nabi_collector.runner import run_collection
from nabi_collector.sources import MockCollector

WRITER_UID, DATA_GID = 11051, 12051
READER_UID, READER_GID = 11052, 12052
OUTSIDER_UID, OUTSIDER_GID = 11053, 12053


def run_as(uid, gid, groups, check):
    child = os.fork()
    if child == 0:
        try:
            os.setgroups(groups)
            os.setgid(gid)
            os.setuid(uid)
            check()
        except Exception:
            import traceback
            traceback.print_exc()
            os._exit(1)
        os._exit(0)
    _, status = os.waitpid(child, 0)
    assert os.waitstatus_to_exitcode(status) == 0, f"role check failed for UID {uid}"


def denied(action):
    try:
        action()
    except PermissionError:
        return
    raise AssertionError("access should have been denied")


def publish(root):
    os.umask(0o077)
    run_collection(MockCollector(), root, "permissions")
    consumer = PendingConsumer(root / "embeddings", model_for("mock"), EmbeddingClient("http://unused.invalid", "fixture"))
    consumer.run(())
    consumer.write(make_item(consumer.model, "mock", "fixture-doc", "v1", "synthetic"), 1, {"status": "in_progress"})
    CatalogStore(root / "catalog", SPACE, Policy(.8, .85, 24)).publish()

    def write_gold(staged, _generation):
        (staged / "events").mkdir()
        (staged / "events" / "_SUCCESS").touch()

    gold.publish(root / "gold", {"analysis_as_of": "2026-12-06T00:00:00+00:00"}, write_gold, tables=("events",))
    original = stage(root)
    assert load_view(root / "serving", root / "index", original).search is not None
    prepare = search_store.allow_generation_reads

    def interrupted(directory, files):
        prepare(directory, files)
        raise RuntimeError("stop before rename")

    for module, store, number in ((search_store, "index", 2), (serving, "serving", 3)):
        pointer = root / store / "current.json"
        prior = pointer.read_bytes()
        with patch.object(module, "allow_generation_reads", interrupted):
            try:
                stage(root, number)
            except RuntimeError as exc:
                assert str(exc) == "stop before rename"
            else:
                raise AssertionError("expected interruption before publication")
        assert pointer.read_bytes() == prior
        assert load_view(root / "serving", root / "index", original).search is not None


def approved_reader(root):
    from api.serving import candidates

    generation = candidates(root / "serving")[0]
    view = load_view(root / "serving", root / "index", generation)
    assert len(view.events) == 3 and view.search is not None
    for store in ("serving", "index"):
        denied(lambda: list((root / store / ".staging").iterdir()))
        denied(lambda: (root / store / "current.json").open("ab"))
    denied(lambda: (root / "gold" / "current.json").read_bytes())
    denied(lambda: list((root / "bronze").iterdir()))


def outsider(root):
    denied(lambda: (root / "serving" / "current.json").read_bytes())
    denied(lambda: (root / "index" / "current.json").read_bytes())


def main():
    assert sys.platform == "linux" and os.geteuid() == 0
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "pipeline"
        root.mkdir()
        root.chmod(0o755)
        root.parent.chmod(0o755)
        os.chown(root, WRITER_UID, DATA_GID)
        run_as(WRITER_UID, DATA_GID, [], lambda: publish(root))
        for store, subdir in (("serving", "generations"), ("index", "publications")):
            tree = root / store
            assert stat.S_IMODE(tree.stat().st_mode) == 0o750
            assert stat.S_IMODE((tree / ".staging").stat().st_mode) == 0o700
            assert stat.S_IMODE((tree / "current.json").stat().st_mode) == 0o640
            for generation in (tree / subdir).iterdir():
                assert stat.S_IMODE(generation.stat().st_mode) == 0o750
                assert all(stat.S_IMODE(file.stat().st_mode) == 0o640 and file.stat().st_gid == DATA_GID
                           for file in generation.iterdir())
        run_as(READER_UID, READER_GID, [DATA_GID], lambda: approved_reader(root))
        run_as(OUTSIDER_UID, OUTSIDER_GID, [], lambda: outsider(root))
    print("PASS Linux writer, group reader, outsider, private staging, and pre-rename recovery")


if __name__ == "__main__":
    main()
