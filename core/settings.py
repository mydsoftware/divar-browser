"""Application settings loading and persistence."""
from __future__ import annotations

import json
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = APP_ROOT / "config.json"

DEFAULT_CONFIG = {
    "group_url": "https://divar.ir/s/dezful/buy-residential",
    "message": "سلام",
    "profile_dir": "chrome_profile",
    "max_ads_per_run": 10,
    "max_scrolls": 100,
    "delay_seconds": 8,
}

def read_config(path=None):
    """Load user settings while filling any missing keys with safe defaults."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        return DEFAULT_CONFIG.copy()
    saved = json.loads(config_path.read_text(encoding="utf-8"))
    return {**DEFAULT_CONFIG, **saved}


def write_config(data, path=None):
    """Persist only user settings; runtime profile paths must never enter config files."""
    config_path = Path(path) if path is not None else CONFIG
    config_path.parent.mkdir(parents=True, exist_ok=True)
    clean = {key: value for key, value in data.items() if not key.startswith("_")}
    config_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
