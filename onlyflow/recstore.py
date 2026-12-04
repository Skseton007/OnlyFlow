"""Saved recordings (classes, calls, videos, spoken notes): transcript, clean text, summary, corrections, title.

One SQLite file in the data folder. The app writes it; the MCP server (onlyflow_mcp.py) only reads it, so both can
have it open at the same time (WAL mode). This module imports nothing heavy on purpose: the MCP server uses it too.
"""

import os
import sqlite3
import threading
import time
from pathlib import Path

DATA_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "OnlyFlow"
DB_PATH = DATA_DIR / "recordings.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS recordings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    started TEXT NOT NULL,              -- local time, ISO format
    seconds REAL NOT NULL DEFAULT 0,
    sources TEXT NOT NULL DEFAULT '',   -- "laptop sound", "microphone" or "laptop sound + microphone"
    language TEXT NOT NULL DEFAULT '',  -- output language it was written in
    status TEXT NOT NULL DEFAULT 'recording',   -- recording | processing | ready | failed
    transcript TEXT NOT NULL DEFAULT '',        -- as heard, with [mm:ss] marks
    clean TEXT NOT NULL DEFAULT '',             -- grammar fixed, organized
    summary TEXT NOT NULL DEFAULT '',           -- bullet points
    corrections TEXT NOT NULL DEFAULT '',       -- what was fixed
    made_by TEXT NOT NULL DEFAULT '',           -- which model wrote the summary
    audio_path TEXT NOT NULL DEFAULT ''
);
"""
FIELDS = ("id", "title", "started", "seconds", "sources", "language", "status", "transcript", "clean", "summary",
          "corrections", "made_by", "audio_path")


class RecordingStore:
    def __init__(self, path: Path = DB_PATH, readonly: bool = False) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        if readonly:
            self._db = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True, check_same_thread=False)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(str(self.path), check_same_thread=False)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(_SCHEMA)
            self._db.commit()

    def close(self) -> None:
        self._db.close()

    # -- writing ------------------------------------------------------------------------------------

    def create(self, sources: str, language: str) -> int:
        with self._lock:
            cur = self._db.execute("INSERT INTO recordings (started, sources, language, title) VALUES (?, ?, ?, ?)",
                                   (time.strftime("%Y-%m-%dT%H:%M:%S"), sources, language,
                                    "Recording " + time.strftime("%d %b %H:%M")))
            self._db.commit()
            return int(cur.lastrowid)

    def update(self, rec_id: int, **fields) -> None:
        unknown = set(fields) - set(FIELDS)
        if unknown:
            raise KeyError(f"unknown recording field(s): {sorted(unknown)}")
        if not fields:
            return
        with self._lock:
            self._db.execute(f"UPDATE recordings SET {', '.join(k + ' = ?' for k in fields)} WHERE id = ?",
                             (*fields.values(), rec_id))
            self._db.commit()

    def append_transcript(self, rec_id: int, text: str) -> None:
        with self._lock:
            self._db.execute("UPDATE recordings SET transcript = CASE WHEN transcript = '' THEN ? "
                             "ELSE transcript || char(10) || ? END WHERE id = ?", (text, text, rec_id))
            self._db.commit()

    def delete(self, rec_id: int) -> None:
        row = self.get(rec_id)
        with self._lock:
            self._db.execute("DELETE FROM recordings WHERE id = ?", (rec_id,))
            self._db.commit()
        if row and row["audio_path"]:
            Path(row["audio_path"]).unlink(missing_ok=True)

    def recover_interrupted(self) -> int:
        """Recordings left 'recording'/'processing' by a crash or a forced close keep what was transcribed."""
        with self._lock:
            cur = self._db.execute("UPDATE recordings SET status = CASE WHEN transcript = '' THEN 'failed' "
                                   "ELSE 'ready' END WHERE status IN ('recording', 'processing')")
            self._db.commit()
            return cur.rowcount

    # -- reading ------------------------------------------------------------------------------------

    def _rows(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(zip(FIELDS, row)) for row in rows]

    def get(self, rec_id: int) -> dict | None:
        rows = self._rows(f"SELECT {', '.join(FIELDS)} FROM recordings WHERE id = ?", (rec_id,))
        return rows[0] if rows else None

    def recent(self, limit: int = 200) -> list[dict]:
        return self._rows(f"SELECT {', '.join(FIELDS)} FROM recordings ORDER BY id DESC LIMIT ?", (limit,))

    def find_by_title(self, title: str) -> list[dict]:
        """Exact title first (ignoring case), then titles that contain the words."""
        exact = self._rows(f"SELECT {', '.join(FIELDS)} FROM recordings WHERE lower(title) = lower(?) "
                           "ORDER BY id DESC", (title.strip(),))
        if exact:
            return exact
        return self._rows(f"SELECT {', '.join(FIELDS)} FROM recordings WHERE title LIKE ? ORDER BY id DESC LIMIT 20",
                          (f"%{title.strip()}%",))

    def search(self, query: str, limit: int = 20) -> list[dict]:
        """Recordings whose title, summary or transcript contain every word of the query."""
        words = [w for w in query.split() if w]
        if not words:
            return self.recent(limit)
        where = " AND ".join("(title LIKE ? OR summary LIKE ? OR transcript LIKE ? OR clean LIKE ?)" for _ in words)
        args = tuple(f"%{w}%" for w in words for _ in range(4))
        return self._rows(f"SELECT {', '.join(FIELDS)} FROM recordings WHERE {where} ORDER BY id DESC LIMIT ?",
                          (*args, limit))
