"""Pure local matching helpers for visible Divar listing-card text."""
from __future__ import annotations

from urllib.parse import urlparse


def normalize_text(value):
    text = str(value or "").casefold()
    text = text.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    return " ".join(text.split())


def matches_keywords(text, include_keywords=(), exclude_keywords=()):
    haystack = normalize_text(text)
    includes = [normalize_text(term) for term in include_keywords if normalize_text(term)]
    excludes = [normalize_text(term) for term in exclude_keywords if normalize_text(term)]
    return all(term in haystack for term in includes) and not any(
        term in haystack for term in excludes
    )


def collect_matching_ad_items(items, seen=None, limit=None,
                              include_keywords=(), exclude_keywords=()):
    """Return (newly accepted URLs, number of newly observed valid ad links).

    Every observed URL is marked seen, including rejected cards, so scrolling
    can distinguish new page content from a genuinely stalled listing.
    """
    from core.ads import valid_ad

    seen = seen if seen is not None else set()
    accepted, observed = [], 0
    for item in items or []:
        if isinstance(item, str):
            url, text = item, ""
        elif isinstance(item, dict):
            url, text = item.get("url", item.get("href", "")), item.get("text", "")
        else:
            continue
        clean = str(url).split("?")[0].split("#")[0]
        if not valid_ad(clean) or clean in seen:
            continue
        seen.add(clean)
        observed += 1
        if not matches_keywords(text, include_keywords, exclude_keywords):
            continue
        accepted.append(clean)
        if limit is not None and len(accepted) >= limit:
            break
    return accepted, observed
