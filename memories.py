#!/usr/bin/env python3
"""Build reviewable Immich theme selections and optionally render approved manifests."""

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path

API_URL = os.environ.get("IMMICH_URL", "http://immich-server:2283/api").rstrip("/")
API_KEY = os.environ.get("IMMICH_MEMORIES_API_KEY", "")
WORK_DIR = Path(os.environ.get("IMMICH_MEMORIES_WORK_DIR", "/work"))
MUSIC_DIR = Path(os.environ.get("IMMICH_MEMORIES_MUSIC_DIR", "/music"))
THEMES_PATH = Path("/app/themes.json")
MEMORY_ROOT_TAG = "Memory"
MEMORY_GENERATED_TAG = "Memory: Generated"
MEMORY_GENERATED_ALBUM = "Memories — Generated"
FFMPEG_THREADS = os.environ.get("IMMICH_MEMORIES_FFMPEG_THREADS", "2")
SELECTION_HISTORY_PATH = WORK_DIR / "history" / "used-assets.json"
# 9:16, so a phone held upright fills the screen. One file has one shape:
# turning the phone sideways letterboxes this video, the same way the old
# landscape file letterboxed portrait viewing.
OUTPUT_WIDTH = 2160
OUTPUT_HEIGHT = 3840
OUTPUT_FRAME_RATE = 30
TRANSITION_SECONDS = 0.8
PROGRESS_LINE_HEIGHT = 6
PROGRESS_LINE_OUTLINE = 2
# Smart search ranks every asset by similarity, so deep pages drift off-theme.
# ponytail: fixed depth cap; tune per theme if a prompt goes stale early.
MAX_SEARCH_PAGES = 10


class NotEnoughAssets(RuntimeError):
    pass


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


def search(prompt, limit, page=1):
    result = json_request(
        "/search/smart",
        method="POST",
        payload={"query": prompt, "page": page, "size": limit, "withExif": True},
    )
    if isinstance(result, dict):
        assets = result.get("assets", result)
        if isinstance(assets, dict):
            return assets.get("items", [])
        if isinstance(assets, list):
            return assets
    return []


def used_asset_ids():
    """Return every source asset previously selected by this worker.

    Manifests are included as a bootstrap source so the first scheduled run
    also avoids the successful manual render that predates the history file.
    """
    used = set()
    if SELECTION_HISTORY_PATH.exists():
        try:
            used.update(json.loads(SELECTION_HISTORY_PATH.read_text()).get("asset_ids", []))
        except json.JSONDecodeError as error:
            raise RuntimeError(f"invalid selection history: {SELECTION_HISTORY_PATH}") from error
    for manifest_path in (WORK_DIR / "manifests").glob("*.json"):
        try:
            manifest = json.loads(manifest_path.read_text())
            used.update(asset["id"] for asset in manifest.get("assets", []) if asset.get("id"))
        except json.JSONDecodeError as error:
            raise RuntimeError(f"invalid manifest: {manifest_path}") from error
    return used


def record_used_asset_ids(asset_ids):
    existing = used_asset_ids()
    existing.update(asset_ids)
    SELECTION_HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = SELECTION_HISTORY_PATH.with_suffix(".tmp")
    temporary_path.write_text(json.dumps({"schema": 1, "asset_ids": sorted(existing)}, indent=2) + "\n")
    temporary_path.replace(SELECTION_HISTORY_PATH)


def choose_assets(theme, excluded_ids):
    candidates = []
    seen = set()
    limit = theme["max_per_prompt"]
    for prompt in theme["prompts"]:
        # Page past assets used by earlier memories so the pool refills from
        # the next-best matches instead of shrinking with every run.
        found = 0
        for page in range(1, MAX_SEARCH_PAGES + 1):
            results = search(prompt, limit, page)
            for asset in results:
                asset_id = asset.get("id")
                if not asset_id or asset_id in seen or asset_id in excluded_ids or asset.get("type") != "IMAGE":
                    continue
                if asset.get("isArchived") or asset.get("isTrashed"):
                    continue
                seen.add(asset_id)
                candidates.append(asset)
                found += 1
            if found >= limit or len(results) < limit:
                break
    random.SystemRandom().shuffle(candidates)
    return candidates[: theme["asset_count"]]


def create_album(name, description, asset_ids):
    return json_request("/albums", method="POST", payload={
        "albumName": name,
        "description": description,
        "assetIds": asset_ids,
    })


def get_or_create_album(name, description):
    albums = json_request(f"/albums?name={urllib.parse.quote(name, safe='')}")
    for album in albums:
        if album.get("albumName") == name:
            return album
    return create_album(name, description, [])


def add_assets_to_album(album_id, asset_ids):
    json_request("/albums/assets", method="PUT", payload={
        "albumIds": [album_id],
        "assetIds": asset_ids,
    })


