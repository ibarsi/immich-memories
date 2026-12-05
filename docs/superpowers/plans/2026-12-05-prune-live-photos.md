# prune-live-photos Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `prune-live-photos` mise task that moves the motion videos of Apple Live Photos to the Immich trash and keeps the still images.

**Architecture:** A shared `immich.py` holds the request helpers that `memories.py` has today. A new host-only script `prune_live_photos.py` reads all images and videos through `/search/metadata`, builds two lists (linked videos, orphan videos), and prints them or acts on them. A real run trashes each batch first and unlinks it second, so a rerun finishes the work of a run that stopped.

**Tech Stack:** Python 3 standard library only, mise 2026.10, Immich v3.2.2 API.

**Spec:** `docs/superpowers/specs/2026-12-05-live-photo-cleanup-design.md`

## Global Constraints

- Standard library only. No new dependencies.
- No file-name matching. Only the `livePhotoVideoId` link and `visibility: hidden` decide what is a motion video.
- Every trash call sends `{"ids": [...], "force": false}`. Never send `force: true`.
- The script never trashes or changes an image, except to set `livePhotoVideoId` to `null`.
- Batch size: 100.
- Real-run order in each batch: trash the videos in one `DELETE /assets` call, then `PUT /assets/{id}` with `{"livePhotoVideoId": null}` for each image.
- A real run asks the user to type `yes` before any change.
- Flags: `--dry-run`, `--include-orphans`.
- Image tag bump: `compose.yaml` `image: immich-memories-cpu:2026.12.05-1` (see `AGENTS.md`).
- Run `/simplify` before each commit that changes code (not for docs or tests).
- Tests are plain `assert` functions in `test_prune_live_photos.py`, run with `python3 test_prune_live_photos.py`. There is no test framework in this repo.

## Review Focus

1. **Paging ends correctly.** `nextPage` is a string or `null`. The fetch must read every page and stop. Test: `test_fetch_assets_reads_every_page` (Task 2).
2. **A linked video that is not trashed and not in the search** (for example, in a locked folder) must not be trashed or unlinked. Test: `test_prune_skips_unknown_missing_video` (Task 3).
3. **One video with two linked images** is trashed once and both images get unlinked. Tests: `test_classify_shared_video` (Task 2), `test_prune_shared_video_trashed_once` (Task 3).
4. **The user types anything but `yes`**, so nothing changes. Test: `test_main_aborts_without_yes` (Task 3).
5. **A trash call fails** (for example, 403 because the key lacks `asset.delete`). The batch must not get unlinked, so a rerun still finds it. Test: `test_prune_stops_before_unlink_when_trash_fails` (Task 3).

---

### Task 1: Move the request helpers to `immich.py`

**Files:**
- Create: `immich.py`
- Modify: `memories.py:19-20` (remove `API_URL`, `API_KEY`), `memories.py:47-65` (remove `request`, `json_request`), imports at the top
- Modify: `Dockerfile` (`COPY memories.py themes.json entrypoint.sh ./` gets `immich.py`)
- Modify: `compose.yaml` (tag to `2026.12.05-1`)

**Interfaces:**
- Produces, in `immich.py`:
  - `API_URL: str`, `API_KEY: str` (same env vars and defaults as today)
  - `request(path, *, method="GET", payload=None, headers=None) -> tuple[bytes, str]`
  - `json_request(path, *, method="GET", payload=None) -> Any`
- `memories.py` uses `from immich import API_KEY, API_URL, json_request, request`. `multipart_upload()` keeps its direct use of `API_URL` and `API_KEY`.

- [ ] **Step 1: Move the code without a change in behavior.** Copy the two constants and the two functions as they are. Remove the imports that `memories.py` no longer uses (check `urllib.error` with `grep`).
- [ ] **Step 2: Check `memories.py` still loads.** Run: `python3 -c "import memories; print(memories.API_URL)"`. Expected: prints the URL, no error.
- [ ] **Step 3: Check the image builds.** Run: `docker compose --env-file .env build`. Expected: build succeeds, image `immich-memories-cpu:2026.12.05-1`.
- [ ] **Step 4: Check the module is in the image.** Run: `docker run --rm --entrypoint python3 immich-memories-cpu:2026.12.05-1 -c "import sys; sys.path.insert(0, '/app'); import memories"`. Expected: no error.
- [ ] **Step 5: Run `/simplify`, then commit.**

```bash
git add immich.py memories.py Dockerfile compose.yaml
git commit -m "refactor: move the Immich request helpers to immich.py"
```

