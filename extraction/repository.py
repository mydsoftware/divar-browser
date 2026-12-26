"""Append-only per-profile JSONL store for extracted public ad details."""
from __future__ import annotations

import json
from pathlib import Path


class DetailRepository:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, record):
        if not isinstance(record, dict) or not record.get("ad_id") or not record.get("url"):
            raise ValueError("رکورد جزئیات آگهی ناقص است.")
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(line + "\n")

    def count(self):
        if not self.path.exists():
            return 0
        with self.path.open("r", encoding="utf-8") as stream:
            return sum(1 for line in stream if line.strip())
