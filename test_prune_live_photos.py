"""Checks for prune_live_photos.py. Run: python3 test_prune_live_photos.py"""

import builtins
from datetime import UTC, datetime

import prune_live_photos as p
from prune_live_photos import classify, fetch_assets, main, prune, resolve_missing, split_recent, trash, unlink


def test_split_recent_holds_back_orphans_uploaded_in_the_last_day():
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    old = {"id": "v1", "createdAt": "2026-12-04T11:59:59.000Z"}
    new = {"id": "v2", "createdAt": "2026-12-04T12:00:01.000Z"}
    assert split_recent([old, new], now) == ([old], [new])


def test_main_include_orphans_skips_recent_orphans():
    calls = record_changes()
    assets = {"IMAGE": [],
              "VIDEO": [{"id": "old", "originalFileName": "a.mov", "visibility": "hidden", "createdAt": "2020-01-01T00:00:00.000Z"},
                        {"id": "new", "originalFileName": "b.mov", "visibility": "hidden", "createdAt": datetime.now(UTC).isoformat()}]}
    p.fetch_assets = lambda asset_type: assets[asset_type]
    builtins.input = lambda prompt: "yes"
    assert main(["--include-orphans"]) == 0
    assert calls == [("trash", ["old"])]


def fake_json_request(responses, calls):
    def fake(path, *, method="GET", payload=None):
        calls.append((path, method, payload))
        return responses(path, payload)
    return fake


def record_changes(fail_on_trash_call=None):
    """Replace trash() and unlink() with recorders. Return the shared list of calls."""
    calls = []

    def fake_trash(ids):
        if sum(call[0] == "trash" for call in calls) + 1 == fail_on_trash_call:
            raise RuntimeError("Immich DELETE /assets returned 403")
        calls.append(("trash", ids))

    p.trash = fake_trash
    p.unlink = lambda image_id: calls.append(("unlink", image_id))
    return calls


def test_classify_linked_pair():
    img = {"id": "i1", "livePhotoVideoId": "v1"}
    vid = {"id": "v1", "visibility": "hidden"}
    links, orphans = classify([img], [vid])
    assert links == {"v1": [img]} and orphans == []


def test_classify_shared_video():
    a, b = {"id": "i1", "livePhotoVideoId": "v1"}, {"id": "i2", "livePhotoVideoId": "v1"}
    links, _ = classify([a, b], [{"id": "v1", "visibility": "hidden"}])
    assert links == {"v1": [a, b]}


def test_classify_orphans_are_hidden_and_unlinked_only():
    hidden = {"id": "v2", "visibility": "hidden"}
    timeline = {"id": "v3", "visibility": "timeline"}
    _, orphans = classify([{"id": "i1", "livePhotoVideoId": None}], [hidden, timeline])
    assert orphans == [hidden]


def test_fetch_assets_reads_every_page():
    pages = {1: {"items": [{"id": "a"}], "nextPage": "2"}, 2: {"items": [{"id": "b"}], "nextPage": None}}
    calls = []
    p.json_request = fake_json_request(lambda path, payload: {"assets": pages[payload["page"]]}, calls)
    assert fetch_assets("IMAGE") == [{"id": "a"}, {"id": "b"}]
    assert len(calls) == 2


def test_resolve_missing_splits_trashed_and_unknown():
    info = {"/assets/v1": {"isTrashed": True}, "/assets/v2": {"isTrashed": False}}
    p.json_request = fake_json_request(lambda path, payload: info[path], [])
    assert resolve_missing(["v1", "v2"]) == ({"v1"}, {"v2"})


def test_prune_trashes_then_unlinks_in_batches():
    calls = record_changes()
    links = {f"v{n}": [{"id": f"i{n}"}] for n in range(150)}
    prune(links, set(), set())
    assert calls[0] == ("trash", [f"v{n}" for n in range(100)])
    assert calls[1:101] == [("unlink", f"i{n}") for n in range(100)]
    assert calls[101] == ("trash", [f"v{n}" for n in range(100, 150)])
    assert len(calls) == 152


def test_prune_already_trashed_only_unlinks():
    calls = record_changes()
    prune({"v1": [{"id": "i1"}]}, {"v1"}, set())
    assert calls == [("unlink", "i1")]


def test_prune_skips_unknown_missing_video():
    calls = record_changes()
    prune({"v1": [{"id": "i1"}]}, set(), {"v1"})
    assert calls == []


def test_prune_shared_video_trashed_once():
    calls = record_changes()
    prune({"v1": [{"id": "i1"}, {"id": "i2"}]}, set(), set())
    assert calls == [("trash", ["v1"]), ("unlink", "i1"), ("unlink", "i2")]


def test_prune_stops_before_unlink_when_trash_fails():
    calls = record_changes(fail_on_trash_call=2)
    links = {f"v{n}": [{"id": f"i{n}"}] for n in range(150)}
    try:
        prune(links, set(), set())
    except RuntimeError:
        pass
    else:
        raise AssertionError("prune() must raise when trash() fails")
    assert not any(call == ("unlink", f"i{n}") for call in calls for n in range(100, 150))


def test_main_aborts_without_yes():
    calls = record_changes()
    assets = {"IMAGE": [{"id": "i1", "originalFileName": "a.heic", "livePhotoVideoId": "v1"}],
              "VIDEO": [{"id": "v1", "originalFileName": "a.mov", "visibility": "hidden"}]}
    p.fetch_assets = lambda asset_type: assets[asset_type]
    builtins.input = lambda prompt: "y"
    assert main([]) == 1 and calls == []


def fake_empty_request(recorded):
    """Immich answers DELETE /assets with 204 and an empty body."""
    def fake(path, *, method="GET", payload=None, headers=None):
        recorded.append((path, method, payload))
        return b"", ""
    return fake


def test_trash_sends_force_false_and_accepts_empty_response():
    recorded = []
    p.request = fake_empty_request(recorded)
    trash(["v1"])
    assert recorded == [("/assets", "DELETE", {"ids": ["v1"], "force": False})]


def test_unlink_sets_link_to_null_and_accepts_empty_response():
    recorded = []
    p.request = fake_empty_request(recorded)
    unlink("i1")
    assert recorded == [("/assets/i1", "PUT", {"livePhotoVideoId": None})]


if __name__ == "__main__":
    patched = {name: getattr(p, name) for name in ("json_request", "request", "fetch_assets", "trash", "unlink")}
    real_input = builtins.input
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            for attr, value in patched.items():
                setattr(p, attr, value)
            builtins.input = real_input
    print("ok")
