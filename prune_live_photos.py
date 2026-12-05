#!/usr/bin/env python3
"""Move the motion videos of Live Photos to the Immich trash and keep the still images.

The image's livePhotoVideoId link is the only thing that marks a video as a Live
Photo motion video. File names are not used: IMG_#### names repeat across years.
"""

import argparse
import sys

from immich import json_request


def fetch_assets(asset_type):
    assets, page = [], 1
    while page:
        result = json_request("/search/metadata", method="POST", payload={"type": asset_type, "size": 1000, "page": page})["assets"]
        assets.extend(result["items"])
        page = int(result["nextPage"]) if result.get("nextPage") else None
    return assets


def classify(images, videos):
    """Return (links, orphans): video id -> images that link to it, and hidden videos no image links to."""
    links = {}
    for image in images:
        if image.get("livePhotoVideoId"):
            links.setdefault(image["livePhotoVideoId"], []).append(image)
    orphans = [video for video in videos if video["visibility"] == "hidden" and video["id"] not in links]
    return links, orphans


def resolve_missing(video_ids):
    """Split linked videos that the search does not return into (trashed, unknown)."""
    trashed, unknown = set(), set()
    for video_id in video_ids:
        if json_request(f"/assets/{video_id}").get("isTrashed"):
            trashed.add(video_id)
        else:
            unknown.add(video_id)
    return trashed, unknown


def print_report(links, orphans, videos_by_id, trashed, unknown):
    print(f"Linked motion videos ({len(links)}):")
    for video_id, images in links.items():
        video = videos_by_id.get(video_id)
        name = video["originalFileName"] if video else video_id
        note = ""
        if video_id in trashed:
            note = " [in trash, unlink only]"
        elif video_id in unknown:
            note = " [not found, skipped]"
        print(f"  {name}{note} <- {', '.join(image['originalFileName'] for image in images)}")
    print(f"\nOrphan hidden videos, no image links to them ({len(orphans)}):")
    for video in orphans:
        print(f"  {video['originalFileName']}  {video.get('localDateTime', '')}  {video['id']}")
    print(f"\n{len(links) - len(trashed) - len(unknown)} to trash, {len(trashed)} in trash (unlink only), "
          f"{len(unknown)} not found (skipped), {len(orphans)} orphans")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list the videos and change nothing")
    parser.add_argument("--include-orphans", action="store_true", help="also trash hidden videos that no image links to")
    args = parser.parse_args(argv)

    videos = fetch_assets("VIDEO")
    links, orphans = classify(fetch_assets("IMAGE"), videos)
    videos_by_id = {video["id"]: video for video in videos}
    trashed, unknown = resolve_missing([video_id for video_id in links if video_id not in videos_by_id])
    print_report(links, orphans, videos_by_id, trashed, unknown)
    if args.dry_run:
        return 0
    print("real run not implemented", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
