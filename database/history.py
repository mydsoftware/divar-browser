"""SQLite repository for message-processing history."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from core.ads import identifier


class HistoryRepository:
        def __init__(self, db_path=None):
            self.db_path = Path(db_path) if db_path is not None else DB
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(self.db_path)
            self.db.execute("""CREATE TABLE IF NOT EXISTS ads (
                ad_id TEXT PRIMARY KEY, url TEXT NOT NULL, status TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, note TEXT)""")
            self.db.commit()
    
        def exists(self, ad_id):
            row = self.db.execute(
                "SELECT status FROM ads WHERE ad_id=?", (ad_id,)
            ).fetchone()
            return row is not None and row[0] in ("send_clicked", "sent", "skipped")
    
        def save(self, url, status, note=""):
            self.db.execute("""INSERT INTO ads(ad_id,url,status,note)
                VALUES(?,?,?,?) ON CONFLICT(ad_id) DO UPDATE SET
                url=excluded.url,status=excluded.status,
                updated_at=CURRENT_TIMESTAMP,note=excluded.note""",
                (identifier(url), url, status, note))
            self.db.commit()
    
        def close(self):
            self.db.close()
    