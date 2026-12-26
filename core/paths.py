"""Filesystem layout for one isolated application installation."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re


class DataPathError(ValueError):
    """Raised when a requested profile path is invalid."""


@dataclass(frozen=True)
class ProfilePaths:
    root: Path
    config: Path
    browser_profile: Path
    database: Path
    extracted_ids: Path
    authorized_ids: Path
    diagnostics: Path
    details: Path
    excel_export: Path


@dataclass(frozen=True)
class AppPaths:
    """All mutable paths are rooted in one installation-specific data directory."""

    root: Path

    def __post_init__(self):
        object.__setattr__(self, "root", Path(self.root).expanduser().resolve())

    @classmethod
    def from_root(cls, root: str | Path) -> "AppPaths":
        return cls(Path(root))

    @property
    def config(self) -> Path:
        return self.root / "config.json"

    @property
    def manifest(self) -> Path:
        return self.root / "profiles.json"

    def profile(self, profile_id: str = "default") -> ProfilePaths:
        if not isinstance(profile_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", profile_id):
            raise DataPathError("شناسه پروفایل معتبر نیست.")
        base = self.root if profile_id == "default" else self.root / "profiles" / profile_id
        base = base.resolve()
        if base != self.root and self.root not in base.parents:
            raise DataPathError("مسیر پروفایل خارج از ریشه داده برنامه است.")
        return ProfilePaths(
            root=base,
            config=base / "config.json",
            browser_profile=base / "chrome_profile",
            database=base / "divar_assistant.db",
            extracted_ids=base / "extracted_ad_ids.txt",
            authorized_ids=base / "authorized_ad_ids.txt",
            diagnostics=base / "diagnostics",
            details=base / "extracted_ad_details.jsonl",
            excel_export=base / "exports" / "extracted_ads.xlsx",
        )