Do not run `mise run up`. The user deploys after the merge.

### Task 2: Dry run of `prune_live_photos.py`

**Files:**
- Create: `prune_live_photos.py`
- Create: `test_prune_live_photos.py`
- Modify: `mise.toml` (new task)

**Interfaces:**
- Consumes: `json_request` from `immich`.
- Produces, in `prune_live_photos.py`:
  - `fetch_assets(asset_type: str) -> list[dict]`: pages `POST /search/metadata` with `{"type": asset_type, "size": 1000, "page": n}` until `assets.nextPage` is null. `nextPage` is a string; convert it with `int()`.
  - `classify(images: list[dict], videos: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]`: returns `(links, orphans)`. `links` maps each `livePhotoVideoId` to the images that link to it, in input order. `orphans` is each video with `visibility == "hidden"` whose `id` is not a key of `links`.
  - `resolve_missing(video_ids: list[str]) -> tuple[set[str], set[str]]`: for each ID, `GET /assets/{id}`. Returns `(trashed, unknown)`. `trashed` holds IDs with `isTrashed` true. All others go in `unknown`.
  - `main(argv: list[str] | None = None) -> int` with argparse flags `--dry-run` and `--include-orphans`.
- Tests replace `prune_live_photos.json_request` with a fake. Do not call the server in tests.

- [ ] **Step 1: Write the failing tests** in `test_prune_live_photos.py`, with a `__main__` block that runs every `test_*` function and prints `ok`:

```python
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
    # fake json_request: page 1 -> nextPage "2", page 2 -> nextPage None
    # assert both pages' items come back, in order, and exactly 2 calls
    ...

def test_resolve_missing_splits_trashed_and_unknown():
    # fake GET /assets/{id}: v1 -> isTrashed True, v2 -> isTrashed False
    assert resolve_missing(["v1", "v2"]) == ({"v1"}, {"v2"})
```

`test_fetch_assets_reads_every_page` needs only the two asserts in its comment. Write its fake with the response shape `{"assets": {"items": [...], "nextPage": "2"}}`.

- [ ] **Step 2: Run the tests.** Run: `python3 test_prune_live_photos.py`. Expected: fails with `ImportError` (no `prune_live_photos`).
- [ ] **Step 3: Implement `fetch_assets`, `classify`, `resolve_missing`, and the dry-run path of `main`.** The dry run prints:
  1. A header with the count, then one line for each linked video: the video file name (or its ID if the video is missing from the search), then the image file names. Mark trashed videos `in trash, unlink only`. Mark unknown videos `not found, skipped`.
  2. A header with the orphan count, then one line for each orphan: file name, `localDateTime`, ID.
  3. A summary line with the counts.
  Without `--dry-run`, `main` prints `real run not implemented` and returns 1 (Task 3 replaces this).
- [ ] **Step 4: Run the tests.** Run: `python3 test_prune_live_photos.py`. Expected: `ok`.
- [ ] **Step 5: Add the mise task** to `mise.toml`:

```toml
[tasks.prune-live-photos]
description = "Move Live Photo motion videos to the Immich trash (use --dry-run first)"
raw = true
run = "set -a; . ./.env; set +a; python3 prune_live_photos.py"
```

`raw = true` connects stdin, so the `yes` prompt in Task 3 works. mise appends the user's arguments to the end of `run`.

- [ ] **Step 6: Run the dry run against the server.** Run: `mise run prune-live-photos -- --dry-run`. Expected: about 1,705 linked videos, about 86 orphans, 0 `not found`. Nothing changes on the server (the API key only needs read scopes).
- [ ] **Step 7: Run `/simplify`, then commit.**

```bash
git add prune_live_photos.py test_prune_live_photos.py mise.toml
git commit -m "feat: add a dry run for prune-live-photos"
```

### Task 3: Real run

**Files:**
- Modify: `prune_live_photos.py`
- Modify: `test_prune_live_photos.py`
- Modify: `README.md` (task, flags, API key scopes `asset.read`, `asset.update`, `asset.delete`, the rerun behavior)

**Interfaces:**
- Consumes: `classify`, `resolve_missing`, `json_request`.
- Produces, in `prune_live_photos.py`:
  - `trash(video_ids: list[str]) -> None`: `DELETE /assets` with `{"ids": video_ids, "force": False}`.
  - `unlink(image_id: str) -> None`: `PUT /assets/{image_id}` with `{"livePhotoVideoId": None}`.
  - `prune(links: dict[str, list[dict]], trashed: set[str], unknown: set[str], batch_size: int = 100) -> None`: drops `unknown` keys. For each batch of the remaining video IDs (in `links` order): call `trash()` once with the IDs that are not in `trashed` (skip the call if that list is empty), then `unlink()` each image of the batch. An exception stops the run.
  - `trash_orphans(orphans: list[dict], batch_size: int = 100) -> None`: `trash()` in batches.
