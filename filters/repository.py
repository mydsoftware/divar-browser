"""Profile-scoped SQLite persistence for saved filters and search-run snapshots."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
import uuid
from datetime import datetime, timezone
from pathlib import Path

from filters.spec import normalize_filter_spec


class FilterRepository:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self):
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS saved_filters (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    spec_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS search_runs (
                    id TEXT PRIMARY KEY,
                    filter_id TEXT,
                    filter_name TEXT NOT NULL,
                    filter_snapshot_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_count INTEGER NOT NULL DEFAULT 0,
                    stop_reason TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL,
                    finished_at TEXT
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS idx_search_runs_started ON search_runs(started_at DESC)")

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        value = json.loads(row["spec_json"])
        value.update({"id": row["id"], "created_at": row["created_at"], "updated_at": row["updated_at"]})
        return value

    def list_filters(self):
        with self._connect() as db:
            rows = db.execute("SELECT id,name,spec_json,created_at,updated_at FROM saved_filters ORDER BY name COLLATE NOCASE").fetchall()
        return [self._decode(row) for row in rows]

    def get_filter(self, filter_id):
        with self._connect() as db:
            row = db.execute("SELECT id,name,spec_json,created_at,updated_at FROM saved_filters WHERE id=?", (filter_id,)).fetchone()
        if row is None:
            raise KeyError("فیلتر ذخیره‌شده پیدا نشد.")
        return self._decode(row)

    def save_filter(self, data, filter_id=None):
        spec = normalize_filter_spec(data)
        now = self._now()
        identity = filter_id or str(uuid.uuid4())
        with self._connect() as db:
            existing = db.execute("SELECT created_at FROM saved_filters WHERE id=?", (identity,)).fetchone()
            created = existing["created_at"] if existing else now
            db.execute("""
                INSERT INTO saved_filters(id,name,spec_json,created_at,updated_at)
                VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name, spec_json=excluded.spec_json,
                    updated_at=excluded.updated_at
            """, (identity, spec["name"], json.dumps(spec, ensure_ascii=False), created, now))
        return self.get_filter(identity)

    def copy_filter(self, filter_id, new_name):
        source = self.get_filter(filter_id)
        source.pop("id", None)
        source.pop("created_at", None)
        source.pop("updated_at", None)
        source["name"] = new_name
        return self.save_filter(source)

    def delete_filter(self, filter_id):
        with self._connect() as db:
            cursor = db.execute("DELETE FROM saved_filters WHERE id=?", (filter_id,))
            if cursor.rowcount == 0:
                raise KeyError("فیلتر ذخیره‌شده پیدا نشد.")

    def start_run(self, filter_id, data):
        spec = normalize_filter_spec(data)
        run_id = str(uuid.uuid4())
        with self._connect() as db:
            db.execute("""
                INSERT INTO search_runs(
                    id,filter_id,filter_name,filter_snapshot_json,status,
                    result_count,stop_reason,started_at
                ) VALUES(?,?,?,?,?,?,?,?)
            """, (
                run_id, filter_id, spec["name"],
                json.dumps(spec, ensure_ascii=False), "running", 0, "", self._now()
            ))
        return run_id

    def finish_run(self, run_id, status, result_count=0, stop_reason=""):
        if status not in {"completed", "stopped", "rate_limited", "failed"}:
            raise ValueError("وضعیت پایان اجرای جست‌وجو معتبر نیست.")
        with self._connect() as db:
            cursor = db.execute("""
                UPDATE search_runs SET status=?, result_count=?, stop_reason=?, finished_at=?
                WHERE id=? AND status='running'
            """, (status, max(0, int(result_count)), str(stop_reason)[:240], self._now(), run_id))
            return cursor.rowcount == 1

    def list_runs(self, limit=100):
        count = max(1, min(500, int(limit)))
        with self._connect() as db:
            rows = db.execute("""
                SELECT id,filter_id,filter_name,filter_snapshot_json,status,
                       result_count,stop_reason,started_at,finished_at
                FROM search_runs ORDER BY started_at DESC LIMIT ?
            """, (count,)).fetchall()
        return [dict(row) | {"filter_snapshot": json.loads(row["filter_snapshot_json"])} for row in rows]
