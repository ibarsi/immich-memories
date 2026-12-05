# immich-memories

Weekly 9:16 "memory" videos for [Immich](https://immich.app), rendered on CPU.

The worker finds photos and videos with Immich smart search. Each theme in
`themes.json` has its own search prompts. The worker picks the best matches,
renders a slideshow with `ffmpeg` and music from `music/`, and uploads the
video to Immich. It tags the video `Memory: Generated` and adds it to the
`Memories — Generated` album.

The worker keeps source frames only during a render. It records every selected
asset in `work/history/`, so a later memory never reuses a source image.

## Requirements

- A running Immich server and an API key for it
- Docker with Compose
- [mise](https://mise.jdx.dev) (optional, for the `setup`, `up` and `down` tasks)
- `curl`, to download the music

## Setup

1. Copy `.env.example` to `.env`.
2. Set `IMMICH_URL`, `TZ` and `IMMICH_MEMORIES_API_KEY` in `.env`.
3. Start the service:

```sh
mise run up
```

The `up` task runs `mise run setup` first. That task downloads the tracks
listed in `music/tracks.txt` and skips the files that exist. Run `mise run down`
to stop the service.

## Schedule

The service generates one random theme each week. The default is Sunday at
02:00 in `TZ`. Change it with these variables in `compose.yaml`:

| Variable | Meaning |
| --- | --- |
| `IMMICH_MEMORIES_SCHEDULE_WEEKDAY` | 1 (Monday) to 7 (Sunday). Empty means every day. |
| `IMMICH_MEMORIES_SCHEDULE_HOUR` | Hour, `00` to `23`. |
| `IMMICH_MEMORIES_SCHEDULE_MINUTE` | Minute, `00` to `59`. |
| `IMMICH_MEMORIES_RUN_ON_START` | `true` renders one preview on the first start. |
| `IMMICH_MEMORIES_FFMPEG_THREADS` | Thread count for `ffmpeg`. |

## Manual runs

Render every theme once:

```sh
docker compose --env-file .env run --rm --entrypoint python3 immich-memories /app/memories.py generate --all
```

`memories.py` has these subcommands:

- `preview [theme] [--all]`: build a selection manifest and do not render.
- `generate [theme] [--all] [--random]`: select, render and upload.
- `render <manifest>`: render a reviewed manifest.

## Prune Live Photo videos

An Apple Live Photo uploads as a still image and a short motion video. The
`prune-live-photos` task moves the motion videos to the Immich trash and keeps
the images. It runs on the host and reads `.env`.

1. List the videos. This changes nothing:

   ```sh
   mise run prune-live-photos -- --dry-run
   ```

2. Move the linked videos to the trash. Type `yes` at the prompt:

   ```sh
   mise run prune-live-photos
   ```

3. To also trash the hidden videos that no image links to, add
   `--include-orphans`. The task skips orphans uploaded less than 24 hours
   ago and lists them. A Live Photo's video can upload before its image, so a
   new orphan can still get its link.

The task finds a motion video only through the image's `livePhotoVideoId`
link. It does not match file names, because `IMG_####` names repeat across
years. For each batch of 100, it trashes the videos and then removes the
links. If a run stops, run it again. It finds the images that still have a
link and finishes the work.

The dry run needs the `asset.read` scope on the API key. The real run also
needs `asset.update` and `asset.delete`. Immich keeps trashed assets for the
number of days in its trash setting.

## Files

| Path | Purpose |
| --- | --- |
| `memories.py` | Selection, rendering and upload |
| `immich.py` | Shared Immich API helpers |
| `prune_live_photos.py` | The `prune-live-photos` task |
| `themes.json` | Theme names and search prompts |
| `entrypoint.sh` | Scheduler loop |
| `music/` | Background tracks. `mise run setup` downloads them. See `music/LICENSES.md`. |
| `work/` | Render output and history. Git ignores it. |
| `tools/` | Release script and its tests. The image does not contain them. |
| `CHANGELOG.md` | Written by the release workflow. Do not edit it by hand. |

## Development

Install the secret scan hook once with `pre-commit install`. It needs `gitleaks`
and `pre-commit`. The same scan runs in GitHub Actions.

Run the checks for `prune_live_photos.py` with `python3 test_prune_live_photos.py`.

### Releases

Versions are `0.x` and come from [conventional commits](https://www.conventionalcommits.org). `fix:` is a patch, `feat:` is a minor, and while the project is pre-1.0 a breaking change (`feat!:` or a `BREAKING CHANGE:` footer) is also a minor. Reaching `1.0.0` is a deliberate decision: tag `v1.0.0` by hand.

Pull requests are squash-merged, so the pull request title becomes the commit message, and it has to be a conventional commit. CI rejects titles that are not.

Merging to `main` cuts a release when the new commits include a `feat`, a `fix`, or a breaking change. The workflow writes `CHANGELOG.md`, tags, and pushes with the release deploy key. That tag builds the image at `ghcr.io/ibarsi/immich-memories` and opens the GitHub Release. A `docs` or `chore` merge publishes nothing. Follow the build with `gh run watch`.

To deploy, run `mise run up`. It pulls `latest` and recreates the container. `mise run up 0.2.0` runs one version, and `IMMICH_MEMORIES_VERSION` in `.env` pins it. `mise release:preview` prints what the next merge would cut.

If a release fails, find the failed step with `gh run list`.

- If `cut-release` fails, no tag exists. Fix the cause and re-run the job with `gh run rerun <id>`. The next merge to `main` also retries.
- If `release` fails after the tag exists, re-run that job. Do not move or delete the tag. The `release tags` ruleset blocks it.
- A release is ready when the package page lists the version. The image build can still fail after the git tag exists.

The first image is private. GitHub creates a new GHCR package as private. Make it public in the package settings, or run `docker login ghcr.io` on the host that runs `mise run up`.
