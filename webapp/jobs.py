"""SQLite-backed job lifecycle over the existing ApplicationService/BrowserWorker."""
from __future__ import annotations
from contextlib import closing
from datetime import datetime, timezone
import json
import queue
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any
from core.paths import AppPaths
from core.services import ApplicationService
from core.settings import read_config

ALLOWED_COMMANDS = {"diagnose", "collect", "extract_details", "run_filter", "keyword_search"}
ACTIVE_STATES = {"starting", "running", "stopping"}

def _now():
    return datetime.now(timezone.utc).isoformat()

def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)

class JobStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, config_json TEXT NOT NULL DEFAULT '{}', error TEXT,
                    operation_status TEXT NOT NULL DEFAULT 'idle', operation_command TEXT
                );
                CREATE TABLE IF NOT EXISTS job_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
                    created_at TEXT NOT NULL, kind TEXT NOT NULL, payload_json TEXT,
                    FOREIGN KEY(job_id) REFERENCES jobs(id)
                );
                CREATE INDEX IF NOT EXISTS idx_job_events_job_id_id ON job_events(job_id,id);
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
            if "operation_status" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN operation_status TEXT NOT NULL DEFAULT 'idle'")
            if "operation_command" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN operation_command TEXT")
            db.commit()
        self.recover_interrupted()

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def create(self, job_id: str, config: dict[str, Any]):
        stamp = _now()
        public = {k: v for k, v in config.items() if not str(k).startswith("_") and k != "message"}
        with self._lock, closing(self._connect()) as db:
            db.execute("INSERT INTO jobs(id,status,created_at,updated_at,config_json) VALUES(?,?,?,?,?)",
                       (job_id, "starting", stamp, stamp, _json(public)))
            db.commit()

    def update(self, job_id: str, status: str, error: str | None = None):
        with self._lock, closing(self._connect()) as db:
            db.execute("UPDATE jobs SET status=?,updated_at=?,error=? WHERE id=?",
                       (status, _now(), error, job_id))
            db.commit()

    def update_operation(self, job_id: str, status: str, command: str | None = None):
        with self._lock, closing(self._connect()) as db:
            if command is None:
                db.execute("UPDATE jobs SET operation_status=?,updated_at=? WHERE id=?",
                           (status, _now(), job_id))
            else:
                db.execute("UPDATE jobs SET operation_status=?,operation_command=?,updated_at=? WHERE id=?",
                           (status, command, _now(), job_id))
            db.commit()

    def add_event(self, job_id: str, kind: str, payload: Any = None) -> int:
        with self._lock, closing(self._connect()) as db:
            cur = db.execute("INSERT INTO job_events(job_id,created_at,kind,payload_json) VALUES(?,?,?,?)",
                             (job_id, _now(), str(kind)[:80], _json(payload) if payload is not None else None))
            db.commit()
            return int(cur.lastrowid)

    def get(self, job_id: str):
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            return None
        return {"id": row["id"], "status": row["status"], "created_at": row["created_at"],
                "updated_at": row["updated_at"], "config": json.loads(row["config_json"]), "error": row["error"],
                "operation_status": row["operation_status"], "operation_command": row["operation_command"]}

    def list(self, limit: int = 50):
        with closing(self._connect()) as db:
            rows = db.execute("SELECT id,status,created_at,updated_at,error,operation_status,operation_command FROM jobs ORDER BY created_at DESC LIMIT ?",
                              (max(1, min(100, limit)),)).fetchall()
        return [dict(row) for row in rows]

    def events_after(self, after: int = 0, job_id: str | None = None, limit: int = 200):
        query = "SELECT id,job_id,created_at,kind,payload_json FROM job_events WHERE id>?"
        args: list[Any] = [max(0, int(after))]
        if job_id:
            query += " AND job_id=?"
            args.append(job_id)
        query += " ORDER BY id LIMIT ?"
        args.append(max(1, min(500, limit)))
        with closing(self._connect()) as db:
            rows = db.execute(query, args).fetchall()
        return [{"id": r["id"], "job_id": r["job_id"], "created_at": r["created_at"],
                 "kind": r["kind"], "payload": json.loads(r["payload_json"]) if r["payload_json"] else None}
                for r in rows]

    def recover_interrupted(self):
        with self._lock, closing(self._connect()) as db:
            rows = db.execute("SELECT id FROM jobs WHERE status IN ('starting','running','stopping')").fetchall()
            stamp = _now()
            db.execute("UPDATE jobs SET status='interrupted',updated_at=?,error=?,operation_status=CASE WHEN operation_status IN ('queued','running') THEN 'interrupted' ELSE operation_status END WHERE status IN ('starting','running','stopping')",
                       (stamp, "برنامه پیش از پایان کار متوقف یا راه‌اندازی مجدد شده است؛ ادامه خودکار انجام نشد."))
            for row in rows:
                db.execute("INSERT INTO job_events(job_id,created_at,kind,payload_json) VALUES(?,?,?,?)",
                           (row["id"], stamp, "interrupted", _json({"reason": "application_restart"})))
            db.commit()