- `main` real run: print the same lists as the dry run, then the prompt `Type yes to move N videos to the Immich trash: ` (N includes orphans only with `--include-orphans`). Any answer but `yes` prints `aborted` and returns 1. Then `prune(...)`, then `trash_orphans(...)` if `--include-orphans`.
- Tests replace `prune_live_photos.trash` and `prune_live_photos.unlink` with recorders that append `("trash", ids)` and `("unlink", id)` to one list. Replace `builtins.input` for the prompt test.

- [ ] **Step 1: Write the failing tests:**

```python
def test_prune_trashes_then_unlinks_in_batches():
    links = {f"v{n}": [{"id": f"i{n}"}] for n in range(150)}
    prune(links, set(), set())
    assert calls[0] == ("trash", [f"v{n}" for n in range(100)])
    assert calls[1:101] == [("unlink", f"i{n}") for n in range(100)]
    assert calls[101] == ("trash", [f"v{n}" for n in range(100, 150)])
    assert len(calls) == 152

def test_prune_already_trashed_only_unlinks():
    prune({"v1": [{"id": "i1"}]}, {"v1"}, set())
    assert calls == [("unlink", "i1")]

def test_prune_skips_unknown_missing_video():
    prune({"v1": [{"id": "i1"}]}, set(), {"v1"})
    assert calls == []

def test_prune_shared_video_trashed_once():
    prune({"v1": [{"id": "i1"}, {"id": "i2"}]}, set(), set())
    assert calls == [("trash", ["v1"]), ("unlink", "i1"), ("unlink", "i2")]

def test_prune_stops_before_unlink_when_trash_fails():
    # trash recorder raises RuntimeError on its 2nd call; 150 pairs
    # assert RuntimeError propagates, and no ("unlink", "i100".."i149") in calls

def test_main_aborts_without_yes():
    # fake fetch/classify inputs with one linked pair; input() returns "y"
    assert main([]) == 1 and calls == []

def test_trash_sends_force_false():
    # fake json_request records (path, method, payload)
    trash(["v1"])
    assert recorded == [("/assets", "DELETE", {"ids": ["v1"], "force": False})]
```

- [ ] **Step 2: Run the tests.** Run: `python3 test_prune_live_photos.py`. Expected: the new tests fail (`prune` not defined).
- [ ] **Step 3: Implement `trash`, `unlink`, `prune`, `trash_orphans` and the real-run path of `main`.**
- [ ] **Step 4: Run the tests.** Run: `python3 test_prune_live_photos.py`. Expected: `ok`.
- [ ] **Step 5: Update `README.md`.**
- [ ] **Step 6: Run `/simplify`, then commit.**

```bash
git add prune_live_photos.py test_prune_live_photos.py README.md
git commit -m "feat: add the real run for prune-live-photos"
```

### Task 4: Rerun proof on one real pair (gate, with the user)

This task changes data on the server. Ask the user before each change.

- [ ] **Step 1: Ask the user to add the `asset.update` and `asset.delete` scopes** to the API key in the Immich web UI. Wait for confirmation.
- [ ] **Step 2: Pick one linked pair** from the dry-run output and show it to the user. Wait for the user's approval of that pair.
- [ ] **Step 3: Trash only its video** with one `trash([video_id])` call (for example, `python3 -c "import prune_live_photos as p; p.trash(['<id>'])"` after `set -a; . ./.env; set +a`). If Immich refuses, stop and report to the user.
- [ ] **Step 4: Run the dry run.** Expected: the pair shows `in trash, unlink only`. If Immich cleared the link by itself, the pair does not show; report that to the user (no dangling link can exist then).
- [ ] **Step 5: Unlink only that image** with `unlink('<image_id>')`, the same call that `prune()` makes after a stopped run. Then `GET /assets/<image_id>`. Expected: `livePhotoVideoId` is `null`. `GET /assets/<video_id>`: `isTrashed` is true.
- [ ] **Step 6: Run the dry run again.** Expected: the pair is gone, and the linked count is one lower.
- [ ] **Step 7: Report the results to the user.** The full run (`mise run prune-live-photos`, and `--include-orphans` if wanted) is the user's to start.
