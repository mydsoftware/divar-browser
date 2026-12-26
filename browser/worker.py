"""Background browser workflow. No UI or SQLite details leak into Tkinter."""
from __future__ import annotations

import json
import queue
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from core.events import AppEvent
from core.ads import (
    collect_unique_ad_urls,
    identifier,
    is_divar_rate_limit_response,
    parse_collection_limit,
    should_finish_collection,
    valid_ad,
)
from core.settings import write_config
from core.ports import Clock
from core.paths import AppPaths
from database.history import HistoryRepository as History
from messaging.consent import (
    clear_authorized_ad_ids,
    is_authorized_ad,
    save_extracted_ad_ids,
)
from messaging.selectors import (
    CHAT_BUTTON_NAME,
    CHAT_URL_PATTERN,
    MESSAGE_COMPOSER_SELECTOR,
    SEND_BUTTON_NAME,
)
from browser.manager import BrowserManager
from platform_adapters.windows_playwright import WindowsPlaywrightAdapter
from browser.dom import (
    _LISTING_STATE_JS,
    _SCROLL_LISTING_JS,
    _WAIT_FOR_NEW_LINK_JS,
)
from filters.engine import collect_matching_ad_items
from filters.spec import normalize_filter_spec
from extraction.detail import extract_detail_payload
from extraction.listing import normalize_listing_items
from extraction.repository import DetailRepository
from extraction.excel_export import export_records

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "divar_assistant.db"

# Saved-filter scans stay bounded when a virtualized listing keeps growing.
FILTER_MAX_SCROLLS = 12
FILTER_MAX_NO_GROWTH = 3
FILTER_WAIT_FOR_CONTENT_MS = 2200

class _SystemClock:
    def now(self):
        return datetime.now(timezone.utc)


