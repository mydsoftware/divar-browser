"""CLI: python -m categories.discover --city dezful"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from browser.manager import BrowserManager
from categories.catalog import save_catalog
from categories.discovery import CategoryDiscovery


ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="استخراج بازگشتی دسته‌بندی‌های قابل مشاهده دیوار با Chrome و Playwright"
    )
    parser.add_argument("--city", default="dezful", help="شناسه لاتین شهر؛ پیش‌فرض dezful")
    parser.add_argument("--profile-dir", default=str(ROOT / "chrome_profile"),
                        help="مسیر پروفایل Chrome موجود")
    parser.add_argument("--output", default=str(ROOT / "categories/catalogs/dezful.json"),
                        help="مسیر فایل JSON خروجی")
    parser.add_argument("--max-pages", type=int, default=500)
    parser.add_argument("--max-depth", type=int, default=6)
    parser.add_argument("--delay", type=float, default=1.0,
                        help="فاصله حداقلی بین صفحات بر حسب ثانیه")
    parser.add_argument("--headless", action="store_true")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    start_url = f"https://divar.ir/s/{args.city}"
    try:
        with BrowserManager(
            args.profile_dir, channel="chrome", headless=args.headless,
            viewport={"width": 1365, "height": 900}, args=["--start-maximized"],
        ) as browser:
            result = CategoryDiscovery(
                browser.page, args.city, max_pages=args.max_pages,
                max_depth=args.max_depth, delay_seconds=args.delay,
            ).run(start_url)
        output = save_catalog(result, args.output)
        print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
        print(f"خروجی: {output}")
        if result["stopped_reason"] == "http_429":
            print("استخراج به علت HTTP 429 متوقف شد؛ درخواست مجدد انجام نشد.", file=sys.stderr)
            return 2
        if not result["complete"]:
            print("کاتالوگ ناقص است؛ failures و stopped_reason را بررسی کنید.", file=sys.stderr)
            return 1
        return 0
    except Exception as exc:
        print(f"خطا در کشف دسته‌بندی‌ها: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
