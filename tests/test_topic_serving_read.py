from tests.test_topic_serving_store import identity, put


def test_same_parent_fallback_and_exact_archive_are_independent(tmp_path):
    from api.topic_serving import TopicServingRepository
    from tests.topic_serving_verify import FixtureAuthority

    first = put(tmp_path, "first")
    second = put(tmp_path, "second")
    third = put(tmp_path, "third")
    repo = TopicServingRepository(tmp_path, FixtureAuthority(tmp_path, identity()))
    head = (tmp_path / "current.json").read_bytes()

    assert repo.open_exact(first["generation"], publication=first["publication"]).overview()["topics"][0]["topic_id"] == "first"
    assert repo.open_archive("a" * 64).generation == third["generation"]
    assert (tmp_path / "current.json").read_bytes() == head

    (tmp_path / "publications" / third["publication"] / "manifest.json").write_text("[]")
    assert repo.open_exact(third["generation"], publication=third["publication"]) is None
    assert repo.open_active() is None
    prior = repo.open_active(allow_fallback=True)
    assert prior.generation == second["generation"] and prior.fallback
    assert repo.open_archive("a" * 64).generation == second["generation"]

    repo.authority.head = "b" * 64
    assert repo.open_active(allow_fallback=True) is None
    assert prior.overview()["status"] == "unavailable"


def test_one_request_pins_serving_generation_but_rechecks_active_g01(tmp_path, monkeypatch):
    from api.topic_serving import TopicServingRepository
    from tests.topic_serving_verify import FixtureAuthority

    first = put(tmp_path, "first")
    auth = FixtureAuthority(tmp_path, identity())
    repo = TopicServingRepository(tmp_path, auth)
    view = repo.open_active()
    later = put(tmp_path, "later")
    assert repo.open_active().generation == later["generation"]
    assert view.overview()["serving_generation"] == first["generation"]

    load = view._loaded.rows

    def change_head(table):
        rows = load(table)
        auth.head = "b" * 64
        return rows

    monkeypatch.setattr(view._loaded, "rows", change_head)
    assert view.overview()["status"] == "unavailable"


def test_untrusted_pointer_cannot_select_even_valid_fallback(tmp_path):
    from api.topic_serving import TopicServingRepository
    from tests.topic_serving_verify import FixtureAuthority

    first = put(tmp_path)
    repo = TopicServingRepository(tmp_path, FixtureAuthority(tmp_path, identity()))
    path = tmp_path / "current.json"
    for bad in ('[]', 'null', '{"current":null,"current":0}'):
        path.write_text(bad)
        assert repo.open_active(allow_fallback=True) is None
        assert repo.open_exact(first["generation"], publication=first["publication"]).generation == first["generation"]


def test_latest_corruption_does_not_revive_an_older_parent(tmp_path):
    from api.topic_serving import TopicServingRepository
    from tests.topic_serving_verify import FixtureAuthority

    old = put(tmp_path)
    new = put(tmp_path, "new", parent="b")
    root = tmp_path / "publications" / new["publication"]
    (root / "manifest.json").write_text("null")
    authority = FixtureAuthority(tmp_path, identity("b"))
    repo = TopicServingRepository(tmp_path, authority)
    assert repo.open_active(allow_fallback=True) is None
    assert repo.open_exact(old["generation"], publication=old["publication"]).generation == old["generation"]


def test_simultaneous_first_read_reuses_one_parsed_table(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    import api.topic_serving as serving
    from tests.topic_serving_verify import FixtureAuthority

    put(tmp_path)
    repo = serving.TopicServingRepository(tmp_path, FixtureAuthority(tmp_path, identity()))
    view = repo.open_active()
    parsed = []
    original = serving.read_table

    def record(folder, manifest, name):
        parsed.append(name)
        return original(folder, manifest, name)

    monkeypatch.setattr(serving, "read_table", record)
    start = Barrier(2)

    def open_windows():
        start.wait(timeout=5)
        return view.read("topic_windows")

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [executor.submit(open_windows) for _ in range(2)]
        assert all(task.result()["rows"] == [] for task in results)
    assert parsed == ["topic_windows"]