class JobManager:
    def __init__(self, data_root: str | Path, *, worker_factory=None, store: JobStore | None = None):
        self.paths = AppPaths.from_root(data_root)
        self.store = store or JobStore(self.paths.root / "jobs.sqlite3")
        if worker_factory is None:
            from browser.worker import BrowserWorker
            worker_factory = BrowserWorker
        self.service = ApplicationService(worker_factory)
        self._lock = threading.RLock()
        self._active_job_id: str | None = None
        self._monitor_thread: threading.Thread | None = None
        self._monitor_stop = threading.Event()

    @property
    def active_job_id(self):
        with self._lock:
            return self._active_job_id

    def start(self, payload: dict[str, Any]):
        from urllib.parse import urlsplit
        raw_url = str(payload.get("group_url") or "").strip()
        parsed = urlsplit(raw_url)
        host = (parsed.hostname or "").lower()
        if (parsed.scheme != "https" or not (host == "divar.ir" or host.endswith(".divar.ir"))
                or parsed.username or parsed.password or parsed.port is not None):
            raise ValueError("آدرس شروع باید HTTPS و متعلق به divar.ir باشد.")
        profile_id = str(payload.get("profile_id") or "default")
        profile = self.paths.profile(profile_id)
        config = read_config(profile.config)
        config["group_url"] = raw_url
        if "max_ads_per_run" in payload:
            count = int(payload["max_ads_per_run"])
            if not 1 <= count <= 500:
                raise ValueError("تعداد آگهی باید بین ۱ تا ۵۰۰ باشد.")
            config["max_ads_per_run"] = count
        config.update({
            "_data_root": str(self.paths.root), "_profile_id": profile_id,
            "_profile_name": str(payload.get("_profile_name") or ("پیش‌فرض" if profile_id == "default" else profile_id)),
            "_profile_dir": str(profile.browser_profile), "_db_path": str(profile.database),
            "_config_path": str(profile.config), "_extracted_ids_file": str(profile.extracted_ids),
            "_authorized_ad_ids_file": str(profile.authorized_ids),
            "_diagnostics_dir": str(profile.diagnostics),
            "_extracted_details_file": str(profile.details),
            "_excel_export_file": str(profile.excel_export),
            "_headless": bool(payload.get("headless", False)),
        })
        job_id = uuid.uuid4().hex
        with self._lock:
            if self.service.is_running or self._active_job_id:
                raise RuntimeError("در این نصب، یک کار مرورگر در حال اجرا یا توقف است.")
            self.store.create(job_id, config)
            try:
                worker = self.service.start(config)
                if worker is None:
                    raise RuntimeError("Worker دیگری در حال اجراست.")
            except Exception as exc:
                self.store.update(job_id, "failed", str(exc))
                raise
            self._active_job_id = job_id
            self.store.update(job_id, "running")
            self.store.add_event(job_id, "job_started", {"profile_id": profile_id})
            self._monitor_stop.clear()
            self._monitor_thread = threading.Thread(target=self._monitor, args=(job_id,),
                                                    daemon=True, name="MYDJobEventMonitor")
            self._monitor_thread.start()
        return self.store.get(job_id)

    def _monitor(self, job_id: str):
        had_error = False
        while not self._monitor_stop.is_set():
            try:
                event = self.service.events.get(timeout=0.2)
            except queue.Empty:
                if not self.service.is_running:
                    break
                continue
            kind, value = event
            self.store.add_event(job_id, kind, value)
            self._apply_operation_event(job_id, kind, value)
            if kind == "error":
                had_error = True
        previous = self.store.get(job_id) or {}
        status = "failed" if had_error else "stopped" if previous.get("status") == "stopping" else "completed"
        finished_payload = {"status": status}
        self.store.add_event(job_id, "job_finished", finished_payload)
        self._apply_operation_event(job_id, "job_finished", finished_payload)
        with self._lock:
            if self._active_job_id == job_id:
                self._active_job_id = None
        self.store.update(job_id, status)

    def _apply_operation_event(self, job_id: str, kind: str, value: Any):
        current = self.store.get(job_id) or {}
        command = current.get("operation_command")
        if kind == "command_queued":
            self.store.update_operation(job_id, "queued", (value or {}).get("command"))
        elif kind == "operation_started":
            self.store.update_operation(job_id, "running", (value or {}).get("command") or command)
        elif kind == "collection_complete":
            self.store.update_operation(job_id, "completed")
        elif kind == "details_started":
            self.store.update_operation(job_id, "running")
        elif kind in {"operation_finished", "details_complete"}:
            self.store.update_operation(job_id, "completed")
        elif kind in {"collection_stopped", "details_stopped"}:
            self.store.update_operation(job_id, "stopped")
        elif kind == "error":
            self.store.update_operation(job_id, "failed")
        elif kind == "job_finished":
            if current.get("operation_status") in {"queued", "running"}:
                final = (value or {}).get("status")
                self.store.update_operation(job_id, "stopped" if final == "stopped" else "failed" if final == "failed" else "completed")

    def command(self, job_id: str, kind: str, value: Any = None):
        if kind not in ALLOWED_COMMANDS:
            raise ValueError("این فرمان از طریق Web API مجاز نیست.")
        current = self.store.get(job_id)
        if current is None:
            raise KeyError("کار پیدا نشد.")
        if current["status"] not in ACTIVE_STATES or self.active_job_id != job_id or not self.service.is_running:
            raise RuntimeError("کار فعال نیست.")
        if kind in {"diagnose", "extract_details"} and value is not None:
            raise ValueError("این فرمان ورودی نمی‌پذیرد.")
        if kind == "collect" and value is not None:
            value = int(value)
            if not 1 <= value <= 500:
                raise ValueError("تعداد آگهی باید بین ۱ تا ۵۰۰ باشد.")
        if kind in {"run_filter", "keyword_search"} and not isinstance(value, dict):
            raise ValueError("داده فرمان باید یک شیء JSON باشد.")
        if kind == "keyword_search":
            from extraction.search import normalize_keyword_request
            value = normalize_keyword_request(value)
        if kind == "run_filter":
            from filters.spec import normalize_filter_spec
            value = normalize_filter_spec(value)
        self.store.update_operation(job_id, "queued", kind)
        self.store.add_event(job_id, "command_queued", {"command": kind})
        self.service.command(kind, value)
        return {"accepted": True, "command": kind}

    def stop(self, job_id: str):
        current = self.store.get(job_id)
        if current is None:
            raise KeyError("کار پیدا نشد.")
        if self.active_job_id != job_id or current["status"] not in ACTIVE_STATES:
            raise RuntimeError("این کار فعال نیست.")
        self.store.update(job_id, "stopping")
        stopped = self.service.stop()
        self.store.add_event(job_id, "stop_requested", {"accepted": bool(stopped)})
        return {"accepted": bool(stopped)}
