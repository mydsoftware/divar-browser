"""Validation helpers for keyword-based Divar searches."""
from __future__ import annotations

from core.ads import parse_collection_limit


def normalize_keyword_request(payload):
    """Validate a keyword search request without constructing or guessing a Divar URL."""
    if not isinstance(payload, dict):
        raise ValueError("درخواست جستجو معتبر نیست.")
    keyword = str(payload.get("keyword") or "").strip()
    if not keyword:
        raise ValueError("کلمه کلیدی را وارد کنید.")
    if len(keyword) > 160:
        raise ValueError("طول کلمه کلیدی نباید بیشتر از ۱۶۰ نویسه باشد.")
    target_count = parse_collection_limit(payload.get("target_count"))
    message = str(payload.get("message") or "").strip()
    if len(message) > 2000:
        raise ValueError("طول پیام نباید بیشتر از ۲۰۰۰ نویسه باشد.")
    return {"keyword": keyword, "target_count": target_count, "message": message}
