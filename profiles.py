from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path


class ProfileStoreError(RuntimeError):
    """Raised when profile metadata or profile paths are unsafe or invalid."""


class ProfileStore:
    """Persist profile metadata while keeping each profile's mutable data isolated."""

    MANIFEST_NAME = "profiles.json"
    PROFILES_DIR = Path("user_data") / "profiles"
    PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
    RUNTIME_KEYS = {
        "_profile_id", "_profile_name", "_profile_dir", "_db_path",
        "_extracted_ids_file", "_authorized_ad_ids_file",
        "_diagnostics_dir", "_extracted_details_file", "_excel_export_file", "_config_path",
    }

    def __init__(self, root: Path, defaults: dict):
        self.root = Path(root).resolve()
        self.defaults = dict(defaults)
        self.manifest_path = self.root / self.MANIFEST_NAME
        self._manifest = self._read_manifest()

    def _read_manifest(self):
        if not self.manifest_path.exists():
            manifest = {
                "version": 1,
                "active_profile_id": "default",
                "profiles": [{
                    "id": "default",
                    "name": "پیش‌فرض",
                    "data_dir": ".",
                    "config_path": "config.json",
                    "legacy": True,
                }],
            }
            self._write_manifest(manifest)
            return manifest
        try:
            manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ProfileStoreError(f"فهرست پروفایل‌ها قابل خواندن نیست: {exc}") from exc
        if not isinstance(manifest, dict) or manifest.get("version") != 1:
            raise ProfileStoreError("نسخه یا ساختار فهرست پروفایل‌ها معتبر نیست.")
        profiles = manifest.get("profiles")
        if not isinstance(profiles, list) or not profiles:
            raise ProfileStoreError("حداقل یک پروفایل باید وجود داشته باشد.")
        seen = set()
        data_paths = set()
        has_default = False
        for item in profiles:
            if not isinstance(item, dict):
                raise ProfileStoreError("اطلاعات یکی از پروفایل‌ها نامعتبر است.")
            profile_id = item.get("id")
            if not isinstance(profile_id, str) or not self.PROFILE_ID_RE.fullmatch(profile_id):
                raise ProfileStoreError("شناسه یکی از پروفایل‌ها نامعتبر است.")
            if profile_id in seen:
                raise ProfileStoreError("شناسه پروفایل تکراری است.")
            seen.add(profile_id)
            data_path = self._safe_path(item.get("data_dir", ""))
            config_path = self._safe_path(item.get("config_path", ""))
            if data_path in data_paths:
                raise ProfileStoreError("دو پروفایل نمی‌توانند از یک پوشه داده استفاده کنند.")
            data_paths.add(data_path)
            if item.get("legacy"):
                if profile_id != "default" or data_path != self.root:
                    raise ProfileStoreError("پروفایل قدیمی پیش‌فرض ساختار معتبری ندارد.")
                if config_path != self.root / "config.json":
                    raise ProfileStoreError("مسیر تنظیمات پروفایل پیش‌فرض معتبر نیست.")
                has_default = True
            else:
                expected_dir = (self.root / self.PROFILES_DIR / profile_id).resolve()
                if data_path != expected_dir or config_path != expected_dir / "config.json":
                    raise ProfileStoreError("مسیرهای داده و تنظیمات باید مختص همان پروفایل باشند.")
            if not isinstance(item.get("name"), str) or not item["name"].strip():
                raise ProfileStoreError("نام یکی از پروفایل‌ها خالی است.")
        if not has_default:
            raise ProfileStoreError("پروفایل پیش‌فرض برای سازگاری با داده‌های قدیمی الزامی است.")
        active = manifest.get("active_profile_id")
        if active not in seen:
            manifest["active_profile_id"] = profiles[0]["id"]
            self._write_manifest(manifest)
        return manifest

    def _safe_path(self, relative):
        if not isinstance(relative, str) or not relative:
            raise ProfileStoreError("مسیر پروفایل نامعتبر است.")
        candidate = Path(relative)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ProfileStoreError("مسیر پروفایل باید نسبی و داخل پوشه برنامه باشد.")
        resolved = (self.root / candidate).resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise ProfileStoreError("مسیر پروفایل از محدوده داده برنامه خارج می‌شود.")
        return resolved

    def _write_manifest(self, manifest=None):
        value = manifest if manifest is not None else self._manifest
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.manifest_path.with_name(self.manifest_path.name + ".tmp")
        temporary.write_text(
            json.dumps(value, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.manifest_path)

    @property
    def active_profile_id(self):
        return self._manifest["active_profile_id"]

    def list_profiles(self):
        return [dict(item) for item in self._manifest["profiles"]]

    def get_profile(self, profile_id):
        for item in self._manifest["profiles"]:
            if item["id"] == profile_id:
                return dict(item)
        raise ProfileStoreError("پروفایل انتخاب‌شده وجود ندارد.")

    def _profile_paths(self, profile):
        data_dir = self._safe_path(profile["data_dir"])
        config_path = self._safe_path(profile["config_path"])
        if profile.get("legacy"):
            # Keep the existing default Chrome session and files in place.
            chrome_relative = self.defaults.get("profile_dir", "chrome_profile")
            if config_path.exists():
                try:
                    legacy_config = json.loads(config_path.read_text(encoding="utf-8"))
                    if isinstance(legacy_config, dict):
                        chrome_relative = legacy_config.get("profile_dir", chrome_relative)
                except (OSError, UnicodeError, json.JSONDecodeError):
                    pass
        else:
            chrome_relative = "chrome_profile"
        if not isinstance(chrome_relative, str) or not chrome_relative.strip():
            raise ProfileStoreError("مسیر نشست Chrome نامعتبر است.")
        chrome_relative_path = Path(chrome_relative)
        if profile.get("legacy") and chrome_relative_path.is_absolute():
            # Preserve a custom absolute path already used by the legacy installation.
            chrome_path = chrome_relative_path.resolve()
        else:
            if chrome_relative_path.is_absolute() or ".." in chrome_relative_path.parts:
                raise ProfileStoreError("مسیر نشست Chrome نامعتبر است.")
            chrome_path = (data_dir / chrome_relative_path).resolve()
            if chrome_path != data_dir and data_dir not in chrome_path.parents:
                raise ProfileStoreError("مسیر نشست Chrome از پوشه پروفایل خارج می‌شود.")
        return {
            "data_dir": data_dir,
            "config_path": config_path,
            "chrome_profile": chrome_path,
            "db": data_dir / "divar_assistant.db",
            "extracted": data_dir / "extracted_ad_ids.txt",
            "authorized": data_dir / "authorized_ad_ids.txt",
            "diagnostics": data_dir / "diagnostics",
            "details": data_dir / "extracted_ad_details.jsonl",
            "excel": data_dir / "exports" / "extracted_ads.xlsx",
        }

    def load_config(self, profile_id=None):
        profile_id = profile_id or self.active_profile_id
        profile = self.get_profile(profile_id)
        paths = self._profile_paths(profile)
        config = dict(self.defaults)
        if paths["config_path"].exists():
            try:
                saved = json.loads(paths["config_path"].read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                raise ProfileStoreError(f"تنظیمات پروفایل خوانده نشد: {exc}") from exc
            if not isinstance(saved, dict):
                raise ProfileStoreError("ساختار تنظیمات پروفایل نامعتبر است.")
            config.update({k: v for k, v in saved.items() if k not in self.RUNTIME_KEYS})
        config.update({
            "_profile_id": profile["id"],
            "_profile_name": profile["name"],
            "_profile_dir": str(paths["chrome_profile"]),
            "_db_path": str(paths["db"]),
            "_extracted_ids_file": str(paths["extracted"]),
            "_authorized_ad_ids_file": str(paths["authorized"]),
            "_diagnostics_dir": str(paths["diagnostics"]),
            "_extracted_details_file": str(paths["details"]),
            "_excel_export_file": str(paths["excel"]),
            "_config_path": str(paths["config_path"]),
        })
        return config

    def save_config(self, profile_id, config):
        profile = self.get_profile(profile_id)
        paths = self._profile_paths(profile)
        paths["config_path"].parent.mkdir(parents=True, exist_ok=True)
        clean = {k: v for k, v in config.items() if not k.startswith("_")}
        temporary = paths["config_path"].with_name(paths["config_path"].name + ".tmp")
        temporary.write_text(
            json.dumps(clean, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(paths["config_path"])

    def set_active(self, profile_id):
        self.get_profile(profile_id)
        self._manifest["active_profile_id"] = profile_id
        self._write_manifest()

    def create(self, name):
        name = str(name).strip()
        if not name or len(name) > 60:
            raise ProfileStoreError("نام پروفایل باید بین ۱ تا ۶۰ نویسه باشد.")
        profile_id = "p-" + uuid.uuid4().hex[:12]
        data_dir = self.PROFILES_DIR / profile_id
        data_path = self.root / data_dir
        data_path.mkdir(parents=True, exist_ok=False)
        profile = {
            "id": profile_id,
            "name": name,
            "data_dir": data_dir.as_posix(),
            "config_path": (data_dir / "config.json").as_posix(),
            "legacy": False,
        }
        self._manifest["profiles"].append(profile)
        try:
            self.save_config(profile_id, self.defaults)
            self._write_manifest()
        except Exception:
            self._manifest["profiles"] = [
                item for item in self._manifest["profiles"] if item["id"] != profile_id
            ]
            shutil.rmtree(data_path, ignore_errors=True)
            raise
        return dict(profile)

    def rename(self, profile_id, name):
        name = str(name).strip()
        if not name or len(name) > 60:
            raise ProfileStoreError("نام پروفایل باید بین ۱ تا ۶۰ نویسه باشد.")
        for item in self._manifest["profiles"]:
            if item["id"] == profile_id:
                item["name"] = name
                self._write_manifest()
                return dict(item)
        raise ProfileStoreError("پروفایل انتخاب‌شده وجود ندارد.")

    def delete(self, profile_id):
        if profile_id == "default":
            raise ProfileStoreError("حذف پروفایل پیش‌فرض مجاز نیست.")
        profile = self.get_profile(profile_id)
        data_dir = self._safe_path(profile["data_dir"])
        if data_dir == self.root or self.root not in data_dir.parents:
            raise ProfileStoreError("مسیر حذف پروفایل ایمن نیست.")
        shutil.rmtree(data_dir)
        self._manifest["profiles"] = [
            item for item in self._manifest["profiles"] if item["id"] != profile_id
        ]
        if self.active_profile_id == profile_id:
            self._manifest["active_profile_id"] = "default"
        self._write_manifest()
        return dict(profile)
