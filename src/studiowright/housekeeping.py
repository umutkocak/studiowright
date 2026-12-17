"""Keep the data directory small.

Jobs leave three kinds of leftovers: copies of references made for uploading, screenshots of
failed jobs, and what Chrome caches per profile. The first two are swept once a day as jobs
run. Chrome's caches are capped while it runs and emptied by ``sw clean``. Sign-ins, the job
history and your generated files are never touched.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from studiowright import chrome, paths
from studiowright.store import Store

DAY = 86_400
#: An upload's copy is deleted right after the upload; this catches those of killed jobs.
STAGING_KEEP_S = DAY
INCIDENTS_KEEP_S = 14 * DAY
INCIDENTS_KEEP = 40
SWEPT = "housekeeping.swept_at"

#: What Chrome rebuilds by itself, relative to the profile. Cookies, sign-in, site storage and
#: preferences are not in this list.
CHROME_CACHES = (
    "Default/Cache",
    "Default/Code Cache",
    "Default/GPUCache",
    "Default/DawnGraphiteCache",
    "Default/DawnWebGPUCache",
    "Default/Service Worker/CacheStorage",
    "Default/Service Worker/ScriptCache",
    "GrShaderCache",
    "GraphiteDawnCache",
    "GPUPersistentCache",
    "ShaderCache",
    "component_crx_cache",
    "extensions_crx_cache",
    "optimization_guide_model_store",
    "OnDeviceHeadSuggestModel",
    "WasmTtsEngine",
    "Crashpad/reports",
)


@dataclass(frozen=True)
class Leftover:
    what: str
    size: int
    files: tuple[Path, ...]
    note: str = ""


def size_of(path: Path) -> int:
    try:
        if path.is_file():
            return path.stat().st_size
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    except OSError:
        return 0


def _old_files(folder: Path, keep_s: float, keep: int, now: float) -> list[Path]:
    """Files older than ``keep_s``, and the oldest ones beyond the newest ``keep``."""
    if not folder.is_dir():
        return []
    dated = sorted(((f.stat().st_mtime, f) for f in folder.rglob("*") if f.is_file()), reverse=True)
    return [f for index, (at, f) in enumerate(dated) if index >= keep or now - at > keep_s]


def leftovers(now: float | None = None) -> Iterator[Leftover]:
    """What a daily sweep removes."""
    now = time.time() if now is None else now
    for what, folder, keep_s, keep in (
        ("copies of uploaded references", paths.staging_dir(), STAGING_KEEP_S, 10**9),
        ("old failure screenshots", paths.incidents_dir(), INCIDENTS_KEEP_S, INCIDENTS_KEEP),
        ("old wire captures", paths.captures_dir(), INCIDENTS_KEEP_S, 10**9),
    ):
        files = tuple(_old_files(folder, keep_s, keep, now))
        yield Leftover(what, sum(size_of(f) for f in files), files)


def chrome_caches() -> Iterator[Leftover]:
    """Each profile's Chrome caches; those of a running Chrome are only listed."""
    root = paths.home() / "profiles"
    for profile in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else ():
        found = tuple(profile / name for name in CHROME_CACHES if (profile / name).is_dir())
        running = chrome.endpoint_version(chrome.debug_port(profile.name), 0.3) is not None
        yield Leftover(
            f"Chrome caches of profile {profile.name}",
            sum(size_of(f) for f in found),
            () if running else found,
            "in use; run `sw stop` first" if running else "",
        )


def remove(leftover: Leftover) -> None:
    for path in leftover.files:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


def sweep_daily(store: Store, now: float | None = None) -> bool:
    """Remove old leftovers at most once a day; True when it ran."""
    now = time.time() if now is None else now
    if now - float(store.get_setting(SWEPT) or 0) < DAY:
        return False
    store.set_setting(SWEPT, str(now))
    for leftover in leftovers(now):
        remove(leftover)
    return True
