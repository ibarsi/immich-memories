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

## Files

| Path | Purpose |
| --- | --- |
| `memories.py` | Selection, rendering and upload |
| `themes.json` | Theme names and search prompts |
| `entrypoint.sh` | Scheduler loop |
| `music/` | Background tracks. `mise run setup` downloads them. See `music/LICENSES.md`. |
| `work/` | Render output and history. Git ignores it. |

## Development

Install the secret scan hook once with `pre-commit install`. It needs `gitleaks`
and `pre-commit`. The same scan runs in GitHub Actions.

`compose.yaml` pins the image tag. If you change `memories.py`, `themes.json`,
`entrypoint.sh` or the `Dockerfile`, bump the tag in the same commit. See
`AGENTS.md`.
