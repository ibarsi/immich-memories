"""Checks for prune_live_photos.py. Run: python3 test_prune_live_photos.py"""

import prune_live_photos as p
from prune_live_photos import classify, fetch_assets, resolve_missing


def fake_json_request(responses, calls):
    def fake(path, *, method="GET", payload=None):
        calls.append((path, method, payload))
        return responses(path, payload)
    return fake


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


if __name__ == "__main__":
    real_json_request = p.json_request
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            p.json_request = real_json_request
    print("ok")
