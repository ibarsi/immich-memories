# immich-memories

## Image version

`compose.yaml` pins `image:` to a fixed tag, so `docker compose up` reuses an
existing image and silently ignores code changes. Whenever a change touches a
file the `Dockerfile` copies in (`memories.py`, `themes.json`, `entrypoint.sh`)
or the `Dockerfile` itself, bump the tag in the same commit.

Tag format: `YYYY.MM.DD-N` (today's date; `N` starts at 1 and increments for
further bumps that day). Then deploy with `mise run up`.
