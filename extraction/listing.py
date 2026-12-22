"""Normalize listing-card data without depending on Playwright or the UI."""
from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def normalize_ad_url(value):
    """Return a canonical public Divar ad URL, or an empty string."""
    try:
        parsed = urlsplit(str(value).strip())
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not (host == "divar.ir" or host.endswith(".divar.ir")):
            return ""
        if parsed.username or parsed.password or parsed.port not in (None, 443, 80):
            return ""
        segments = parsed.path.strip("/").split("/")
        # Current Divar links use /v/<slug>/<token>; retain /v/<token>
        # compatibility for older or simplified public listing URLs.
        if not parsed.path.startswith("/v/") or len(segments) not in (2, 3) or any(not part for part in segments):
            return ""
        return urlunsplit(("https", "divar.ir", parsed.path.rstrip("/"), "", ""))
    except (TypeError, ValueError):
        return ""


def normalize_listing_items(items):
    """Normalize string links and DOM card dictionaries into unique records."""
    result, seen = [], set()
    for item in items or []:
        if isinstance(item, dict):
            raw_url = item.get("url") or item.get("href") or ""
            text = " ".join(str(item.get("text") or "").split())[:1800]
        else:
            raw_url, text = item, ""
        url = normalize_ad_url(raw_url)
        if not url or url in seen:
            continue
        seen.add(url)
        result.append({"id": url.rsplit("/", 1)[-1], "url": url, "text": text})
    return result
