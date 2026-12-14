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
