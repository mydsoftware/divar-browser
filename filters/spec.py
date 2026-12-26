"""Validated, serializable filter specifications for saved Divar searches."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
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
    category_node_id = str(data.get("category_node_id", "")).strip()
    category_city = str(data.get("category_city", "")).strip().lower()
    category_title = " ".join(str(data.get("category_title", "")).split()).strip()
    raw_breadcrumb = data.get("category_breadcrumb", [])
    if category_node_id:
        # Catalog IDs are separate from the legacy static registry namespace.
        if category_city != "dezful" or not category_node_id.startswith("dezful.") or len(category_node_id) > 180:
            raise ValueError("شناسه دسته‌بندی کاتالوگ معتبر نیست.")
        if not category_title or len(category_title) > 120:
            raise ValueError("عنوان دسته‌بندی انتخاب‌شده معتبر نیست.")
        if not isinstance(raw_breadcrumb, list) or not raw_breadcrumb or len(raw_breadcrumb) > 12:
            raise ValueError("مسیر دسته‌بندی انتخاب‌شده معتبر نیست.")
        breadcrumb = [" ".join(str(part).split()).strip() for part in raw_breadcrumb]
        if any(not part or len(part) > 120 for part in breadcrumb) or breadcrumb[-1] != category_title:
            raise ValueError("مسیر دسته‌بندی با عنوان انتخاب‌شده تطابق ندارد.")
        # Resolve the submitted identity against the bundled, verified catalog.
        # The client cannot pair an arbitrary /s/ URL with a fabricated category ID.
        from categories.explorer import category_path, load_city_catalog
        try:
            catalog_root = Path(__file__).resolve().parents[1]
            catalog = load_city_catalog(catalog_root, category_city)
            node = next(item for item in catalog.get("nodes", []) if item.get("id") == category_node_id)
            canonical_path = [item.get("title", "") for item in category_path(catalog, category_node_id)]
        except (OSError, ValueError, KeyError, StopIteration) as exc:
            raise ValueError("دسته انتخاب‌شده در کاتالوگ نصب‌شده وجود ندارد.") from exc
        if node.get("verified") is not True or node.get("url") != search_url:
            raise ValueError("نشانی یا وضعیت تأیید دسته با کاتالوگ تطابق ندارد.")
        if node.get("title") != category_title or canonical_path != breadcrumb:
            raise ValueError("شناسه، عنوان و مسیر دسته‌بندی با کاتالوگ تطابق ندارند.")
        category_id = ""
        subcategory_id = ""
        category_fields = {}
    else:
        category_id = str(data.get("category_id", "real_estate")).strip()
        subcategory_id = str(data.get("subcategory_id", "residential_sale")).strip()
        validate_category_selection(category_id, subcategory_id)
        category_fields = normalize_filter_values(category_id, data.get("category_fields", {}))
        category_city = ""
        category_title = ""
        breadcrumb = []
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
        "category_node_id": category_node_id,
        "category_city": category_city,
        "category_title": category_title,
        "category_breadcrumb": breadcrumb,
        "include_keywords": include,
        "exclude_keywords": exclude,
    }


def filter_snapshot(data):
    """Return a JSON-safe immutable-in-practice snapshot of a filter."""
    return deepcopy(normalize_filter_spec(data))
