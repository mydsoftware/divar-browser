"""Application settings loading and atomic persistence."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Mapping, Any

APP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = APP_ROOT / "config.json"

DEFAULT_CONFIG = {
    "group_url": "https://divar.ir/s/dezful/buy-residential",
    "message": "سلام",
    "profile_dir": "chrome_profile",
    "max_ads_per_run": 30,
    "max_scrolls": 100,
    "delay_seconds": 8,
}


def read_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load settings from an injected path, filling absent keys with defaults."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        return DEFAULT_CONFIG.copy()
    saved = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(saved, dict):
        raise ValueError("ساختار فایل تنظیمات باید یک شیء JSON باشد.")
    return {**DEFAULT_CONFIG, **saved}


def write_config(data: Mapping[str, Any], path: str | Path | None = None) -> Path:
    """Atomically persist user settings; runtime-only keys are never serialized."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    config_path.parent.mkdir(parents=True, exist_ok=True)
    clean = {key: value for key, value in data.items() if not str(key).startswith("_")}
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{config_path.name}.", suffix=".tmp", dir=str(config_path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(clean, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        Path(temporary_name).replace(config_path)
    except Exception:
        try:
            Path(temporary_name).unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return config_path