def tag_assets(tag_id, asset_ids):
    json_request(f"/tags/{tag_id}/assets", method="PUT", payload={"ids": asset_ids})


def generated_tag_names(manifest):
    created_year = manifest["created_at"][:4]
    return [
        MEMORY_ROOT_TAG,
        MEMORY_GENERATED_TAG,
        f"Memory: Theme: {manifest['title']}",
        f"Memory: Year: {created_year}",
    ]


def prepare_generated_tags(manifest):
    tag_names = generated_tag_names(manifest)
    tags = json_request("/tags", method="PUT", payload={"tags": tag_names})
    tag_ids = {tag["name"]: tag["id"] for tag in tags}
    missing = [name for name in tag_names if name not in tag_ids]
    if missing:
        raise RuntimeError(f"Immich did not return IDs for tags: {', '.join(missing)}")
    return tag_ids


def tag_generated_asset(asset_id, tag_ids):
    expected = set(tag_ids)
    # A just-uploaded asset can take several seconds to become writable and
    # visible to the tag relation endpoint. Keep retrying instead of silently
    # accepting a transiently successful API response.
    for _ in range(10):
        asset = json_request(f"/assets/{asset_id}")
        missing = expected - {tag.get("name") for tag in asset.get("tags", [])}
        if not missing:
            return
        for name in missing:
            tag_assets(tag_ids[name], [asset_id])
        time.sleep(1)
    asset = json_request(f"/assets/{asset_id}")
    missing = expected - {tag.get("name") for tag in asset.get("tags", [])}
    if missing:
        raise RuntimeError(f"Immich did not apply tags: {', '.join(sorted(missing))}")


def create_manifest(slug, theme):
    assets = choose_assets(theme, used_asset_ids())
    if len(assets) < 8:
        raise NotEnoughAssets(
            f"{theme['title']}: only found {len(assets)} unused usable images; "
            "the worker will not reuse a source asset from an earlier manifest"
        )
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    manifest = {
        "schema": 1,
        "theme": slug,
        "title": theme["title"],
        "created_at": timestamp,
        "seconds_per_asset": theme["seconds_per_asset"],
        "assets": [{"id": asset["id"], "createdAt": asset.get("fileCreatedAt", "")} for asset in assets],
    }
    manifest_dir = WORK_DIR / "manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"{slug}-{timestamp}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest_path


def image_suffix(data):
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return ".tiff"
    if data[4:8] == b"ftyp":
        return ".heic"
    return ".image"


def download_original(asset_id, destination_dir, index):
    data, _ = request(f"/assets/{asset_id}/original")
    destination = destination_dir / f"{index:03d}{image_suffix(data)}"
    destination.write_bytes(data)
    return destination


def display_size(source_path):
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height:stream_side_data=rotation:stream_tags=rotate",
        "-of", "json", str(source_path),
    ], text=True))
    stream = info["streams"][0]
    width = int(stream["width"])
    height = int(stream["height"])
    rotation = 0
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            rotation = int(round(float(side["rotation"])))
    tag = (stream.get("tags") or {}).get("rotate")
    if tag is not None:
        rotation = int(round(float(tag)))
    if abs(rotation) % 180 == 90:
        width, height = height, width
    return width, height


def normalize_source(source_path, frame_path):
    if source_path.suffix == ".heic":
        converted_path = source_path.with_suffix(".png")
        subprocess.run(["heif-convert", str(source_path), str(converted_path)], check=True)
        source_path = converted_path
    # Portrait stills are cropped to fill the tall frame. Landscape stills stay
    # whole, with a blurred copy behind them instead of black bars.
    source_width, source_height = display_size(source_path)
    if source_width <= source_height:
        subprocess.run([
            "ffmpeg", "-y", "-i", str(source_path), "-frames:v", "1",
            "-vf", (
                f"scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={OUTPUT_WIDTH}:{OUTPUT_HEIGHT},setsar=1"
            ),
            "-q:v", "2", str(frame_path),
        ], check=True)
    else:
        subprocess.run([
            "ffmpeg", "-y", "-i", str(source_path), "-frames:v", "1",
            "-filter_complex", (
                f"[0]scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={OUTPUT_WIDTH}:{OUTPUT_HEIGHT},gblur=sigma=28[bg];"
                f"[0]scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:force_original_aspect_ratio=decrease:flags=lanczos[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1"
            ),
            "-q:v", "2", str(frame_path),
        ], check=True)
    if source_path.suffix == ".png" and source_path.name.startswith("0"):
        source_path.unlink(missing_ok=True)


def validate_render_access(manifest):
    assets = manifest.get("assets", [])
    if not assets:
        raise RuntimeError("manifest has no assets")
    request(f"/assets/{assets[0]['id']}/original")


