#!/usr/bin/env python3
"""Move the motion videos of Live Photos to the Immich trash and keep the still images.

The image's livePhotoVideoId link is the only thing that marks a video as a Live
Photo motion video. File names are not used: IMG_#### names repeat across years.
"""

import argparse
import sys
from datetime import UTC, datetime, timedelta

from immich import json_request, request

BATCH_SIZE = 100
# The motion video of a Live Photo can upload before its still image. Until the
# image arrives and Immich links the pair, the video looks like an orphan.
ORPHAN_MIN_AGE_HOURS = 24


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


def split_recent(orphans, now):
    """Return (old, recent): recent orphans were uploaded less than ORPHAN_MIN_AGE_HOURS ago."""
    old, recent = [], []
    for video in orphans:
        if now - datetime.fromisoformat(video["createdAt"]) < timedelta(hours=ORPHAN_MIN_AGE_HOURS):
            recent.append(video)
        else:
            old.append(video)
    return old, recent


def resolve_missing(video_ids):
    """Split linked videos that the search does not return into (trashed, unknown)."""
    trashed, unknown = set(), set()
    for video_id in video_ids:
        if json_request(f"/assets/{video_id}").get("isTrashed"):
            trashed.add(video_id)
        else:
            unknown.add(video_id)
    return trashed, unknown


# trash() and unlink() ignore the response: DELETE /assets returns 204 with no body.
def trash(video_ids):
    request("/assets", method="DELETE", payload={"ids": video_ids, "force": False})


def unlink(image_id):
    request(f"/assets/{image_id}", method="PUT", payload={"livePhotoVideoId": None})


def prune(links, trashed, unknown, batch_size=BATCH_SIZE):
    """Trash each batch of videos, then unlink their images.

    The link changes last, so a run that stops leaves images that still link to
    their video. The next run finds them again and finishes the work.
    """
    video_ids = [video_id for video_id in links if video_id not in unknown]
    for start in range(0, len(video_ids), batch_size):
        batch = video_ids[start:start + batch_size]
        to_trash = [video_id for video_id in batch if video_id not in trashed]
        if to_trash:
            trash(to_trash)
        for video_id in batch:
            for image in links[video_id]:
                unlink(image["id"])
        print(f"  {start + len(batch)}/{len(video_ids)} done")


def trash_orphans(orphans, batch_size=BATCH_SIZE):
    for start in range(0, len(orphans), batch_size):
        trash([video["id"] for video in orphans[start:start + batch_size]])


def print_recent(recent):
    print(f"\nRecent orphans, uploaded less than {ORPHAN_MIN_AGE_HOURS} hours ago, skipped ({len(recent)}):")
    for video in recent:
        print(f"  {video['originalFileName']}  uploaded {video['createdAt']}  {video['id']}")


def print_report(links, orphans, recent, videos_by_id, trashed, unknown):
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
    if recent:
        print_recent(recent)
    print(f"\n{len(links) - len(trashed) - len(unknown)} to trash, {len(trashed)} in trash (unlink only), "
          f"{len(unknown)} not found (skipped), {len(orphans)} orphans, {len(recent)} recent orphans (skipped)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list the videos and change nothing")
    parser.add_argument("--include-orphans", action="store_true", help="also trash hidden videos that no image links to")
    args = parser.parse_args(argv)

    videos = fetch_assets("VIDEO")
    links, orphans = classify(fetch_assets("IMAGE"), videos)
    orphans, recent = split_recent(orphans, datetime.now(UTC))
    videos_by_id = {video["id"]: video for video in videos}
    trashed, unknown = resolve_missing([video_id for video_id in links if video_id not in videos_by_id])
    print_report(links, orphans, recent, videos_by_id, trashed, unknown)
    if args.dry_run:
        return 0

    count = len(links) - len(trashed) - len(unknown) + (len(orphans) if args.include_orphans else 0)
    if input(f"\nType yes to move {count} videos to the Immich trash: ").strip() != "yes":
        print("aborted")
        return 1
    prune(links, trashed, unknown)
    if args.include_orphans:
        trash_orphans(orphans)
        if recent:
            print_recent(recent)
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
