"""Isolated web-edition profile metadata; does not reuse the legacy desktop manifest."""
from __future__ import annotations
import json
import re
import shutil
import uuid
from core.paths import AppPaths
from core.settings import read_config, write_config

class ProfileRegistry:
    MANIFEST_NAME = "web_profiles.json"

    def __init__(self, data_root):
        self.paths = AppPaths.from_root(data_root)
        self.root = self.paths.root
        self.manifest = self.root / self.MANIFEST_NAME
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.manifest.exists():
            self._write({"version": 1, "active_profile_id": "default",
                         "profiles": [{"id": "default", "name": "پیش‌فرض"}]})
        self._read()

    def _read(self):
        try:
            data = json.loads(self.manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError("فهرست پروفایل‌های نسخه وب قابل خواندن نیست.") from exc
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("profiles"), list):
            raise RuntimeError("ساختار فهرست پروفایل‌های نسخه وب معتبر نیست.")
        ids = set()
        for item in data["profiles"]:
            pid = item.get("id") if isinstance(item, dict) else None
            if not isinstance(pid, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", pid) or pid in ids:
                raise RuntimeError("شناسه پروفایل تکراری یا نامعتبر است.")
            ids.add(pid)
            if not isinstance(item.get("name"), str) or not item["name"].strip():
                raise RuntimeError("نام پروفایل معتبر نیست.")
        if "default" not in ids:
            raise RuntimeError("پروفایل پیش‌فرض الزامی است.")
        if data.get("active_profile_id") not in ids:
            data["active_profile_id"] = "default"
        return data

    def _write(self, data):
        temporary = self.manifest.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.manifest)

    def list(self):
        data = self._read()
        return {"active_profile_id": data["active_profile_id"],
                "items": [{**p, "is_active": p["id"] == data["active_profile_id"]} for p in data["profiles"]]}

    def get(self, profile_id):
        data = self._read()
        for item in data["profiles"]:
            if item["id"] == profile_id:
                self.paths.profile(profile_id)
                return dict(item)
        raise KeyError("پروفایل پیدا نشد.")

    def create(self, name):
        name = " ".join(str(name or "").split()).strip()
        if not name or len(name) > 60:
            raise ValueError("نام پروفایل باید بین ۱ تا ۶۰ نویسه باشد.")
        data = self._read()
        profile_id = "p-" + uuid.uuid4().hex[:12]
        paths = self.paths.profile(profile_id)
        paths.root.mkdir(parents=True, exist_ok=False)
        try:
            write_config(read_config(self.paths.config), paths.config)
            data["profiles"].append({"id": profile_id, "name": name})
            self._write(data)
        except Exception:
            shutil.rmtree(paths.root, ignore_errors=True)
            raise
        return {"id": profile_id, "name": name}

    def rename(self, profile_id, name):
        name = " ".join(str(name or "").split()).strip()
        if not name or len(name) > 60:
            raise ValueError("نام پروفایل باید بین ۱ تا ۶۰ نویسه باشد.")
        data = self._read()
        for item in data["profiles"]:
            if item["id"] == profile_id:
                item["name"] = name
                self._write(data)
                return dict(item)
        raise KeyError("پروفایل پیدا نشد.")

    def delete(self, profile_id):
        if profile_id == "default":
            raise ValueError("پروفایل پیش‌فرض قابل حذف نیست.")
        data = self._read()
        item = next((p for p in data["profiles"] if p["id"] == profile_id), None)
        if item is None:
            raise KeyError("پروفایل پیدا نشد.")
        paths = self.paths.profile(profile_id)
        if paths.root == self.root or self.root not in paths.root.parents:
            raise ValueError("مسیر حذف پروفایل خارج از محدوده مجاز است.")
        shutil.rmtree(paths.root)
        data["profiles"] = [p for p in data["profiles"] if p["id"] != profile_id]
        if data["active_profile_id"] == profile_id:
            data["active_profile_id"] = "default"
        self._write(data)
        return {"deleted": profile_id}

    def set_active(self, profile_id):
        self.get(profile_id)
        data = self._read()
        data["active_profile_id"] = profile_id
        self._write(data)
        return self.list()
