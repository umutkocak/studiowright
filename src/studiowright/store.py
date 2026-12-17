"""StudioWright's local state in one SQLite file: projects, assets, jobs and pacing.

Every CLI call and MCP tool opens the same file, so writes use short transactions and a
busy timeout instead of a long-lived connection.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from studiowright import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, profile TEXT NOT NULL, title TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS assets (
    project_id TEXT NOT NULL, media_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT,
    sha256 TEXT, source TEXT, created REAL NOT NULL,
    PRIMARY KEY (project_id, media_id)
);
CREATE INDEX IF NOT EXISTS assets_by_hash ON assets (project_id, sha256);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, profile TEXT NOT NULL, project_id TEXT,
    params TEXT NOT NULL, status TEXT NOT NULL, result TEXT, error TEXT,
    created REAL NOT NULL, started REAL, finished REAL
);
CREATE TABLE IF NOT EXISTS pacing (
    profile TEXT PRIMARY KEY, next_free REAL NOT NULL DEFAULT 0,
    cooldown_until REAL NOT NULL DEFAULT 0, refusals INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0, last_refusal REAL NOT NULL DEFAULT 0,
    last_submit REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


#: Columns added in v0.4.0, for databases made before it.
ADDED_PACING_COLUMNS = {"streak": "INTEGER", "last_refusal": "REAL", "last_submit": "REAL"}


@dataclass(frozen=True)
class Asset:
    project_id: str
    media_id: str
    kind: str
    name: str | None
    sha256: str | None
    #: "generated", or the local path an upload came from.
    source: str | None = None


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (paths.home() / "studiowright.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
            known = {row["name"] for row in db.execute("PRAGMA table_info(pacing)")}
            for column, kind in ADDED_PACING_COLUMNS.items():
                if column not in known:
                    # Two processes can start at once; the second finds the column there.
                    with contextlib.suppress(sqlite3.OperationalError):
                        db.execute(
                            f"ALTER TABLE pacing ADD COLUMN {column} {kind} NOT NULL DEFAULT 0"
                        )

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """An immediate (write-locked) transaction, so read-modify-write is atomic."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def compact(self) -> None:
        """Give the space of deleted rows back to the disk."""
        with self.connect() as db:
            db.execute("VACUUM")

    # --- settings ---------------------------------------------------------------------
    def get_setting(self, key: str) -> str | None:
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    # --- profiles ---------------------------------------------------------------------
    @staticmethod
    def _profile_settings(db: sqlite3.Connection, profile: str) -> list[str]:
        # Per-profile settings end in ".<profile>"; profile names contain no dots.
        keys = [row["key"] for row in db.execute("SELECT key FROM settings")]
        return [key for key in keys if key.rsplit(".", 1)[-1] == profile]

    def forget_profile(self, profile: str) -> None:
        """Remove everything recorded for a profile: projects, their assets, jobs, pacing."""
        with self.transaction() as db:
            db.execute(
                "DELETE FROM assets WHERE project_id IN "
                "(SELECT id FROM projects WHERE profile = ?)",
                (profile,),
            )
            db.execute("DELETE FROM projects WHERE profile = ?", (profile,))
            db.execute("DELETE FROM jobs WHERE profile = ?", (profile,))
            # Music and upscales pace as "<profile>:music" and "<profile>:upscale".
            db.execute(
                "DELETE FROM pacing WHERE profile = ? OR substr(profile, 1, ?) = ?",
                (profile, len(profile) + 1, profile + ":"),
            )
            for key in self._profile_settings(db, profile):
                db.execute("DELETE FROM settings WHERE key = ?", (key,))

    def rename_profile(self, old: str, new: str) -> None:
        with self.transaction() as db:
            db.execute("UPDATE projects SET profile = ? WHERE profile = ?", (new, old))
            db.execute("UPDATE jobs SET profile = ? WHERE profile = ?", (new, old))
            db.execute(
                "UPDATE pacing SET profile = ? || substr(profile, ?) "
                "WHERE profile = ? OR substr(profile, 1, ?) = ?",
                (new, len(old) + 1, old, len(old) + 1, old + ":"),
            )
            for key in self._profile_settings(db, old):
                db.execute(
                    "UPDATE settings SET key = ? WHERE key = ?",
                    (key[: -len(old)] + new, key),
                )

    # --- projects ---------------------------------------------------------------------
    def add_project(self, project_id: str, profile: str, title: str | None) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO projects (id, profile, title, created) VALUES (?, ?, ?, ?)",
                (project_id, profile, title, time.time()),
            )

    def projects(self, profile: str) -> list[sqlite3.Row]:
        with self.connect() as db:
            return db.execute(
                "SELECT * FROM projects WHERE profile = ? ORDER BY created DESC", (profile,)
            ).fetchall()

    # --- assets -----------------------------------------------------------------------
    def add_asset(
        self,
        project_id: str,
        media_id: str,
        kind: str,
        name: str | None = None,
        sha256: str | None = None,
        source: str | None = None,
    ) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO assets (project_id, media_id, kind, name, sha256, source, created) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (project_id, media_id) DO UPDATE SET "
                "name = COALESCE(excluded.name, name), sha256 = COALESCE(excluded.sha256, sha256)",
                (project_id, media_id, kind, name, sha256, source, time.time()),
            )

    def asset_by_hash(self, project_id: str, sha256: str) -> Asset | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM assets WHERE project_id = ? AND sha256 = ? ORDER BY created DESC",
                (project_id, sha256),
            ).fetchone()
        return _asset(row) if row else None

    def grid_position(self, project_id: str, media_id: str) -> float | None:
        """Share of this project's known media newer than ``media_id`` (Flow's grid lists
        newest first), or None when the medium is unknown."""
        with self.connect() as db:
            row = db.execute(
                "SELECT created FROM assets WHERE project_id = ? AND media_id = ?",
                (project_id, media_id),
            ).fetchone()
            if row is None:
                return None
            newer, total = db.execute(
                "SELECT SUM(created > ?), COUNT(*) FROM assets WHERE project_id = ?",
                (row[0], project_id),
            ).fetchone()
        return (newer or 0) / total if total else None

    def assets_by_prefix(self, project_id: str, prefix: str) -> list[str]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT media_id FROM assets WHERE project_id = ? AND media_id LIKE ?",
                (project_id, prefix + "%"),
            ).fetchall()
        return [row[0] for row in rows]

    def asset(self, project_id: str, media_id: str) -> Asset | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM assets WHERE project_id = ? AND media_id = ?",
                (project_id, media_id),
            ).fetchone()
        return _asset(row) if row else None

    def forget_asset(self, project_id: str, media_id: str) -> None:
        with self.connect() as db:
            db.execute(
                "DELETE FROM assets WHERE project_id = ? AND media_id = ?", (project_id, media_id)
            )

    # --- jobs -------------------------------------------------------------------------
    def create_job(
        self, kind: str, profile: str, project_id: str | None, params: dict[str, Any]
    ) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self.connect() as db:
            db.execute(
                "INSERT INTO jobs (id, kind, profile, project_id, params, status, created) "
                "VALUES (?, ?, ?, ?, ?, 'queued', ?)",
                (job_id, kind, profile, project_id, json.dumps(params), time.time()),
            )
        return job_id

    def update_job(self, job_id: str, **fields: Any) -> None:
        for key in ("result", "params"):
            if key in fields and not isinstance(fields[key], str):
                fields[key] = json.dumps(fields[key])
        columns = ", ".join(f"{name} = ?" for name in fields)
        with self.connect() as db:
            db.execute(f"UPDATE jobs SET {columns} WHERE id = ?", (*fields.values(), job_id))

    def mark_interrupted(self, profile: str, *, music: bool) -> int:
        """Close the books on jobs whose process died. Flow and Flow Music run side by side
        under locks of their own, so each side only speaks for its own jobs."""
        with self.connect() as db:
            cursor = db.execute(
                "UPDATE jobs SET status = 'interrupted', finished = ? "
                "WHERE profile = ? AND status IN ('queued', 'running') "
                "AND (kind LIKE 'music%') = ?",
                (time.time(), profile, music),
            )
        return cursor.rowcount

    def job(self, job_id: str) -> sqlite3.Row | None:
        with self.connect() as db:
            return db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()

    def recent_jobs(self, profile: str, limit: int = 20) -> list[sqlite3.Row]:
        with self.connect() as db:
            return db.execute(
                "SELECT * FROM jobs WHERE profile = ? ORDER BY created DESC LIMIT ?",
                (profile, limit),
            ).fetchall()


def _asset(row: sqlite3.Row) -> Asset:
    return Asset(
        row["project_id"], row["media_id"], row["kind"], row["name"], row["sha256"], row["source"]
    )


def job_record(row: sqlite3.Row) -> dict[str, Any]:
    """A job as plain data, with its request and result unpacked."""
    ended = row["finished"] and row["started"]
    return {
        "job_id": row["id"],
        "kind": row["kind"],
        "status": row["status"],
        "project_id": row["project_id"],
        "created": row["created"],
        "seconds": round(row["finished"] - row["started"], 1) if ended else None,
        "request": json.loads(row["params"]),
        "result": json.loads(row["result"]) if row["result"] else None,
        "error": row["error"],
    }
