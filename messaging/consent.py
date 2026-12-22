"""Explicit-consent allowlist storage. Missing files always deny messaging."""
from __future__ import annotations

import re
from pathlib import Path

from core.ads import identifier, valid_ad

AD_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
AD_IDS_FILE = Path("extracted_ad_ids.txt")
AUTHORIZED_AD_IDS_FILE = Path("authorized_ad_ids.txt")

def save_extracted_ad_ids(ad_urls, file_path=None):
    """Replace the active profile's ID export with the current extraction only."""
    path = Path(file_path) if file_path is not None else AD_IDS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    ids = list(dict.fromkeys(identifier(url) for url in ad_urls if valid_ad(url)))
    temporary_file = path.with_name(path.name + ".tmp")
    temporary_file.write_text(
        "".join(f"{ad_id}\n" for ad_id in ids),
        encoding="utf-8",
    )
    temporary_file.replace(path)


def clear_authorized_ad_ids(file_path=None):
    """Remove previous approval before starting a new extraction."""
    path = Path(file_path) if file_path is not None else AUTHORIZED_AD_IDS_FILE
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise RuntimeError(f"پاک‌کردن فایل رضایت قبلی ممکن نشد: {exc}") from exc


def create_authorized_from_extracted(confirmed=False, extracted_path=None, authorized_path=None):
    """Copy the latest extracted IDs into the allowlist only after explicit confirmation."""
    if not confirmed:
        return False
    source = Path(extracted_path) if extracted_path is not None else AD_IDS_FILE
    destination = Path(authorized_path) if authorized_path is not None else AUTHORIZED_AD_IDS_FILE
    try:
        lines = source.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return False
    ids = list(dict.fromkeys(
        line.strip() for line in lines
        if line.strip() and AD_ID_PATTERN.fullmatch(line.strip())
    ))
    if not ids:
        return False
    temporary_file = destination.with_name(destination.name + ".tmp")
    try:
        temporary_file.write_text("".join(f"{ad_id}\n" for ad_id in ids), encoding="utf-8")
        temporary_file.replace(destination)
    except OSError:
        try:
            temporary_file.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True


def authorized_ad_ids(file_path=None):
    """Load explicitly consented ad IDs; missing or empty files deny all sends."""
    path = Path(file_path) if file_path is not None else AUTHORIZED_AD_IDS_FILE
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return set()
    except (OSError, UnicodeError):
        return set()

    ids = set()
    for line in lines:
        ad_id = line.strip()
        if not ad_id or ad_id.startswith("#"):
            continue
        if AD_ID_PATTERN.fullmatch(ad_id):
            ids.add(ad_id)
    return ids


def is_authorized_ad(url, file_path=None):
    return valid_ad(url) and identifier(url) in authorized_ad_ids(file_path)
