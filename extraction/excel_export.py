"""Profile-scoped Excel export for extracted Divar ad details."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


HEADERS = (
    "شناسه پروفایل",
    "نام پروفایل",
    "کلمه کلیدی",
    "زمان استخراج",
    "شناسه آگهی",
    "عنوان آگهی",
    "قیمت",
    "قیمت هر متر",
    "واحد پول",
    "موقعیت",
    "شماره تماس آگهی‌دهنده",
    "وضعیت استخراج شماره",
    "توضیحات",
    "ویژگی‌ها",
    "تصاویر",
    "هشدارها",
    "نوع داده",
    "لینک آگهی",
)

COLUMN_WIDTHS = (18, 22, 20, 28, 22, 42, 18, 18, 14, 28, 24, 22, 60, 42, 48, 42, 24, 58)


class ExcelExportError(RuntimeError):
    """Raised when an existing workbook cannot safely be updated."""


def _json_cell(value):
    if value in (None, "", [], {}):
        return ""
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _safe_cell(value):
    """Prevent untrusted scraped strings from becoming Excel formulas."""
    if value is None:
        return ""
    if not isinstance(value, str):
        return value
    value = value.replace("\x00", "")
    if value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def record_to_row(record, *, profile_id, profile_name, keyword):
    values = (
        profile_id,
        profile_name,
        keyword,
        record.get("extracted_at", ""),
        record.get("ad_id", ""),
        record.get("title", ""),
        record.get("price", ""),
        record.get("price_per_meter", ""),
        record.get("currency", ""),
        record.get("location", ""),
        record.get("phone", ""),
        record.get("phone_status", ""),
        record.get("description", ""),
        _json_cell(record.get("attributes")),
        _json_cell(record.get("image_urls")),
        _json_cell(record.get("warnings")),
        _json_cell(record.get("schema_types")),
        record.get("url", ""),
    )
    row = [_safe_cell(value) for value in values]
    # Phone numbers must remain text; Excel must not strip leading zeroes or
    # reinterpret an international prefix as a numeric/formula value.
    row[10] = str(record.get("phone") or "")
    return row


def export_records(records, output_path, *, profile_id, profile_name, keyword=""):
    """Append new ads and update existing ad IDs in one profile's workbook."""
    if not records:
        raise ValueError("هیچ رکوردی برای خروجی Excel وجود ندارد.")
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if output_path.exists():
        try:
            workbook = load_workbook(output_path)
        except Exception as exc:
            raise ExcelExportError(f"فایل Excel موجود قابل باز کردن نیست: {exc}") from exc
        sheet = workbook["آگهی‌ها"] if "آگهی‌ها" in workbook.sheetnames else workbook.active
        if sheet.max_row == 1 and all(sheet.cell(1, col).value is None for col in range(1, sheet.max_column + 1)):
            sheet.delete_rows(1, sheet.max_row)
    else:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "آگهی‌ها"

    existing_headers = tuple(sheet.cell(1, col).value for col in range(1, len(HEADERS) + 1))
    if sheet.max_row > 1 and existing_headers != HEADERS:
        raise ExcelExportError("ساختار ستون‌های فایل Excel با نسخه فعلی سازگار نیست.")
    if sheet.max_row == 1 and existing_headers != HEADERS:
        sheet.delete_rows(1, 1)
    if sheet.cell(1, 1).value is None:
        for column, header in enumerate(HEADERS, start=1):
            sheet.cell(row=1, column=column, value=header)

    rows_by_id = {}
    for row_index in range(2, sheet.max_row + 1):
        ad_id = sheet.cell(row_index, 5).value
        if ad_id:
            rows_by_id[str(ad_id)] = row_index

    added = 0
    updated = 0
    for record in records:
        ad_id = str(record.get("ad_id") or "").strip()
        if not ad_id:
            continue
        row = record_to_row(
            record,
            profile_id=profile_id,
            profile_name=profile_name,
            keyword=keyword,
        )
        if ad_id in rows_by_id:
            row_index = rows_by_id[ad_id]
            updated += 1
        else:
            row_index = sheet.max_row + 1
            rows_by_id[ad_id] = row_index
            added += 1
        for column, value in enumerate(row, start=1):
            cell = sheet.cell(row=row_index, column=column, value=value)
            cell.alignment = Alignment(vertical="top", horizontal="right", wrap_text=column in (6, 13, 14, 15, 16))
            if column == 11:
                cell.number_format = "@"
            if column == 18 and isinstance(value, str) and value.startswith(("http://", "https://")):
                cell.hyperlink = value
                cell.style = "Hyperlink"

    header_fill = PatternFill(fill_type="solid", fgColor="243B53")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.freeze_panes = "A2"
    sheet.sheet_view.rightToLeft = True
    sheet.auto_filter.ref = sheet.dimensions
    sheet.row_dimensions[1].height = 34
    for index, width in enumerate(COLUMN_WIDTHS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    temporary_path = None
    try:
        with NamedTemporaryFile(
            prefix=output_path.stem + ".",
            suffix=".tmp.xlsx",
            dir=output_path.parent,
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
        workbook.save(temporary_path)
        workbook.close()
        temporary_path.replace(output_path)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise
    return {"path": output_path, "added": added, "updated": updated, "total": len(rows_by_id)}
