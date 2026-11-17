"""SQLite record of every story seen and the jobs pulled out of it."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS stories (
    pk          TEXT PRIMARY KEY,
    taken_at    INTEGER NOT NULL,
    seen_at     INTEGER NOT NULL,
    media_type  INTEGER NOT NULL,
    media       TEXT NOT NULL DEFAULT '[]',   -- image files under media_dir
    links       TEXT NOT NULL DEFAULT '[]',   -- link-sticker URLs
    status      TEXT NOT NULL DEFAULT 'new',  -- new | extracted | not_job | error
    error       TEXT NOT NULL DEFAULT '',
    notes       TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,             -- <story pk>-<n>
    story_pk    TEXT NOT NULL REFERENCES stories(pk),
    company     TEXT NOT NULL,
    title       TEXT NOT NULL,
    url         TEXT NOT NULL DEFAULT '',
    type        TEXT NOT NULL,
    locations   TEXT NOT NULL DEFAULT '[]',
    terms       TEXT NOT NULL DEFAULT '[]',
    deadline    TEXT NOT NULL DEFAULT '',
    degrees     TEXT NOT NULL DEFAULT '[]',
    sponsorship TEXT NOT NULL DEFAULT 'unknown',
    confidence  REAL NOT NULL DEFAULT 0,
    status      TEXT NOT NULL,                -- published | pending | rejected
    match_id    TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL
);
"""

_JSON_COLS = {"media", "links", "locations", "terms", "degrees"}


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in _JSON_COLS & d.keys():
        d[k] = json.loads(d[k])
    return d


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        # Shared by the poller and the admin server threads.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)

    def has_story(self, pk: str) -> bool:
        with self.lock:
            return self.db.execute("SELECT 1 FROM stories WHERE pk = ?", (pk,)).fetchone() is not None

    def add_story(self, pk: str, taken_at: int, media_type: int, media: list[str], links: list[str]) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO stories (pk, taken_at, seen_at, media_type, media, links) VALUES (?, ?, ?, ?, ?, ?)",
                (pk, taken_at, int(time.time()), media_type, json.dumps(media), json.dumps(links)),
            )

    def set_story(self, pk: str, **fields) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.lock, self.db:
            self.db.execute(f"UPDATE stories SET {cols} WHERE pk = ?", (*fields.values(), pk))

    def add_job(self, job: dict) -> None:
        job = {k: json.dumps(v) if k in _JSON_COLS else v for k, v in job.items()}
        cols = ", ".join(job)
        with self.lock, self.db:
            self.db.execute(
                f"INSERT OR REPLACE INTO jobs ({cols}) VALUES ({', '.join('?' * len(job))})", tuple(job.values())
            )

    def delete_jobs(self, story_pk: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM jobs WHERE story_pk = ?", (story_pk,))

    def update_job(self, job_id: str, **fields) -> None:
        fields = {k: json.dumps(v) if k in _JSON_COLS else v for k, v in fields.items()}
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.lock, self.db:
            self.db.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*fields.values(), job_id))

    def stories(self, limit: int = 50) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM stories ORDER BY taken_at DESC LIMIT ?", (limit,)).fetchall()
        return [_row(r) for r in rows]

    def story(self, pk: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM stories WHERE pk = ?", (pk,)).fetchone()
        return _row(r) if r else None

    def jobs_for(self, pk: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM jobs WHERE story_pk = ? ORDER BY id", (pk,)).fetchall()
        return [_row(r) for r in rows]

    def job(self, job_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _row(r) if r else None

    def published_since(self, since: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT jobs.*, stories.taken_at FROM jobs JOIN stories ON stories.pk = jobs.story_pk "
                "WHERE jobs.status = 'published' AND stories.taken_at >= ? ORDER BY stories.taken_at DESC",
                (since,),
            ).fetchall()
        return [_row(r) for r in rows]
