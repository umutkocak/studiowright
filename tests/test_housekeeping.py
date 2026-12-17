from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from studiowright import housekeeping as h
from studiowright import paths
from studiowright.store import Store


def write(path: Path, age_s: float, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    then = time.time() - age_s
    os.utime(path, (then, then))
    return path


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path))
    return tmp_path


def test_the_daily_sweep_removes_only_old_leftovers(home: Path) -> None:
    old_copy = write(home / "staging" / "p" / "sw-1.jpg", 2 * h.DAY)
    new_copy = write(home / "staging" / "p" / "sw-2.jpg", 60)
    old_shot = write(home / "incidents" / "a.png", 20 * h.DAY)
    shots = [write(home / "incidents" / f"{n}.png", n) for n in range(h.INCIDENTS_KEEP + 3)]
    cookies = write(home / "profiles" / "p" / "Default" / "Network" / "Cookies", 99 * h.DAY)
    store = Store()
    assert h.sweep_daily(store)
    assert not old_copy.exists() and not old_shot.exists()
    assert new_copy.exists() and cookies.exists()
    assert sum(s.exists() for s in shots) == h.INCIDENTS_KEEP
    assert not h.sweep_daily(store)  # once a day


def test_chrome_caches_go_but_the_sign_in_stays(home: Path, monkeypatch) -> None:
    profile = home / "profiles" / "p"
    cache = write(profile / "Default" / "Cache" / "data_0", 0, 1000)
    models = write(profile / "optimization_guide_model_store" / "m", 0, 500)
    kept = [
        write(profile / "Default" / name, 0)
        for name in ("Network/Cookies", "Preferences", "IndexedDB/x", "Login Data")
    ]
    monkeypatch.setattr(h.chrome, "endpoint_version", lambda *_: {"running": "yes"})
    running = next(iter(h.chrome_caches()))
    assert running.size == 1500 and not running.files and "sw stop" in running.note
    monkeypatch.setattr(h.chrome, "endpoint_version", lambda *_: None)
    h.remove(next(iter(h.chrome_caches())))
    assert not cache.exists() and not models.exists()
    assert all(path.exists() for path in kept)
