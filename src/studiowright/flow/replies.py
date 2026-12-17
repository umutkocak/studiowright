"""Read Flow's own RPC replies, which StudioWright observes but never sends or alters.

Replies are matched by shape, never by position alone, and every lookup tolerates
missing pieces: Flow's payloads change without notice.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

IMAGE_URL_PREFIX = "https://flow-content.google/image/"
VIDEO_URL_PREFIX = "https://flow-content.google/video/"
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_URL_UUID = re.compile(r"/(?:image|video)/([0-9a-f-]{36})")
#: Since December 2026 records name their file by a serving token instead of a signed URL.
_SERVED = re.compile(r"^https://(?:lh3\.googleusercontent|flow\.google)\.com/asb/[^=?]+")

#: Video record status codes seen on the wire.
STATUS_QUEUED = 6
STATUS_RUNNING = 2
STATUS_DONE = 3


def is_uuid(value: Any) -> bool:
    return isinstance(value, str) and bool(_UUID.match(value))


def walk(value: Any) -> Iterator[Any]:
    """Every node of a nested list payload, depth first."""
    yield value
    if isinstance(value, list):
        for item in value:
            yield from walk(item)


def strings(value: Any) -> list[str]:
    return [node for node in walk(value) if isinstance(node, str)]


def url_media_id(url: str) -> str | None:
    match = _URL_UUID.search(url)
    return match.group(1) if match else None


@dataclass(frozen=True)
class ImageResult:
    media_id: str
    url: str
    width: int | None = None
    height: int | None = None
    workflow_id: str | None = None
    #: Taken from the project's media list because Flow's own reply could not be read.
    recovered: bool = False
    #: ``url`` serves Flow's re-encoded copy; the original's URL could not be had.
    reencoded: bool = False
    #: The original file's size, where Flow's record says.
    size_bytes: int | None = None


def account_credits(payload: Any) -> int | None:
    """The balance in an ``nzlxg`` reply, ``[<balance>, …]``; None for any other shape."""
    if (
        isinstance(payload, list)
        and payload
        and isinstance(payload[0], int | float)
        and not isinstance(payload[0], bool)
    ):
        return int(payload[0])
    return None


def served_url(url: str, kind: str) -> str | None:
    """A full-size URL for a serving token (``…/asb/<token>``), None for any other URL.

    What it serves is a copy Flow encodes on the fly, smaller than the original (a 2.7 MB
    JPEG came as 0.7 MB), so it is only the way out when the original's URL is missing.
    """
    match = _SERVED.match(url)
    if match is None:
        return None
    return match.group(0) + ("=mm,22,18" if kind == "video" else "=s0")


def workflow_ids(payload: Any) -> dict[str, str]:
    """Media id → workflow id (the id of its edit view), from image tuples
    ``[media_id, null, workflow_id, …]`` and records ``[media_id, project_id, workflow_id, …]``."""
    found: dict[str, str] = {}
    for node in walk(payload):
        if (
            isinstance(node, list)
            and len(node) >= 3
            and is_uuid(node[0])
            and is_uuid(node[2])
            and (node[1] is None or is_uuid(node[1]))
        ):
            found.setdefault(node[0], node[2])
    return found


def image_results(payload: Any) -> list[ImageResult]:
    """Generated images in an ``ogiZ0b`` reply: id, signed URL and size."""
    # An image tuple holds a details list with the signed URL and, later in the same
    # tuple, a bare [width, height] pair.
    sizes: dict[str, tuple[int, int]] = {}
    for node in walk(payload):
        if not isinstance(node, list):
            continue
        pairs = [
            child
            for child in node
            if isinstance(child, list)
            and len(child) == 2
            and all(isinstance(n, int) for n in child)
        ]
        if not pairs:
            continue
        for child in node:
            if not isinstance(child, list):
                continue
            for url in (s for s in child if isinstance(s, str)):
                media_id = url_media_id(url) if url.startswith(IMAGE_URL_PREFIX) else None
                if media_id:
                    sizes[media_id] = (pairs[-1][0], pairs[-1][1])
    workflows = workflow_ids(payload)
    results: dict[str, ImageResult] = {}
    for url in strings(payload):
        if url.startswith(IMAGE_URL_PREFIX):
            media_id = url_media_id(url)
            if media_id and media_id not in results:
                width, height = sizes.get(media_id, (None, None))
                results[media_id] = ImageResult(
                    media_id, url, width, height, workflows.get(media_id)
                )
    return list(results.values())


@dataclass(frozen=True)
class UploadResult:
    media_id: str
    name: str | None


def upload_result(payload: Any) -> UploadResult:
    """The new asset in a ``maseQ`` reply: its media id comes first."""
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], list):
        raise ValueError("unexpected maseQ reply shape")
    media_id = payload[0][0]
    if not is_uuid(media_id):
        raise ValueError("maseQ reply carries no media id")
    name = None
    with contextlib.suppress(IndexError, TypeError):
        name = payload[1][3][0]
    return UploadResult(media_id, name if isinstance(name, str) else None)


@dataclass(frozen=True)
class MediaRecord:
    """One image or clip, from the moment Flow accepts it."""

    media_id: str
    workflow_id: str
    status: int | None
    #: Seconds since the epoch.
    created: float | None = None
    #: A URL in the record itself: signed (until December 2026) or a serving token's.
    url: str | None = None
    width: int | None = None
    height: int | None = None
    #: The original file's size.
    size_bytes: int | None = None
    #: Flow's own words for a failure.
    error: str | None = None


def media_records(payload: Any, project_id: str | None = None) -> list[MediaRecord]:
    """Records ``[media_id, project_id, workflow_id, …, DETAILS, IMAGE, VIDEO]`` in submit,
    poll or result replies.

    ``media_id`` is the id the grid and signed URLs use; ``workflow_id`` is the id of the
    edit route (measured 2026-10-10). Clips always came this way; images do since December
    2026, when their single held reply (``ogiZ0b``) became a submit and polls.
    """
    found: dict[str, MediaRecord] = {}
    for node in walk(payload):
        if not (
            isinstance(node, list)
            and len(node) >= 6
            and is_uuid(node[0])
            and is_uuid(node[1])
            and is_uuid(node[2])
        ):
            continue
        if project_id and node[1] != project_id:
            continue
        status = created = None
        details = node[5] if isinstance(node[5], list) else []
        if details:
            created = _stamp(details[0])
        if len(details) > 8 and isinstance(details[8], list) and details[8]:
            status = details[8][0] if isinstance(details[8][0], int) else None
        error = None
        if status is not None and len(details[8]) > 1 and isinstance(details[8][1], list):
            error = next((t for t in strings(details[8][1]) if t.strip()), None)
        size = details[13] if len(details) > 13 and type(details[13]) is int else None
        clip = len(node) > 7 and isinstance(node[7], list)
        prefix = VIDEO_URL_PREFIX if clip else IMAGE_URL_PREFIX
        urls = [text for text in strings(node) if text.startswith(prefix)] or [
            text for text in strings(node) if _SERVED.match(text)
        ]
        width = height = None
        block = node[6] if len(node) > 6 and isinstance(node[6], list) else []
        for pair in block:
            if isinstance(pair, list) and len(pair) == 2 and all(type(n) is int for n in pair):
                width, height = pair
        found[node[0]] = MediaRecord(
            node[0],
            node[2],
            status,
            created,
            urls[0] if urls else None,
            width,
            height,
            size or None,
            error,
        )
    return list(found.values())


def media_urls(payload: Any) -> dict[str, dict[str, str]]:
    """Every signed URL in a reply, keyed by media id: ``{"video": url, "image": url}``."""
    urls: dict[str, dict[str, str]] = {}
    for text in strings(payload):
        for prefix, kind in ((VIDEO_URL_PREFIX, "video"), (IMAGE_URL_PREFIX, "image")):
            if text.startswith(prefix):
                media_id = url_media_id(text)
                if media_id:
                    urls.setdefault(media_id, {}).setdefault(kind, text)
    return urls


@dataclass(frozen=True)
class MediaItem:
    media_id: str
    #: "image", "video" or "upload".
    kind: str
    title: str | None
    #: Seconds since the epoch, as Flow stamped it; None when only the grid was read.
    created: float | None = None


def _stamp(value: Any) -> float | None:
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(n, int) and not isinstance(n, bool) for n in value)
    ):
        return value[0] + value[1] / 1e9
    return None


def project_media(payload: Any, project_id: str) -> list[MediaItem]:
    """A project's media, newest first, from the list its page loads (``Zzl0ze``).

    Workflow records ``[workflow_id, null, null, [title, [s, ns], null, null, media_id,
    generation_id, …], project_id]`` name each medium; uploads have no generation id. Media
    records ``[media_id, project_id, workflow_id, null, null, details, image, video]`` tell
    clips (a video block) from images (measured 2026-10-25). Records of other projects in the
    same reply are skipped.
    """
    clips: set[str] = set()
    for node in walk(payload):
        if (
            isinstance(node, list)
            and len(node) > 7
            and is_uuid(node[0])
            and node[1] == project_id
            and is_uuid(node[2])
            and isinstance(node[7], list)
        ):
            clips.add(node[0])
    items: dict[str, MediaItem] = {}
    for node in walk(payload):
        if not (
            isinstance(node, list)
            and len(node) >= 5
            and is_uuid(node[0])
            and node[4] == project_id
            and isinstance(node[3], list)
            and len(node[3]) >= 6
            and is_uuid(node[3][4])
        ):
            continue
        info = node[3]
        media_id = info[4]
        kind = "upload" if info[5] is None else "video" if media_id in clips else "image"
        title = info[0] if isinstance(info[0], str) else None
        items.setdefault(media_id, MediaItem(media_id, kind, title, _stamp(info[1])))
    return sorted(items.values(), key=lambda item: item.created or 0.0, reverse=True)


def new_media(
    before: set[str],
    listed: Sequence[MediaItem],
    since: float | None,
    count: int,
    kind: str = "image",
) -> list[MediaItem]:
    """The newest ``count`` media of ``kind`` that were not on the grid before a job.

    ``listed`` is newest first. The grid shows only the tiles near the top, so a medium
    missing from ``before`` is not new by itself; when the list carries creation times, it
    must also be created after ``since``.
    """
    fresh = [
        item
        for item in listed
        if item.media_id not in before
        and item.kind == kind
        and (since is None or item.created is None or item.created >= since)
    ]
    return fresh[:count]
