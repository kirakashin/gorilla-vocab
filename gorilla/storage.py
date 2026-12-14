"""SQLite: word statuses (known / learn / ignore) shared across films + cache of analysis results."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time

from .config import DB_PATH

STATUS_NEW = ""
STATUS_KNOWN = "known"
STATUS_LEARN = "learn"
STATUS_IGNORE = "ignore"

STATUS_RU = {STATUS_NEW: "", STATUS_KNOWN: "✓ знаю", STATUS_LEARN: "★ учить", STATUS_IGNORE: "— игнор"}


class Store:
    def __init__(self, path=DB_PATH):
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS terms(
                key TEXT PRIMARY KEY, term TEXT, status TEXT, kind TEXT, cefr TEXT,
                translation TEXT, meaning TEXT, example TEXT, source TEXT, updated REAL);
            CREATE TABLE IF NOT EXISTS cache(
                text_hash TEXT, params TEXT, title TEXT, items TEXT, created REAL,
                PRIMARY KEY(text_hash, params));
            CREATE TABLE IF NOT EXISTS films(
                path TEXT PRIMARY KEY, title TEXT, lang TEXT, text_hash TEXT, params TEXT, opened REAL);
            """
        )
        self.db.commit()

    # ---- statuses ----
    def statuses(self) -> dict[str, str]:
        with self._lock:
            return dict(self.db.execute("SELECT key, status FROM terms"))

    def set_status(self, item: dict, status: str, source: str = "") -> None:
        with self._lock:
            if status == STATUS_NEW:
                self.db.execute("DELETE FROM terms WHERE key=?", (item["key"],))
            else:
                self.db.execute(
                    "INSERT OR REPLACE INTO terms VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (item["key"], item["term"], status, item.get("kind"), item.get("cefr"),
                     item.get("translation"), item.get("meaning"), item.get("example"), source, time.time()),
                )
            self.db.commit()

    def counts(self) -> dict[str, int]:
        with self._lock:
            return dict(self.db.execute("SELECT status, COUNT(*) FROM terms GROUP BY status"))

    # ---- cache ----
    @staticmethod
    def text_hash(text: str) -> str:
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    def get_cache(self, text_hash: str, params: str) -> list[dict] | None:
        with self._lock:
            row = self.db.execute(
                "SELECT items FROM cache WHERE text_hash=? AND params=?", (text_hash, params)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def put_cache(self, text_hash: str, params: str, title: str, items: list[dict]) -> None:
        with self._lock:
            self.db.execute(
                "INSERT OR REPLACE INTO cache VALUES(?,?,?,?,?)",
                (text_hash, params, title, json.dumps(items, ensure_ascii=False), time.time()),
            )
            self.db.commit()

    # ---- library (films the user opened or queued from a season folder) ----
    def add_film(self, path: str, title: str, lang: str = "", text_hash: str = "", params: str = "") -> None:
        with self._lock:
            self.db.execute(
                "INSERT INTO films VALUES(?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET title=excluded.title, "
                "lang=COALESCE(NULLIF(excluded.lang,''), lang), text_hash=COALESCE(NULLIF(excluded.text_hash,''), "
                "text_hash), params=COALESCE(NULLIF(excluded.params,''), params), opened=excluded.opened",
                (path, title, lang, text_hash, params, time.time()),
            )
            self.db.commit()

    def remove_film(self, path: str) -> None:
        with self._lock:
            self.db.execute("DELETE FROM films WHERE path=?", (path,))
            self.db.commit()

    def films(self) -> list[dict]:
        """Library, most recently opened first, each with its cached items (or None if not analyzed yet)."""
        with self._lock:
            rows = self.db.execute(
                "SELECT f.path, f.title, f.lang, f.text_hash, f.params, f.opened, c.items FROM films f "
                "LEFT JOIN cache c ON c.text_hash=f.text_hash AND c.params=f.params ORDER BY f.opened DESC"
            ).fetchall()
        return [{"path": r[0], "title": r[1], "lang": r[2], "text_hash": r[3], "params": r[4], "opened": r[5],
                 "items": json.loads(r[6]) if r[6] else None} for r in rows]
