"""Compatibility entry point for the modular Divar Browser application.

New code should import from core, browser, database, messaging, profiles, or ui.
The small facades below preserve imports used by older tests and integrations.
"""
from __future__ import annotations

from pathlib import Path

from profiles import ProfileStore
from core.settings import (
    DEFAULT_CONFIG,
    read_config as _read_config,
    write_config as _write_config,
)
from core.ads import (
    collect_unique_ad_urls,
    identifier,
    is_divar_rate_limit_response,
    parse_collection_limit,
    responsive_column_count,
    should_finish_collection,
    valid_ad,
)
from messaging.consent import (
    AD_ID_PATTERN,
    authorized_ad_ids as _authorized_ad_ids,
    clear_authorized_ad_ids as _clear_authorized_ad_ids,
    create_authorized_from_extracted as _create_authorized_from_extracted,
    is_authorized_ad as _is_authorized_ad,
    save_extracted_ad_ids as _save_extracted_ad_ids,
)
from database.history import HistoryRepository
from browser.worker import BrowserWorker, PlaywrightTimeoutError
from browser.dom import _LISTING_STATE_JS, _SCROLL_LISTING_JS, _WAIT_FOR_NEW_LINK_JS
from messaging.selectors import (
    CHAT_BUTTON_NAME,
    CHAT_URL_PATTERN,
    MESSAGE_COMPOSER_SELECTOR,
    SEND_BUTTON_NAME,
)
from ui.app import App

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
DB = ROOT / "divar_assistant.db"
AD_IDS_FILE = ROOT / "extracted_ad_ids.txt"
AUTHORIZED_AD_IDS_FILE = ROOT / "authorized_ad_ids.txt"


def read_config(path=None):
    """Compatibility facade; profile-aware callers pass their own config path."""
    return _read_config(path if path is not None else CONFIG)


def write_config(data, path=None):
    """Compatibility facade that keeps runtime paths out of persisted settings."""
    return _write_config(data, path if path is not None else CONFIG)


def save_extracted_ad_ids(ad_urls, file_path=None):
    return _save_extracted_ad_ids(
        ad_urls, file_path if file_path is not None else AD_IDS_FILE
    )


def clear_authorized_ad_ids(file_path=None):
    return _clear_authorized_ad_ids(
        file_path if file_path is not None else AUTHORIZED_AD_IDS_FILE
    )


def create_authorized_from_extracted(confirmed=False, extracted_path=None, authorized_path=None):
    return _create_authorized_from_extracted(
        confirmed,
        extracted_path if extracted_path is not None else AD_IDS_FILE,
        authorized_path if authorized_path is not None else AUTHORIZED_AD_IDS_FILE,
    )


def authorized_ad_ids(file_path=None):
    return _authorized_ad_ids(
        file_path if file_path is not None else AUTHORIZED_AD_IDS_FILE
    )


def is_authorized_ad(url, file_path=None):
    return _is_authorized_ad(
        url, file_path if file_path is not None else AUTHORIZED_AD_IDS_FILE
    )


class History(HistoryRepository):
    """Backward-compatible repository facade using the active legacy DB path."""

    def __init__(self, db_path=None):
        super().__init__(db_path if db_path is not None else DB)


if __name__ == "__main__":
    App().mainloop()
