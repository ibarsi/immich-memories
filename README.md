# Immich Memories CPU worker

This worker queries the NAS-hosted Immich API, renders on Omen CPU, and uploads
finished videos back to Immich. It keeps only temporary source frames during a
render; `work/` is excluded from version control.

Run a one-off generation with:

```sh
docker compose --env-file .env run --rm --entrypoint python3 immich-memories /app/memories.py generate --all
```

The long-running service generates one randomly chosen theme daily at 02:00
in `TZ`. It records every selected source asset in `work/history/`, so a later
memory never reuses a source image from an earlier manifest.
