"""Shared Immich API helpers."""

import json
import os
import urllib.error
import urllib.request

API_URL = os.environ.get("IMMICH_URL", "http://immich-server:2283/api").rstrip("/")
API_KEY = os.environ.get("IMMICH_MEMORIES_API_KEY", "")


def request(path, *, method="GET", payload=None, headers=None):
    if not API_KEY:
        raise RuntimeError("IMMICH_MEMORIES_API_KEY is not configured")
    body = None if payload is None else json.dumps(payload).encode()
    request_headers = {"x-api-key": API_KEY, **(headers or {})}
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{API_URL}{path}", data=body, method=method, headers=request_headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            return response.read(), response.headers.get_content_type()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:500]
        raise RuntimeError(f"Immich {method} {path} returned {error.code}: {detail}") from error


def json_request(path, *, method="GET", payload=None):
    content, _ = request(path, method=method, payload=payload)
    return json.loads(content)
