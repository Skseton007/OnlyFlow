"""Local dictation history and stats (SQLite in %APPDATA%\\OnlyFlow)."""

import datetime as dt
import sqlite3
import threading

from .config import DATA_DIR


class History:
    def __init__(self, path=DATA_DIR / "history.db") -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS dictations (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, app TEXT,"
            " category TEXT, raw TEXT, text TEXT NOT NULL, seconds REAL, words INTEGER)")
        self._db.commit()

    def add(self, text: str, raw: str, app: str, category: str, seconds: float) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO dictations (ts, app, category, raw, text, seconds, words) VALUES (?,?,?,?,?,?,?)",
                (dt.datetime.now().isoformat(timespec="seconds"), app, category, raw, text, seconds,
                 len(text.split())))
            self._db.commit()

    def recent(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ts, app, text, words, raw FROM dictations ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(zip(("id", "ts", "app", "text", "words", "raw"), r)) for r in rows]

    def delete(self, row_id: int) -> None:
        with self._lock:
            self._db.execute("DELETE FROM dictations WHERE id = ?", (row_id,))
            self._db.commit()

    def clear(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM dictations")
            self._db.commit()

    def stats(self) -> dict:
        with self._lock:
            words, seconds = self._db.execute(
                "SELECT COALESCE(SUM(words),0), COALESCE(SUM(seconds),0) FROM dictations").fetchone()
            days = {r[0] for r in self._db.execute("SELECT DISTINCT substr(ts,1,10) FROM dictations")}
        streak, day = 0, dt.date.today()
        if day.isoformat() not in days:
            day -= dt.timedelta(days=1)
        while day.isoformat() in days:
            streak += 1
            day -= dt.timedelta(days=1)
        wpm = round(words / (seconds / 60)) if seconds > 5 else 0
        return {"words": int(words), "wpm": wpm, "streak": streak, "minutes_saved": round(words / 40 - seconds / 60)}
