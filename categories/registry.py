"""Extensible category and category-specific field registry.

The registry is metadata only: it never guesses Divar URL parameters.
"""
from __future__ import annotations

from copy import deepcopy


CATEGORIES = {
    "real_estate": {
        "label": "املاک",
        "subcategories": {
            "residential_sale": "فروش مسکونی",
            "residential_rent": "اجاره مسکونی",
            "commercial": "تجاری و اداری",
            "land": "زمین و کلنگی",
        },
        "fields": [
            {"id": "deal_type", "label": "نوع معامله", "type": "select",
             "options": {"sale": "فروش", "rent": "اجاره"}},
            {"id": "property_type", "label": "نوع ملک", "type": "select",
             "options": {"apartment": "آپارتمان", "house": "خانه و ویلا", "land": "زمین", "office": "اداری"}},
            {"id": "price_min", "label": "حداقل قیمت", "type": "number"},
            {"id": "price_max", "label": "حداکثر قیمت", "type": "number"},
            {"id": "area_min", "label": "حداقل متراژ", "type": "number"},
            {"id": "area_max", "label": "حداکثر متراژ", "type": "number"},
            {"id": "rooms", "label": "تعداد اتاق", "type": "select",
             "options": {"0": "بدون اتاق", "1": "۱", "2": "۲", "3": "۳", "4+": "۴ یا بیشتر"}},
            {"id": "document_status", "label": "وضعیت سند", "type": "select",
             "options": {"official": "رسمی", "contract": "قولنامه‌ای", "other": "سایر"}},
        ],
    },
    "vehicle": {
        "label": "خودرو",
        "subcategories": {"car": "سواری", "motorcycle": "موتورسیکلت", "heavy": "سنگین"},
        "fields": [
            {"id": "brand", "label": "برند", "type": "text"},
            {"id": "model", "label": "مدل", "type": "text"},
            {"id": "year_min", "label": "حداقل سال ساخت", "type": "number"},
            {"id": "year_max", "label": "حداکثر سال ساخت", "type": "number"},
            {"id": "price_min", "label": "حداقل قیمت", "type": "number"},
            {"id": "price_max", "label": "حداکثر قیمت", "type": "number"},
            {"id": "gearbox", "label": "گیربکس", "type": "select",
             "options": {"manual": "دنده‌ای", "automatic": "اتوماتیک"}},
            {"id": "mileage_max", "label": "حداکثر کارکرد", "type": "number"},
        ],
    },
    "mobile": {
        "label": "موبایل و تبلت",
        "subcategories": {"mobile": "موبایل", "tablet": "تبلت", "accessory": "لوازم جانبی"},
        "fields": [
            {"id": "brand", "label": "برند", "type": "text"},
            {"id": "model", "label": "مدل", "type": "text"},
            {"id": "storage", "label": "حافظه", "type": "select",
             "options": {"64": "۶۴ گیگابایت", "128": "۱۲۸ گیگابایت", "256": "۲۵۶ گیگابایت", "512": "۵۱۲ گیگابایت"}},
            {"id": "condition", "label": "وضعیت", "type": "select",
             "options": {"new": "نو", "used": "کارکرده"}},
            {"id": "price_min", "label": "حداقل قیمت", "type": "number"},
            {"id": "price_max", "label": "حداکثر قیمت", "type": "number"},
        ],
    },
    "employment": {
        "label": "استخدام و کاریابی",
        "subcategories": {"job": "جویای کار", "recruitment": "استخدام نیرو", "service": "خدمات"},
        "fields": [
            {"id": "job_title", "label": "عنوان شغل", "type": "text"},
            {"id": "employment_type", "label": "نوع همکاری", "type": "select",
             "options": {"full_time": "تمام‌وقت", "part_time": "پاره‌وقت", "project": "پروژه‌ای", "remote": "دورکاری"}},
            {"id": "salary_min", "label": "حداقل حقوق", "type": "number"},
            {"id": "salary_max", "label": "حداکثر حقوق", "type": "number"},
            {"id": "experience", "label": "سابقه کار", "type": "select",
             "options": {"none": "بدون سابقه", "1-3": "۱ تا ۳ سال", "3+": "بیش از ۳ سال"}},
            {"id": "education", "label": "تحصیلات", "type": "text"},
        ],
    },
    "goods": {
        "label": "کالا و لوازم",
        "subcategories": {"home": "خانه و آشپزخانه", "digital": "لوازم دیجیتال", "other": "سایر کالاها"},
        "fields": [
            {"id": "title", "label": "نام کالا", "type": "text"},
            {"id": "brand", "label": "برند", "type": "text"},
            {"id": "condition", "label": "وضعیت", "type": "select",
             "options": {"new": "نو", "used": "کارکرده"}},
            {"id": "price_min", "label": "حداقل قیمت", "type": "number"},
            {"id": "price_max", "label": "حداکثر قیمت", "type": "number"},
        ],
    },
}


def list_categories():
    """Return category identifiers and display labels in registry order."""
    return [(key, value["label"]) for key, value in CATEGORIES.items()]


def get_category(category_id):
    """Return a defensive copy of one category definition."""
    if category_id not in CATEGORIES:
        raise ValueError(f"Unknown category: {category_id}")
    return deepcopy(CATEGORIES[category_id])


def list_subcategories(category_id):
    return list(get_category(category_id)["subcategories"].items())


def get_fields(category_id):
    return get_category(category_id)["fields"]


def validate_category_selection(category_id, subcategory_id):
    category = get_category(category_id)
    if subcategory_id not in category["subcategories"]:
        raise ValueError(f"Unknown subcategory {subcategory_id!r} for {category_id!r}")
    return True


def normalize_filter_values(category_id, values):
    """Keep only declared fields, trim strings, and reject malformed non-empty numbers."""
    fields = {field["id"]: field for field in get_fields(category_id)}
    normalized = {}
    for key, raw_value in (values or {}).items():
        if key not in fields or raw_value is None:
            continue
        value = str(raw_value).strip()
        if not value:
            continue
        field = fields[key]
        if field["type"] == "number":
            try:
                number = int(value)
            except ValueError as exc:
                raise ValueError(f"{field['label']}: مقدار باید عدد صحیح باشد.") from exc
            if number < 0:
                raise ValueError(f"{field['label']}: مقدار نمی‌تواند منفی باشد.")
            value = str(number)
        elif field["type"] == "select" and value not in field["options"]:
            raise ValueError(f"{field['label']}: گزینه انتخاب‌شده معتبر نیست.")
        normalized[key] = value
    for lower, upper in (
        ("price_min", "price_max"), ("area_min", "area_max"),
        ("year_min", "year_max"), ("salary_min", "salary_max"),
    ):
        if lower in normalized and upper in normalized:
            if int(normalized[lower]) > int(normalized[upper]):
                raise ValueError(f"{lower} نباید از {upper} بزرگ‌تر باشد.")
    return normalized


def category_settings(category_id, subcategory_id, filter_sets):
    """Build isolated, validated category settings for profile configuration."""
    validate_category_selection(category_id, subcategory_id)
    safe_sets = {}
    for key, values in (filter_sets or {}).items():
        if key in CATEGORIES:
            safe_sets[key] = normalize_filter_values(key, values)
    return {
        "category_id": category_id,
        "subcategory_id": subcategory_id,
        "category_filter_sets": safe_sets,
    }