def pick_soundtrack():
    tracks = sorted(path for path in MUSIC_DIR.glob("*") if path.suffix.lower() in {".mp3", ".m4a", ".aac", ".wav", ".opus"})
    return random.SystemRandom().choice(tracks) if tracks else None


def multipart_upload(video_path):
    boundary = f"----immichmemories{uuid.uuid4().hex}"
    created = datetime.now(UTC).isoformat()
    fields = {
        "deviceAssetId": f"immich-memories-{uuid.uuid4()}",
        "deviceId": "immich-memories",
        "fileCreatedAt": created,
        "fileModifiedAt": created,
        "isFavorite": "false",
        "filename": video_path.name,
    }
    body = bytearray()
    for name, value in fields.items():
        body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"assetData\"; filename=\"{video_path.name}\"\r\nContent-Type: video/mp4\r\n\r\n".encode())
    body.extend(video_path.read_bytes())
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(
        f"{API_URL}/assets", data=bytes(body), method="POST",
        headers={"x-api-key": API_KEY, "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=300) as response:
        return json.loads(response.read())


def format_seconds(value):
    return f"{float(value):.3f}".rstrip("0").rstrip(".")


def crossfade_seconds(duration):
    return min(TRANSITION_SECONDS, float(duration) / 4)


def progress_line(label, color, alpha, width, height, frame_rate, length, duration, start):
    # drawbox cannot track playback time: in that filter, t is the stroke thickness.
    # start is how far into this photo the segment begins, so the line keeps moving through a dissolve.
    held = format_seconds(duration)
    begun = format_seconds(start)
    return (
        f"color=c={color}:s={width}x{height}:r={frame_rate}:d={format_seconds(length)},format=yuva420p,"
        f"geq=lum='p(X,Y)':cb='p(X,Y)':cr='p(X,Y)':"
        f"a='if(lte(X,W*min(T+{begun},{held})/{held}),{alpha},0)'[{label}]"
    )


def segment_filter(kind, length, duration, start, width, height, frame_rate, fade):
    # One short clip per step. A single graph of every photo buffers the whole
    # movie and the worker kills it.
    if kind == "fade":
        head = (
            f"[0]format=yuv420p,fps={frame_rate},setsar=1[a];"
            f"[1]format=yuv420p,fps={frame_rate},setsar=1[b];"
            f"[a][b]xfade=transition=fade:duration={format_seconds(fade)}:offset=0[slides]"
        )
    else:
        head = f"[0]format=yuv420p,fps={frame_rate},setsar=1[slides]"
    outline = PROGRESS_LINE_OUTLINE
    line = PROGRESS_LINE_HEIGHT
    shadow_height = line + outline * 2
    return ";".join([
        head,
        progress_line("shadow", "black", 180, width, shadow_height, frame_rate, length, duration, start),
        progress_line("bar", "white", 255, width, line, frame_rate, length, duration, start),
        f"[slides][shadow]overlay=x=0:y={height - shadow_height}:eof_action=pass[shaded]",
        f"[shaded][bar]overlay=x=0:y={height - shadow_height + outline}:eof_action=pass,format=yuv420p[vout]",
    ])


def encode_segment(command, output, length, frame_rate):
    command.extend([
        "-map", "[vout]",
        "-r", str(frame_rate),
        "-c:v", "libx264",
        "-threads", FFMPEG_THREADS,
        "-preset", "slow",
        "-crf", "17",
        "-pix_fmt", "yuv420p",
        "-t", format_seconds(length),
        str(output),
    ])
    subprocess.run(command, check=True)


def render_slideshow(image_paths, video_path, duration, soundtrack, *, width=OUTPUT_WIDTH, height=OUTPUT_HEIGHT, frame_rate=OUTPUT_FRAME_RATE):
    count = len(image_paths)
    if count == 0:
        raise RuntimeError("slideshow has no frames")
    duration = float(duration)
    fade = crossfade_seconds(duration) if count > 1 else 0
    video_path = Path(video_path)
    with tempfile.TemporaryDirectory(prefix="immich-memories-segments-", dir=video_path.parent) as segment_dir_name:
        segment_dir = Path(segment_dir_name)
        segments = []
        for index, path in enumerate(image_paths):
            has_next = fade > 0 and index < count - 1
            hold = duration - fade if has_next else duration
            hold_path = segment_dir / f"{index:03d}-hold.mp4"
            encode_segment([
                "ffmpeg", "-y", "-loop", "1", "-t", format_seconds(hold + 0.2), "-i", str(path),
                "-filter_complex", segment_filter("hold", hold, duration, 0, width, height, frame_rate, fade),
            ], hold_path, hold, frame_rate)
            segments.append(hold_path)
            if not has_next:
                continue
            fade_path = segment_dir / f"{index:03d}-fade.mp4"
            encode_segment([
                "ffmpeg", "-y",
                "-loop", "1", "-t", format_seconds(fade + 0.2), "-i", str(path),
                "-loop", "1", "-t", format_seconds(fade + 0.2), "-i", str(image_paths[index + 1]),
                "-filter_complex", segment_filter("fade", fade, duration, hold, width, height, frame_rate, fade),
            ], fade_path, fade, frame_rate)
            segments.append(fade_path)
        concat_list = segment_dir / "segments.txt"
        concat_list.write_text("".join(f"file '{path.as_posix()}'\n" for path in segments))
        silent_path = video_path if not soundtrack else segment_dir / "silent.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c", "copy", "-movflags", "+faststart", str(silent_path),
        ], check=True)
        if soundtrack:
            subprocess.run([
                "ffmpeg", "-y", "-i", str(silent_path), "-stream_loop", "-1", "-i", str(soundtrack),
                "-map", "0:v", "-map", "1:a", "-shortest",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                str(video_path),
            ], check=True)


