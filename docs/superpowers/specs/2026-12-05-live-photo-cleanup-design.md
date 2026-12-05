# Live Photo cleanup: design

## Intent

Apple Live Photos upload to Immich as two assets: a still image and a short,
low-frame-rate motion video. The user wants to keep only the still image. A
mise task finds the motion videos and moves them to the Immich trash. A dry
run lists them first and changes nothing.

## Goals

- `mise run prune-live-photos -- --dry-run` prints two lists and changes
  nothing:
  1. Linked motion videos: each image whose `livePhotoVideoId` is set, with
     the video that the field points to. A pair whose video is already in the
     trash shows as "in trash, unlink only".
  2. Orphan motion videos: hidden videos (`visibility: hidden`) that no
     image links to.
- `mise run prune-live-photos` moves each linked video to the trash, then
  removes the link from its image.
- A rerun finishes the work of a run that stopped. The task does not keep
  its own state file. The image link is the marker, and it changes last.
- `mise run prune-live-photos -- --include-orphans` also moves the orphan videos
  to the trash.

## Non-goals and anti-goals

- No file-name matching. `IMG_####` names repeat across years (for example,
  `IMG_1260.MOV` from 2026 and `IMG_1260.JPG` from 2020). A name match would
  trash real videos.
- No permanent delete. Always send `force: false`.
- The task never changes or trashes an image.

## Facts from the server (Immich v3.2.2, read-only checks on 2026-12-05)

- `IMMICH_URL` in `.env` is a LAN IP, and the host can reach it. The task runs
  on the host, not in the container.
- Trash is on: `GET /server/config` returns `trashDays: 30`.
- The library has 9,419 images, 1,706 linked Live Photos and 86 orphan
  hidden videos.
- `POST /search/metadata` returns hidden videos by default. Each item has
  `visibility` and `livePhotoVideoId`. `duration` is an integer in
  milliseconds.
- Unlink: `PUT /assets/{id}` with `{"livePhotoVideoId": null}` (scope
  `asset.update`). The bulk `PUT /assets` does not accept this field.
- Trash: `DELETE /assets` with `{"ids": [...], "force": false}` (scope
  `asset.delete`).

## Approaches

1. **Standalone script `prune_live_photos.py` with a mise task.** (Chosen.)
2. A subcommand in `memories.py`. Rejected: it puts a tool that trashes
   assets into the scheduled container.
3. Inline shell with `curl` and `jq` in `mise.toml`. Rejected: paging and the
   two-step unlink and trash are fragile in shell.

The user chose 1. The user also asked to move the shared request code into a
shared module, so that the two scripts do not repeat it.

## Design

- **`immich.py` (new, shared):** move `API_URL`, `API_KEY`, `request()` and
  `json_request()` out of `memories.py`. `memories.py` imports them. Keep the
  behavior the same. `multipart_upload()` in `memories.py` also reads
  `API_KEY`, so it imports the name from `immich`.
- **`prune_live_photos.py` (new):** standard library only. It pages through
  `/search/metadata` for `IMAGE` and `VIDEO`. It builds the two lists, then
  prints them or acts on them.
- **`Dockerfile`:** copy `immich.py` too. Bump the image tag in
  `compose.yaml` to `2026.12.05-1` (see `AGENTS.md`). `prune_live_photos.py` does
  not go into the image.
- **`mise.toml`:** add a `prune-live-photos` task. It loads `.env` and runs
  `python3 prune_live_photos.py` with the arguments that the user gives.
- **`README.md`:** document the task, the flags and the API key scopes.

## Calls made by the agent (the user can change these)

- **Flag name:** `--include-orphans`.
- **Order in a real run (the user chose this over a state file):** work in
  batches of 100. Trash the videos of the batch in one call, then unlink each
  image of the batch. If a call fails, stop. The next run finds the images
  that still have a link.
- **Linked video not in the video search:** the search does not return
  trashed assets. For each such link, call `GET /assets/{id}`. If
  `isTrashed` is true, only unlink. If not, print the pair and skip it.
- **Shared video:** two images can link to the same video (two
  `IMG_1232.HEIC` copies do). Trash the video once and unlink both images.
- **Confirmation:** a real run prints the counts and asks the user to type
  `yes` before it changes anything.
- **Check:** one small `test_prune_live_photos.py` with `assert`s for the function
  that builds the two lists. It needs no server.

## Left to the builder

- **Rerun proof (gate before the full run).** The library has no dangling
  link today, so the rerun behavior is not proven. On one pair:
  1. Trash only the video.
  2. Run the dry run. Confirm that it lists the pair as "in trash, unlink
     only".
  3. Run the real task. Confirm that the image has no `livePhotoVideoId` and
     the video stays in the trash.
  4. If Immich refuses to trash a linked video, stop and bring the result
     to the user. (If Immich clears the link by itself on trash, no dangling
     link can exist, and the unlink step does no harm.)
  5. Restore the test video from the trash only if the user asks. It is a
     Live Photo video, so the trash is where it belongs.
- If the API key does not have `asset.update` and `asset.delete`, the real
  run fails on the first call. The user adds the scopes in the Immich web UI.
