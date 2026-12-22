"""Validated, serializable filter specifications for saved Divar searches."""
from __future__ import annotations

from copy import deepcopy
from urllib.parse import urlparse

from categories import normalize_filter_values, validate_category_selection


def _term_key(value):
    return " ".join(
        str(value).casefold().replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").split()
    )


def _terms(value, label):
    if isinstance(value, str):
        raw = value.replace("،", "\n").replace(",", "\n").splitlines()
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raise ValueError(f"{label}: قالب واژه‌ها معتبر نیست.")
    result, seen = [], set()
    for item in raw:
        term = " ".join(str(item).split()).strip()
        if not term:
            continue
        if len(term) > 60:
            raise ValueError(f"{label}: هر عبارت حداکثر ۶۰ نویسه باشد.")
        key = _term_key(term)
        if key not in seen:
            seen.add(key)
            result.append(term)
    if len(result) > 50:
        raise ValueError(f"{label}: حداکثر ۵۰ عبارت مجاز است.")
    return result


def validate_search_url(value):
    """Accept an explicit Divar search/listing URL; never synthesize query parameters."""
    raw = str(value or "").strip()
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme not in ("http", "https")
        or not (host == "divar.ir" or host.endswith(".divar.ir"))
        or not parsed.path.startswith("/s/")
        or parsed.username or parsed.password or parsed.port is not None
    ):
        raise ValueError("لینک جست‌وجو باید یک نشانی معتبر از صفحه جست‌وجوی دیوار با مسیر /s/ باشد.")
    return raw


def normalize_filter_spec(data):
    """Validate a complete saved-filter payload and return a detached normalized copy."""
    if not isinstance(data, dict):
        raise ValueError("ساختار فیلتر معتبر نیست.")
    name = " ".join(str(data.get("name", "")).split()).strip()
    if not name or len(name) > 80:
        raise ValueError("نام فیلتر باید بین ۱ تا ۸۰ نویسه باشد.")
    search_url = validate_search_url(data.get("search_url", data.get("group_url", "")))
    city = " ".join(str(data.get("city", "")).split()).strip()
    neighborhood = " ".join(str(data.get("neighborhood", "")).split()).strip()
    if len(city) > 80 or len(neighborhood) > 100:
        raise ValueError("طول نام شهر یا محله بیش از حد مجاز است.")
    try:
        target = int(str(data.get("target_count", 10)).strip())
    except (TypeError, ValueError):
        raise ValueError("تعداد هدف باید عدد صحیح مثبت باشد.") from None
    if target < 1:
        raise ValueError("تعداد هدف باید حداقل ۱ باشد.")
    category_id = str(data.get("category_id", "real_estate")).strip()
    subcategory_id = str(data.get("subcategory_id", "residential_sale")).strip()
    validate_category_selection(category_id, subcategory_id)
    category_fields = normalize_filter_values(
        category_id, data.get("category_fields", {})
    )
    include = _terms(data.get("include_keywords", []), "واژه‌های شامل")
    exclude = _terms(data.get("exclude_keywords", []), "واژه‌های مستثنا")
    overlap = {_term_key(term) for term in include} & {_term_key(term) for term in exclude}
    if overlap:
        raise ValueError("یک عبارت نمی‌تواند هم‌زمان در فهرست شامل و مستثنا باشد.")
    return {
        "name": name,
        "search_url": search_url,
        "city": city,
        "neighborhood": neighborhood,
        "target_count": target,
        "category_id": category_id,
        "subcategory_id": subcategory_id,
        "category_fields": category_fields,
        "include_keywords": include,
        "exclude_keywords": exclude,
    }


def filter_snapshot(data):
    """Return a JSON-safe immutable-in-practice snapshot of a filter."""
    return deepcopy(normalize_filter_spec(data))