def render(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text())
    validate_render_access(manifest)
    tag_ids = prepare_generated_tags(manifest)
    output_dir = WORK_DIR / "renders" / manifest["theme"] / manifest["created_at"]
    output_dir.mkdir(parents=True, exist_ok=True)
    video_path = output_dir / f"{manifest['theme']}-{manifest['created_at']}.mp4"
    with tempfile.TemporaryDirectory(prefix="immich-memories-", dir=output_dir) as source_dir_name:
        source_dir = Path(source_dir_name)
        originals_dir = source_dir / "originals"
        frames_dir = source_dir / "frames"
        originals_dir.mkdir()
        frames_dir.mkdir()
        image_paths = []
        for index, asset in enumerate(manifest["assets"], start=1):
            original_path = download_original(asset["id"], originals_dir, index)
            frame_path = frames_dir / f"{index:03d}.jpg"
            normalize_source(original_path, frame_path)
            original_path.unlink(missing_ok=True)
            image_paths.append(frame_path)
        soundtrack = pick_soundtrack()
        render_slideshow(
            image_paths,
            video_path,
            manifest["seconds_per_asset"],
            soundtrack,
        )
    uploaded = multipart_upload(video_path)
    tag_generated_asset(uploaded["id"], tag_ids)
    generated_album = get_or_create_album(
        MEMORY_GENERATED_ALBUM,
        "All videos rendered by immich-memories. Filter the Memory: Generated tag to review or prune "
        "the assets themselves; deleting this album only removes the grouping.",
    )
    add_assets_to_album(generated_album["id"], [uploaded["id"]])
    record_used_asset_ids(asset["id"] for asset in manifest["assets"])
    print(json.dumps({
        "video": str(video_path),
        "assetId": uploaded["id"],
        "generatedAlbumId": generated_album["id"],
        "tags": list(tag_ids),
        "soundtrack": soundtrack.name if soundtrack else None,
    }))


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    preview = subparsers.add_parser("preview")
    preview.add_argument("theme", nargs="?")
    preview.add_argument("--all", action="store_true")
    generate = subparsers.add_parser("generate")
    generate.add_argument("theme", nargs="?")
    generate.add_argument("--all", action="store_true")
    generate.add_argument("--random", action="store_true", help="render one randomly selected theme")
    render_command = subparsers.add_parser("render")
    render_command.add_argument("manifest")
    args = parser.parse_args()
    themes = json.loads(THEMES_PATH.read_text())
    if args.command == "preview":
        selected = themes.keys() if args.all else [args.theme]
        if not args.all and args.theme not in themes:
            parser.error(f"unknown theme: {args.theme}")
        for slug in selected:
            manifest_path = create_manifest(slug, themes[slug])
            print(json.dumps({"theme": slug, "manifest": str(manifest_path)}))
    elif args.command == "generate":
        if sum((bool(args.theme), args.all, args.random)) != 1:
            parser.error("generate requires exactly one of a theme, --all, or --random")
        if args.random:
            slugs = list(themes)
            random.SystemRandom().shuffle(slugs)
            for slug in slugs:
                try:
                    manifest_path = create_manifest(slug, themes[slug])
                except NotEnoughAssets as error:
                    print(f"immich-memories: {error}; trying another theme", file=sys.stderr)
                    continue
                render(manifest_path)
                return
            raise NotEnoughAssets("no theme has enough unused images")
        elif args.all:
            selected = themes.keys()
        else:
            selected = [args.theme]
        if not args.all and not args.random and args.theme not in themes:
            parser.error(f"unknown theme: {args.theme}")
        for slug in selected:
            render(create_manifest(slug, themes[slug]))
    else:
        render(args.manifest)


if __name__ == "__main__":
    main()