class BrowserWorker:
    def __init__(self, events, commands, decisions, config, *,
                 browser_manager_factory=None, history_factory=None, clock: Clock | None=None):
        self.events, self.commands, self.decisions, self.config = events, commands, decisions, config
        self.browser_manager_factory = browser_manager_factory or WindowsPlaywrightAdapter
        self.history_factory = history_factory or History
        self.clock = clock or _SystemClock()
        self.stop_event = threading.Event()
        self.page = None
        self.ads = []
        self.history = None
        self.processing = False
        self.rate_limited = threading.Event()
        self.collecting = False
        self.active_keyword = ""

    def emit(self, kind, value=None):
        self.events.put(AppEvent(kind, value))

    def run(self):
        try:
            # SQLite connection must be created, used, and closed in this worker thread.
            data_root = self.config.get("_data_root")
            default_db = AppPaths.from_root(data_root).profile().database if data_root else DB
            self.history = self.history_factory(self.config.get("_db_path", default_db))
            data_root = self.config.get("_data_root")
            default_profile = (
                AppPaths.from_root(data_root).profile().browser_profile
                if data_root else ROOT / self.config.get("profile_dir", "chrome_profile")
            )
            profile = Path(self.config.get("_profile_dir") or default_profile)
            profile.mkdir(parents=True, exist_ok=True)
            with self.browser_manager_factory(
                str(profile), channel=self.config.get("_browser_channel", "chrome"), headless=self.config.get("_headless", False),
                viewport={"width": 1365, "height": 900}, args=["--start-maximized"]
            ) as browser:
                self.page = browser.page
                self.page.on("response", self._on_response)
                self.page.goto(self.config["group_url"], wait_until="domcontentloaded", timeout=60000)
                self.emit("status", "Chrome باز شد. در صورت نیاز وارد دیوار شوید؛ سپس جمع‌آوری آگهی‌ها را بزنید.")
                while not self.stop_event.is_set():
                    try:
                        cmd = self.commands.get(timeout=0.25)
                    except queue.Empty:
                        continue

                    if cmd[0] in {"collect", "extract_details", "run_filter", "keyword_search"}:
                        self.emit("operation_started", {"command": cmd[0]})

                    if cmd[0] == "diagnose":
                        self.inspect_dom()
                    elif cmd[0] == "collect":
                        requested_limit = cmd[1] if len(cmd) > 1 else None
                        self.collect(requested_limit)
                    elif cmd[0] == "run_filter":
                        try:
                            spec = normalize_filter_spec(cmd[1])
                            if self.rate_limited.is_set():
                                self.emit("collection_stopped", "http_429")
                                continue
                            self.config["group_url"] = spec["search_url"]
                            self.config["max_ads_per_run"] = spec["target_count"]
                            self.config["_active_filter_spec"] = spec
                            self.emit("status", f"در حال باز کردن جست‌وجوی «{spec['name']}»...")
                            self.page.goto(
                                spec["search_url"], wait_until="domcontentloaded", timeout=60000
                            )
                            if self.rate_limited.is_set():
                                self.config.pop("_active_filter_spec", None)
                                self.emit("collection_stopped", "http_429")
                            elif self.stop_event.is_set():
                                self.config.pop("_active_filter_spec", None)
                                self.emit("collection_stopped", "user")
                            else:
                                collected = self.collect(spec["target_count"])
                                if collected and self.ads and not self.stop_event.is_set() and not self.rate_limited.is_set():
                                    self.emit("status", f"جمع‌آوری {len(self.ads)} آگهی کامل شد؛ استخراج جزئیات آغاز می‌شود.")
                                    self.extract_details()
                        except Exception as exc:
                            self.config.pop("_active_filter_spec", None)
                            self.emit("error", f"فیلتر اجرا نشد: {exc}")
                    elif cmd[0] == "keyword_search":
                        self.search_by_keyword(cmd[1])
                    elif cmd[0] == "extract_details":
                        self.extract_details()
                    elif cmd[0] == "process":
                        if not self.processing:
                            self.processing = True
                            try:
                                self.process_all()
                            finally:
                                self.processing = False
                    elif cmd[0] == "process_one":
                        if not self.processing:
                            self.processing = True
                            try:
                                self.process_one(cmd[1])
                            finally:
                                self.processing = False
                    elif cmd[0] == "process_urls":
                        if not self.processing:
                            self.processing = True
                            try:
                                self.process_urls(cmd[1])
                            finally:
                                self.processing = False
                    elif cmd[0] == "stop":
                        self.stop_event.set()
        except Exception as exc:
            self.emit("error", str(exc))
        finally:
            if self.history is not None:
                self.history.close()
                self.history = None
            self.emit("status", "برنامه متوقف شد.")

    def _on_response(self, response):
        if is_divar_rate_limit_response(response):
            self.rate_limited.set()

    def _read_listing_state(self):
        return self.page.evaluate(_LISTING_STATE_JS)

    def _scroll_listing(self):
        return self.page.evaluate(_SCROLL_LISTING_JS)

    def collect(self, requested_limit=None):
        active_filter = self.config.pop("_active_filter_spec", {}) or {}
        seen, found = set(), []
        try:
            clear_authorized_ad_ids(self.config.get("_authorized_ad_ids_file"))
        except RuntimeError as exc:
            self.emit("error", str(exc))
            return False
        save_extracted_ad_ids(found, self.config.get("_extracted_ids_file"))
        self.collecting = True
        try:
            limit = parse_collection_limit(
                requested_limit
                if requested_limit is not None
                else self.config.get("max_ads_per_run", 10)
            )
            configured_max_scrolls = max(1, min(500, int(self.config.get("max_scrolls", 100))))
            is_filter_run = bool(active_filter)
            max_scrolls = (
                min(configured_max_scrolls, FILTER_MAX_SCROLLS)
                if is_filter_run else configured_max_scrolls
            )
            self.config["max_ads_per_run"] = limit
            # Preserve the user's normal-collection setting; the filter cap is runtime-only.
            self.config["max_scrolls"] = configured_max_scrolls
            write_config(self.config, self.config.get("_config_path"))
            if self.rate_limited.is_set():
                self.emit("status", "دیوار پاسخ HTTP 429 داده است؛ برای رعایت محدودیت، استخراج متوقف شد.")
                self.emit("collection_stopped", "http_429")
                return False

            include_keywords = active_filter.get("include_keywords", [])
            exclude_keywords = active_filter.get("exclude_keywords", [])
            self.emit("status", "در حال پیمایش فهرست آگهی‌ها...")
            no_growth = 0
            bottom_no_growth = 0
            stopped_by_user = False
            stopped_by_rate_limit = False

            for _ in range(max_scrolls):
                if self.stop_event.is_set():
                    stopped_by_user = True
                    break
                if self.rate_limited.is_set():
                    stopped_by_rate_limit = True
                    break

                state = self._read_listing_state()
                items = state.get("items") or []
                # Some page states or compatible collectors may expose links before
                # card metadata. Never discard valid hrefs merely because items is empty.
                if not items:
                    items = state.get("links", [])
                items = normalize_listing_items(items)
                matching, observed = collect_matching_ad_items(
                    items, seen, limit - len(found),
                    include_keywords, exclude_keywords,
                )
                found.extend(matching)
                grew = observed > 0
                save_extracted_ad_ids(found, self.config.get("_extracted_ids_file"))

                no_growth = 0 if grew else no_growth + 1
                if state.get("atBottom") and not grew:
                    bottom_no_growth += 1
                elif grew or not state.get("atBottom"):
                    bottom_no_growth = 0

                if (
                    (is_filter_run and no_growth >= FILTER_MAX_NO_GROWTH)
                    or should_finish_collection(
                        len(found), limit, bool(state.get("atBottom")),
                        no_growth, bottom_no_growth
                    )
                ):
                    break

                scroll_state = self._scroll_listing()
                if self.rate_limited.is_set():
                    stopped_by_rate_limit = True
                    break

                # Wait for new DOM content instead of relying only on a fixed sleep.
                try:
                    self.page.wait_for_function(
                        _WAIT_FOR_NEW_LINK_JS,
                        arg=list(seen),
                        timeout=(
                            FILTER_WAIT_FOR_CONTENT_MS if is_filter_run else 2200
                        ),
                    )
                except PlaywrightTimeoutError:
                    pass
                self.page.wait_for_timeout(250)

                if not scroll_state.get("moved") and scroll_state.get("atBottom"):
                    bottom_no_growth += 1
                    if should_finish_collection(
                        len(found), limit, True, no_growth, bottom_no_growth
                    ):
                        break

            if self.stop_event.is_set():
                stopped_by_user = True
            if self.rate_limited.is_set():
                stopped_by_rate_limit = True

            self.ads = found[:limit]
            save_extracted_ad_ids(self.ads, self.config.get("_extracted_ids_file"))
            self.emit("ads", self.ads)

            if stopped_by_rate_limit:
                self.emit("status", f"به دلیل دریافت HTTP 429، استخراج بدون تلاش مجدد متوقف شد؛ {len(self.ads)} آگهی ذخیره شد.")
                self.emit("collection_stopped", "http_429")
                return False
            elif stopped_by_user:
                self.emit("status", f"استخراج به درخواست کاربر متوقف شد؛ {len(self.ads)} آگهی ذخیره شد.")
                self.emit("collection_stopped", "user")
                return False
            else:
                self.emit("status", f"{len(self.ads)} آگهی پیدا شد؛ برای تأیید فهرست رضایت، پیام تأیید را بررسی کنید.")
                self.emit("collection_complete", len(self.ads))
                return True
        except Exception as exc:
            save_extracted_ad_ids(found, self.config.get("_extracted_ids_file"))
            self.ads = found[:limit] if "limit" in locals() else found
            self.emit("ads", self.ads)
            self.emit("error", f"خطا در جمع‌آوری: {exc}")
            return False
        finally:
            self.collecting = False

    def _configured_city_search_url(self):
        """Build the city landing URL from the configured Divar search URL."""
        from urllib.parse import urlsplit

        configured_url = str(self.config.get("group_url") or "").strip()
        if not configured_url:
            raise RuntimeError(
                "شهر جستجو مشخص نیست؛ ابتدا یک آدرس آگهی/گروه از شهر موردنظر را در فرم فعلی تنظیم کنید."
            )
        parsed = urlsplit(configured_url)
        host = (parsed.hostname or "").lower()
        parts = [part for part in parsed.path.split("/") if part]
        if (
            parsed.scheme not in ("http", "https")
            or not (host == "divar.ir" or host.endswith(".divar.ir"))
            or len(parts) < 2
            or parts[0] != "s"
            or not parts[1]
        ):
            raise RuntimeError(
                "شهر از تنظیمات فعلی قابل تشخیص نیست. آدرس گروه باید از نوع "
                "https://divar.ir/s/<city>/... باشد."
            )
        return f"https://divar.ir/s/{parts[1]}"

    def search_by_keyword(self, request):
        """Search in the already-open city listing by pressing Enter, then extract."""
        self.active_keyword = str(request.get("keyword") or "").strip()
        from extraction.search import normalize_keyword_request

        try:
            spec = normalize_keyword_request(request)
            if self.page is None:
                raise RuntimeError("مرورگر آماده نیست.")
            if self.rate_limited.is_set():
                self.emit("collection_stopped", "http_429")
                return

            # BrowserWorker.run() opens config['group_url'] before processing commands.
            # Keep that city/category page; only fall back to its city landing page if needed.
            current_url = str(self.page.url or "")
            self.emit("status", f"در حال جستجوی «{spec['keyword']}» در کادر اصلی دیوار...")
            if "/s/" not in current_url:
                city_url = self._configured_city_search_url()
                self.emit("status", f"در حال باز کردن صفحه شهر برای جستجوی «{spec['keyword']}»...")
                self.page.goto(city_url, wait_until="domcontentloaded", timeout=60000)

            self.page.wait_for_function(
                """() => {
                    const el = document.querySelector(
                        'input[name="search"][placeholder="جستجو در همهٔ آگهی‌ها"]'
                    ) || document.querySelector('input[name="search"]');
                    if (!el) return false;
                    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 &&
                        s.display !== 'none' && s.visibility !== 'hidden' &&
                        !el.disabled;
                }""",
                timeout=15000,
            )
            exact = self.page.locator(
                'input[name="search"][placeholder="جستجو در همهٔ آگهی‌ها"]'
            )
            candidates = exact if exact.count() else self.page.locator('input[name="search"]')
            visible = []
            for index in range(candidates.count()):
                item = candidates.nth(index)
                try:
                    if item.is_visible() and item.is_enabled():
                        visible.append(item)
                except Exception:
                    continue
            if len(visible) != 1:
                raise RuntimeError(
                    "کادر جستجوی آگهی دیوار با مشخصات input[name='search'] "
                    "به‌صورت یکتا و قابل مشاهده پیدا نشد."
                )

            before_url = self.page.url
            before_links = self._read_listing_state().get("links", [])
            visible[0].fill(spec["keyword"], timeout=10000)
            if self.stop_event.is_set():
                self.emit("collection_stopped", "user")
                return
            if self.rate_limited.is_set():
                self.emit("collection_stopped", "http_429")
                return

            # Submit the entered keyword directly; autocomplete selection is not required.
            visible[0].press("Enter", timeout=10000)
            self.emit(
                "status",
                f"کلید Enter برای جستجوی «{spec['keyword']}» زده شد؛ منتظر نتایج هستم..."
            )
            try:
                self.page.wait_for_function(
                    """({url, links}) => {
                        if (location.href !== url) return true;
                        const normalize = value => value.split('?')[0].split('#')[0];
                        const current = Array.from(document.querySelectorAll('a[href*="/v/"]'))
                            .map(a => normalize(a.href));
                        const known = links.map(normalize);
                        return current.length > 0 &&
                            (current.length !== known.length ||
                             current.some((href, i) => href !== known[i]));
                    }""",
                    arg={"url": before_url, "links": before_links},
                    timeout=20000,
                )
            except PlaywrightTimeoutError as exc:
                raise RuntimeError(
                    "پس از فشردن Enter، تغییر URL یا بارگذاری نتایج جدید تأیید نشد؛ "
                    "برای جلوگیری از استخراج صفحه قبلی، عملیات متوقف شد."
                ) from exc

            if self.rate_limited.is_set():
                self.emit("collection_stopped", "http_429")
                return
            self.config["message"] = spec["message"] or self.config.get("message", "سلام")
            self.config["max_ads_per_run"] = spec["target_count"]
            self.emit("status", f"نتایج جستجو آماده شد؛ جمع‌آوری حداکثر {spec['target_count']} آگهی آغاز می‌شود.")
            collected = self.collect(spec["target_count"])
            if collected and self.ads and not self.stop_event.is_set() and not self.rate_limited.is_set():
                self.extract_details()
        except Exception as exc:
            self.emit("error", f"جستجوی کلمه کلیدی انجام نشد: {exc}")

    def extract_details(self):
        """Extract public detail metadata for the current URL list; never send messages."""
        if not self.ads:
            self.emit("status", "ابتدا فهرست آگهی‌ها را جمع‌آوری کنید.")
            self.emit("operation_finished", {"reason": "no_ads"})
            return
        if self.rate_limited.is_set():
            self.emit("details_stopped", {"records": 0, "errors": 0, "reason": "http_429"})
            return
        output_path = self.config.get("_extracted_details_file")
        if not output_path:
            self.emit("error", "مسیر ذخیره جزئیات این پروفایل تنظیم نشده است.")
            return
        repository = DetailRepository(output_path)
        self.emit("details_started", {"total": len(self.ads)})
        records, errors, excel_errors = 0, 0, 0
        total = len(self.ads)
        self.emit("status", f"استخراج جزئیات {total} آگهی شروع شد؛ برای توقف از دکمه توقف استفاده کنید.")
        try:
            for index, url in enumerate(list(dict.fromkeys(self.ads)), 1):
                if self.stop_event.is_set():
                    self.emit("details_stopped", {"records": records, "errors": errors, "reason": "user"})
                    return
                if self.rate_limited.is_set():
                    self.emit("details_stopped", {"records": records, "errors": errors, "reason": "http_429"})
                    return
                try:
                    self.emit("detail_progress", f"{index}/{total}: دریافت جزئیات آگهی...")
                    self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    if self.rate_limited.is_set():
                        self.emit("details_stopped", {"records": records, "errors": errors, "reason": "http_429"})
                        return
                    if not valid_ad(self.page.url) or identifier(self.page.url) != identifier(url):
                        raise ValueError("صفحه بازشده با شناسه آگهی انتخابی تطابق ندارد.")
                    # Divar is a hydrated SPA: domcontentloaded is not a
                    # guarantee that the actual ad payload has rendered.
                    try:
                        self.page.wait_for_function(
                            """() => {
                                const title = (document.querySelector('h1')?.innerText ||
                                    document.querySelector('meta[property="og:title"]')?.content ||
                                    document.title || '').trim();
                                const hasAdSchema = Array.from(
                                    document.querySelectorAll('script[type="application/ld+json"]')
                                ).some((node) => /Apartment|Product|RealEstateListing/i.test(node.textContent || ''));
                                return (title && title !== 'سایت دیوار') || hasAdSchema;
                            }""",
                            timeout=10000,
                        )
                    except PlaywrightTimeoutError:
                        pass
                    if self.stop_event.is_set():
                        self.emit("details_stopped", {"records": records, "errors": errors, "reason": "user"})
                        return
                    record = extract_detail_payload(self.page, url)
                    if record.get("title", "").strip() in ("", "سایت دیوار"):
                        raise ValueError("صفحه آگهی بارگذاری نشد یا دیوار صفحه عمومی/محدودیت نمایش داده است؛ رکورد ناقص ذخیره نشد.")
                    repository.append(record)
                    records += 1
                    excel_path = self.config.get("_excel_export_file")
                    excel_saved = False
                    if excel_path:
                        try:
                            export_records(
                                [record],
                                excel_path,
                                profile_id=self.config.get("_profile_id", "default"),
                                profile_name=self.config.get("_profile_name", ""),
                                keyword=self.active_keyword,
                            )
                            excel_saved = True
                        except Exception as export_exc:
                            excel_errors += 1
                            self.emit(
                                "detail_progress",
                                f"{index}/{total}: جزئیات JSONL ذخیره شد؛ خروجی Excel ناموفق بود: {export_exc}",
                            )
                    if excel_saved:
                        self.emit("detail_progress", f"{index}/{total}: جزئیات و فایل Excel ذخیره شد.")
                    elif not excel_path:
                        self.emit("detail_progress", f"{index}/{total}: جزئیات JSONL ذخیره شد.")
                except PlaywrightTimeoutError:
                    errors += 1
                    self.emit("detail_progress", f"{index}/{total}: مهلت بارگذاری تمام شد؛ این آگهی رد شد.")
                except Exception as exc:
                    errors += 1
                    self.emit("detail_progress", f"{index}/{total}: استخراج این آگهی ناموفق بود: {exc}")
            self.emit("details_complete", {
                "records": records,
                "errors": errors,
                "excel_errors": excel_errors,
                "path": str(output_path),
                "excel_path": self.config.get("_excel_export_file", ""),
            })
        except Exception as exc:
            self.emit("error", f"خطا در ذخیره جزئیات آگهی‌ها: {exc}")

    def inspect_dom(self):
        """Save a privacy-conscious inventory of visible interactive controls on the current page."""
        if self.page is None:
            self.emit("error", "مرورگر هنوز آماده نیست.")
            return
        try:
            snapshot = self.page.evaluate("""() => {
                const visible = (el) => {
                    const r = el.getBoundingClientRect();
                    const s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 &&
                        s.visibility !== 'hidden' && s.display !== 'none';
                };
                const describe = (el) => ({
                    tag: el.tagName.toLowerCase(),
                    role: el.getAttribute('role') || '',
                    text: (el.innerText || el.value || '').trim().replace(/\\s+/g, ' ').slice(0, 120),
                    ariaLabel: el.getAttribute('aria-label') || '',
                    title: el.getAttribute('title') || '',
                    placeholder: el.getAttribute('placeholder') || '',
                    name: el.getAttribute('name') || '',
                    type: el.getAttribute('type') || '',
                    testId: el.getAttribute('data-testid') || '',
                    contenteditable: el.getAttribute('contenteditable') || '',
                    disabled: !!el.disabled
                });
                const controls = Array.from(document.querySelectorAll(
                    'button, [role="button"], a[href], input, textarea, [contenteditable="true"]'
                )).filter(visible).slice(0, 160).map((el) => ({
                    ...describe(el),
                    href: el.tagName === 'A' ? el.getAttribute('href') || '' : ''
                }));
                const anchors = Array.from(document.querySelectorAll('a[href*="/v/"]'));
                const listingLinks = anchors.map((a) => ({
                    href: a.href,
                    text: (a.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 240),
                    visible: visible(a)
                }));
                const scrollables = [document.scrollingElement, ...document.querySelectorAll('*')]
                    .filter((el) => el && el.clientHeight > 0 &&
                        el.scrollHeight > el.clientHeight + 40 &&
                        (el === document.scrollingElement ||
                         ['auto', 'scroll', 'overlay'].includes(getComputedStyle(el).overflowY)))
                    .slice(0, 20)
                    .map((el) => ({
                        tag: el.tagName.toLowerCase(),
                        id: el.id || '',
                        className: (typeof el.className === 'string' ? el.className : '').slice(0, 160),
                        scrollTop: el.scrollTop,
                        scrollHeight: el.scrollHeight,
                        clientHeight: el.clientHeight,
                        listingLinkCount: el.querySelectorAll('a[href*="/v/"]').length
                    }));
                return {
                    url: location.href,
                    title: document.title,
                    capturedAt: new Date().toISOString(),
                    listingState: {
                        anchorCount: anchors.length,
                        uniqueHrefCount: new Set(listingLinks.map((item) => item.href.split('?')[0])).size,
                        visibleAnchorCount: listingLinks.filter((item) => item.visible).length,
                        sampleLinks: listingLinks.slice(0, 30),
                        scrollables
                    },
                    controls
                };
            }""")
            folder = Path(self.config.get("_diagnostics_dir") or ROOT / "diagnostics")
            folder.mkdir(parents=True, exist_ok=True)
            stamp = self.clock.now().strftime("%Y%m%d_%H%M%S")
            output = folder / f"divar_dom_{stamp}.json"
            output.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
            self.emit("diagnostic", str(output))
        except Exception as exc:
            self.emit("error", f"خطا در بررسی ساختار صفحه: {exc}")

    def composer(self):
        # Confirmed from the user's live Divar chat DOM report.
        loc = self.page.locator(MESSAGE_COMPOSER_SELECTOR)
        visible = []
        for i in range(loc.count()):
            item = loc.nth(i)
            try:
                if item.is_visible() and item.is_enabled():
                    visible.append(item)
            except Exception:
                pass
        return visible[0] if len(visible) == 1 else None

    def send(self):
        """Click the uniquely identified send control for an allowlisted ad."""
        button = self.page.get_by_role("button", name=SEND_BUTTON_NAME, exact=True)
        visible = []
        for i in range(button.count()):
            item = button.nth(i)
            try:
                if item.is_visible() and item.is_enabled():
                    visible.append(item)
            except Exception:
                pass
        if len(visible) != 1:
            raise RuntimeError(
                "دکمه «ارسال پیام» یکتا و فعال شناسایی نشد؛ هیچ پیامی ارسال نشد."
            )
        visible[0].click(timeout=7000)

    def process_all(self):
        if not self.ads:
            self.emit("status", "ابتدا آگهی‌ها را جمع‌آوری کنید.")
            return
        self.process_urls(self.ads)

    def process_one(self, url):
        if not url or url not in self.ads:
            self.emit("status", "آگهی انتخاب‌شده در فهرست استخراج‌شده وجود ندارد.")
            return
        self.process_urls([url])

    def process_urls(self, urls):
        """Shared guarded processing path for one selected ad or the full extracted list."""
        if self.rate_limited.is_set():
            self.emit("status", "به دلیل دریافت HTTP 429، پردازش متوقف شد و تلاش مجدد انجام نشد.")
            return
        urls = list(dict.fromkeys(urls))
        if not urls:
            self.emit("status", "آگهی‌ای برای پردازش وجود ندارد.")
            return

        total = len(urls)
        for n, url in enumerate(urls, 1):
            if self.stop_event.is_set() or self.rate_limited.is_set():
                break
            if not is_authorized_ad(url, self.config.get("_authorized_ad_ids_file")):
                self.history.save(url, "needs_manual_check", "شناسه آگهی در فهرست مخاطبان دارای رضایت نیست")
                self.emit("progress", f"{n}/{total}: آگهی در فهرست مجاز نیست؛ ارسال انجام نشد.")
                continue
            if self.history.exists(identifier(url)):
                self.emit("progress", f"{n}/{total}: آگهی قبلاً ثبت شده و رد شد.")
                continue
            try:
                self.emit("progress", f"{n}/{total}: باز کردن آگهی...")
                self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
                if self.rate_limited.is_set():
                    self.emit("status", "به دلیل دریافت HTTP 429، پردازش متوقف شد و تلاش مجدد انجام نشد.")
                    break
                self.page.wait_for_timeout(1000)
                if not valid_ad(self.page.url) or identifier(self.page.url) != identifier(url):
                    self.history.save(url, "needs_manual_check", "صفحه بازشده با آگهی انتخابی تطابق ندارد")
                    self.emit("progress", f"{n}/{total}: تطابق صفحه آگهی تأیید نشد؛ ارسال انجام نشد.")
                    continue

                # Confirmed from the user's live ad-page DOM report.
                chat = self.page.get_by_role("button", name=CHAT_BUTTON_NAME, exact=True)
                visible_chat = []
                for i in range(chat.count()):
                    candidate = chat.nth(i)
                    try:
                        if candidate.is_visible() and candidate.is_enabled():
                            visible_chat.append(candidate)
                    except Exception:
                        pass
                if len(visible_chat) != 1:
                    self.history.save(url, "needs_manual_check", "دکمه چت یکتا و قابل استفاده نبود")
                    self.emit("progress", f"{n}/{total}: دکمه چت یکتا شناسایی نشد؛ رد شد.")
                    continue

                visible_chat[0].click(timeout=7000)
                if self.rate_limited.is_set():
                    self.emit("status", "به دلیل دریافت HTTP 429، پردازش متوقف شد و تلاش مجدد انجام نشد.")
                    break
                try:
                    self.page.wait_for_url(CHAT_URL_PATTERN, timeout=10000)
                except PlaywrightTimeoutError as exc:
                    raise RuntimeError(
                        "پس از کلیک روی دکمه چت، صفحه مکالمه دیوار باز نشد."
                    ) from exc

                self.page.wait_for_timeout(300)
                if not CHAT_URL_PATTERN.fullmatch(self.page.url):
                    self.history.save(url, "needs_manual_check", "مسیر چت معتبر نیست")
                    self.emit("progress", f"{n}/{total}: مسیر چت معتبر نیست؛ ارسال انجام نشد.")
                    continue

                field = self.composer()
                if field is None:
                    self.history.save(url, "needs_manual_check", "کادر پیام یکتا پیدا نشد")
                    self.emit("progress", f"{n}/{total}: کادر پیام پیدا نشد؛ ارسال انجام نشد.")
                    continue

                message = str(self.config.get("message", "")).strip()
                if not message:
                    self.history.save(url, "failed", "متن پیام خالی است")
                    self.emit("progress", f"{n}/{total}: متن پیام خالی است؛ ارسال انجام نشد.")
                    continue

                field.fill(message, timeout=5000)
                if field.input_value(timeout=3000).strip() != message:
                    self.history.save(url, "needs_manual_check", "متن درج‌شده با متن تنظیم‌شده تطابق ندارد")
                    self.emit("progress", f"{n}/{total}: صحت متن پیام تأیید نشد؛ ارسال انجام نشد.")
                    continue

                if self.stop_event.is_set():
                    break

                self.send()
                self.history.save(
                    url, "send_clicked",
                    f"ارسال خودکار از صفحه آگهی؛ chat_url={self.page.url}"
                )
                self.emit("progress", f"{n}/{total}: کلیک ارسال انجام شد؛ تحویل قطعی قابل تأیید نیست.")

                delay = max(3, int(self.config.get("delay_seconds", 8)))
                for _ in range(delay * 4):
                    if self.stop_event.is_set():
                        break
                    time.sleep(0.25)

            except PlaywrightTimeoutError:
                self.history.save(url, "failed", "پایان مهلت انتظار")
                self.emit("progress", f"{n}/{total}: زمان انتظار تمام شد؛ رد شد.")
            except Exception as exc:
                self.history.save(url, "failed", str(exc))
                self.emit("progress", f"{n}/{total}: خطا: {exc}")

        self.emit("finished", "پردازش فهرست تمام شد.")
