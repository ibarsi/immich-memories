#!/bin/sh
set -eu

if [ -z "${IMMICH_MEMORIES_API_KEY:-}" ]; then
  echo "immich-memories: waiting for IMMICH_MEMORIES_API_KEY"
elif [ "${IMMICH_MEMORIES_RUN_ON_START:-false}" = "true" ] && [ ! -f /work/.initial-preview-complete ]; then
  if python3 /app/memories.py generate --random; then
    touch /work/.initial-preview-complete
  fi
fi

last_run_file="/work/.last-scheduled-run"
last_run="$(cat "$last_run_file" 2>/dev/null || true)"
while true; do
  now_hour="$(date +%H)"
  now_minute="$(date +%M)"
  now_stamp="$(date +%F)"
  now_weekday="$(date +%u)"

  if [ "${IMMICH_MEMORIES_API_KEY:-}" ] \
    && { [ -z "${IMMICH_MEMORIES_SCHEDULE_WEEKDAY:-}" ] || [ "$now_weekday" = "$IMMICH_MEMORIES_SCHEDULE_WEEKDAY" ]; } \
    && [ "$now_hour" = "${IMMICH_MEMORIES_SCHEDULE_HOUR:-02}" ] \
    && [ "$now_minute" = "${IMMICH_MEMORIES_SCHEDULE_MINUTE:-00}" ] \
    && [ "$last_run" != "$now_stamp" ]; then
    if python3 /app/memories.py generate --random; then
      printf '%s\n' "$now_stamp" > "$last_run_file"
      last_run="$now_stamp"
    else
      # Not persisted, so a restart still retries, but no second attempt this minute.
      last_run="$now_stamp"
      echo "immich-memories: scheduled generation failed; it will retry at the next scheduled time"
    fi
  fi

  sleep 30
done
