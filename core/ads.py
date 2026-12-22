"""Pure URL validation and listing collection rules."""
from __future__ import annotations

from urllib.parse import urlparse

def valid_ad(url):
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return (
        p.scheme in ("http", "https")
        and (host == "divar.ir" or host.endswith(".divar.ir"))
        and p.path.startswith("/v/")
    )


def identifier(url):
    return urlparse(url).path.rstrip("/").split("/")[-1]


def parse_collection_limit(value):
    """Accept any positive integer target; do not impose the old nine-ad ceiling."""
    try:
        limit = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("تعداد آگهی باید یک عدد صحیح مثبت باشد.") from None
    if limit < 1:
        raise ValueError("تعداد آگهی باید حداقل ۱ باشد.")
    return limit

def responsive_column_count(width, breakpoint=620):
    """Use a single-column action layout when the available width is narrow."""
    return 1 if int(width) < breakpoint else 2

def collect_unique_ad_urls(links, seen=None, limit=None):
    """Normalize visible Divar links and return only new unique ad URLs."""
    seen = seen if seen is not None else set()
    if limit is not None and limit <= 0:
        return []
    collected = []
    for link in links:
        clean = str(link).split("?")[0].split("#")[0]
        if valid_ad(clean) and clean not in seen:
            seen.add(clean)
            collected.append(clean)
            if limit is not None and len(collected) >= limit:
                break
    return collected


def should_finish_collection(found_count, limit, at_bottom, no_growth, bottom_no_growth,
                             max_no_growth=6, bottom_confirmations=2):
    """Bound collection when the target is met or the listing has genuinely stopped growing."""
    if found_count >= limit:
        return True
    if no_growth >= max_no_growth:
        return True
    return bool(at_bottom and bottom_no_growth >= bottom_confirmations)


def is_divar_rate_limit_response(response):
    """Return True only for HTTP 429 responses originating from a Divar host."""
    try:
        host = (urlparse(response.url).hostname or "").lower()
        return response.status == 429 and (host == "divar.ir" or host.endswith(".divar.ir"))
    except (AttributeError, TypeError, ValueError):
        return False
