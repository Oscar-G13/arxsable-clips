"""SQLite store for jobs and clips (one file in the data folder)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    status TEXT NOT NULL,          -- queued | running | done | failed
    stage TEXT NOT NULL DEFAULT '',
    progress REAL NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    source_kind TEXT NOT NULL,     -- url | file
    source TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    creator TEXT NOT NULL DEFAULT '',
    credit TEXT NOT NULL DEFAULT '',
    duration REAL NOT NULL DEFAULT 0,
    options TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL DEFAULT '',
    topics TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '[]',
    error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS clips (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    rank INTEGER NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL,
    orig_start REAL NOT NULL,
    orig_end REAL NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    topic_index INTEGER NOT NULL DEFAULT 0,
    topic_title TEXT NOT NULL DEFAULT '',
    score INTEGER NOT NULL DEFAULT 0,
    virality TEXT NOT NULL DEFAULT '{}',
    reasoning TEXT NOT NULL DEFAULT '',
    rank_reason TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT 'llm',
    framing TEXT NOT NULL DEFAULT 'auto',
    layout_used TEXT NOT NULL DEFAULT '',
    captions INTEGER NOT NULL DEFAULT 1,
    emojis INTEGER NOT NULL DEFAULT 1,
    credit INTEGER NOT NULL DEFAULT 1,
    brand INTEGER NOT NULL DEFAULT 1,
    caption_plan TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | rendering | ready | failed
    file TEXT NOT NULL DEFAULT '',
    thumb TEXT NOT NULL DEFAULT '',
    selected INTEGER NOT NULL DEFAULT 0,
    exported TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS clips_job ON clips(job_id, rank);
"""

JSON_FIELDS_JOB = {"options", "topics", "notes"}
JSON_FIELDS_CLIP = {"virality"}
BOOL_FIELDS_CLIP = {"captions", "emojis", "credit", "brand", "selected"}


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(clips)")}
        if "brand" not in cols:  # libraries made before per-clip brand toggles
            self._conn.execute("ALTER TABLE clips ADD COLUMN brand INTEGER NOT NULL DEFAULT 1")
        self._conn.commit()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    # ----- jobs -------------------------------------------------------------
    def create_job(self, source_kind: str, source: str, options: Dict[str, Any]) -> str:
        job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        now = time.time()
        with self.tx() as c:
            c.execute(
                "INSERT INTO jobs (id, created, updated, status, source_kind, source, options) "
                "VALUES (?, ?, ?, 'queued', ?, ?, ?)",
                (job_id, now, now, source_kind, source, json.dumps(options)),
            )
        return job_id

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated"] = time.time()
        cols = []
        vals = []
        for key, value in fields.items():
            if key in JSON_FIELDS_JOB and not isinstance(value, str):
                value = json.dumps(value)
            cols.append(f"{key} = ?")
            vals.append(value)
        vals.append(job_id)
        with self.tx() as c:
            c.execute(f"UPDATE jobs SET {', '.join(cols)} WHERE id = ?", vals)

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_dict(row) if row else None

    def list_jobs(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM jobs ORDER BY created DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_job_dict(r) for r in rows]

    def delete_job(self, job_id: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM clips WHERE job_id = ?", (job_id,))
            c.execute("DELETE FROM jobs WHERE id = ?", (job_id,))

    def jobs_with_status(self, *statuses: str) -> List[Dict[str, Any]]:
        marks = ",".join("?" for _ in statuses)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM jobs WHERE status IN ({marks}) ORDER BY created", statuses
            ).fetchall()
        return [_job_dict(r) for r in rows]

    # ----- clips ------------------------------------------------------------
    def replace_clips(self, job_id: str, clips: List[Dict[str, Any]]) -> List[str]:
        ids = []
        now = time.time()
        with self.tx() as c:
            c.execute("DELETE FROM clips WHERE job_id = ?", (job_id,))
            for rank, clip in enumerate(clips):
                clip_id = f"{job_id}-c{rank + 1:02d}"
                ids.append(clip_id)
                row = {
                    "id": clip_id,
                    "job_id": job_id,
                    "rank": rank,
                    "updated": now,
                    **clip,
                }
                for key in JSON_FIELDS_CLIP:
                    if key in row and not isinstance(row[key], str):
                        row[key] = json.dumps(row[key])
                for key in BOOL_FIELDS_CLIP:
                    if key in row:
                        row[key] = 1 if row[key] else 0
                cols = ", ".join(row.keys())
                marks = ", ".join("?" for _ in row)
                c.execute(f"INSERT INTO clips ({cols}) VALUES ({marks})", list(row.values()))
        return ids

    def update_clip(self, clip_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated"] = time.time()
        cols = []
        vals = []
        for key, value in fields.items():
            if key in JSON_FIELDS_CLIP and not isinstance(value, str):
                value = json.dumps(value)
            if key in BOOL_FIELDS_CLIP:
                value = 1 if value else 0
            cols.append(f"{key} = ?")
            vals.append(value)
        vals.append(clip_id)
        with self.tx() as c:
            c.execute(f"UPDATE clips SET {', '.join(cols)} WHERE id = ?", vals)

    def get_clip(self, clip_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        return _clip_dict(row) if row else None

    def clips_for_job(self, job_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM clips WHERE job_id = ? ORDER BY rank", (job_id,)
            ).fetchall()
        return [_clip_dict(r) for r in rows]

    def clips_with_status(self, *statuses: str) -> List[Dict[str, Any]]:
        marks = ",".join("?" for _ in statuses)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM clips WHERE status IN ({marks}) ORDER BY job_id, rank", statuses
            ).fetchall()
        return [_clip_dict(r) for r in rows]


def _job_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for key in JSON_FIELDS_JOB:
        try:
            d[key] = json.loads(d.get(key) or ("{}" if key == "options" else "[]"))
        except ValueError:
            d[key] = {} if key == "options" else []
    return d


def _clip_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for key in JSON_FIELDS_CLIP:
        try:
            d[key] = json.loads(d.get(key) or "{}")
        except ValueError:
            d[key] = {}
    for key in BOOL_FIELDS_CLIP:
        d[key] = bool(d.get(key))
    return d
