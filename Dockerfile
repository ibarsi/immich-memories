FROM python:3.15-slim

RUN apt-get update \
    && apt-get install --no-install-recommends -y ffmpeg libheif-examples \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 memories

WORKDIR /app
COPY memories.py immich.py themes.json entrypoint.sh ./
RUN chmod 0755 /app/entrypoint.sh /app/memories.py

USER memories
ENTRYPOINT ["/app/entrypoint.sh"]
