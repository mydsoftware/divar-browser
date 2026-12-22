from __future__ import annotations

import json
import queue
import re
import sqlite3
import threading
import time
from datetime import datetime
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from profiles import ProfileStore
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
DB = ROOT / "divar_assistant.db"
AD_IDS_FILE = ROOT / "extracted_ad_ids.txt"
AUTHORIZED_AD_IDS_FILE = ROOT / "authorized_ad_ids.txt"
AD_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")

CHAT_BUTTON_NAME = "چت"
CHAT_URL_PATTERN = re.compile(r"^https?://(?:www\.)?divar\.ir/chat/[^/?#]+/?$")
MESSAGE_COMPOSER_SELECTOR = 'textarea[placeholder="متنی بنویسید"]'
SEND_BUTTON_NAME = "ارسال پیام"

DEFAULT_CONFIG = {
    "group_url": "https://divar.ir/s/dezful/buy-residential",
    "message": "سلام",
    "profile_dir": "chrome_profile",
    "max_ads_per_run": 10,
    "max_scrolls": 100,
    "delay_seconds": 8,
}


def read_config(path=None):
    """Load user settings while filling any missing keys with safe defaults."""
    config_path = Path(path) if path is not None else CONFIG
    if not config_path.exists():
        return DEFAULT_CONFIG.copy()
    saved = json.loads(config_path.read_text(encoding="utf-8"))
    return {**DEFAULT_CONFIG, **saved}


def write_config(data, path=None):
    """Persist only user settings; runtime profile paths must never enter config files."""
    config_path = Path(path) if path is not None else CONFIG
    config_path.parent.mkdir(parents=True, exist_ok=True)
    clean = {key: value for key, value in data.items() if not key.startswith("_")}
    config_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")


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


def save_extracted_ad_ids(ad_urls, file_path=None):
    """Replace the active profile's ID export with the current extraction only."""
    path = Path(file_path) if file_path is not None else AD_IDS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    ids = list(dict.fromkeys(identifier(url) for url in ad_urls if valid_ad(url)))
    temporary_file = path.with_name(path.name + ".tmp")
    temporary_file.write_text(
        "".join(f"{ad_id}\n" for ad_id in ids),
        encoding="utf-8",
    )
    temporary_file.replace(path)


def clear_authorized_ad_ids(file_path=None):
    """Remove previous approval before starting a new extraction."""
    path = Path(file_path) if file_path is not None else AUTHORIZED_AD_IDS_FILE
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise RuntimeError(f"پاک‌کردن فایل رضایت قبلی ممکن نشد: {exc}") from exc


def create_authorized_from_extracted(confirmed=False, extracted_path=None, authorized_path=None):
    """Copy the latest extracted IDs into the allowlist only after explicit confirmation."""
    if not confirmed:
        return False
    source = Path(extracted_path) if extracted_path is not None else AD_IDS_FILE
    destination = Path(authorized_path) if authorized_path is not None else AUTHORIZED_AD_IDS_FILE
    try:
        lines = source.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return False
    ids = list(dict.fromkeys(
        line.strip() for line in lines
        if line.strip() and AD_ID_PATTERN.fullmatch(line.strip())
    ))
    if not ids:
        return False
    temporary_file = destination.with_name(destination.name + ".tmp")
    try:
        temporary_file.write_text("".join(f"{ad_id}\n" for ad_id in ids), encoding="utf-8")
        temporary_file.replace(destination)
    except OSError:
        try:
            temporary_file.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True


def authorized_ad_ids(file_path=None):
    """Load explicitly consented ad IDs; missing or empty files deny all sends."""
    path = Path(file_path) if file_path is not None else AUTHORIZED_AD_IDS_FILE
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return set()
    except (OSError, UnicodeError):
        return set()

    ids = set()
    for line in lines:
        ad_id = line.strip()
        if not ad_id or ad_id.startswith("#"):
            continue
        if AD_ID_PATTERN.fullmatch(ad_id):
            ids.add(ad_id)
    return ids


def is_authorized_ad(url, file_path=None):
    return valid_ad(url) and identifier(url) in authorized_ad_ids(file_path)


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


_LISTING_STATE_JS = """() => {
    const root = document.scrollingElement || document.documentElement;
    const candidates = [root, ...document.querySelectorAll('*')].filter((el) => {
        if (!el || !el.clientHeight || el.scrollHeight <= el.clientHeight + 40) return false;
        if (el === root) return true;
        const overflow = getComputedStyle(el).overflowY;
        return overflow === 'auto' || overflow === 'scroll' || overflow === 'overlay';
    });
    const ranked = candidates.map((el) => ({
        el,
        links: el.querySelectorAll('a[href*="/v/"]').length,
        range: el.scrollHeight - el.clientHeight
    })).sort((a, b) => (b.links - a.links) * 100000 + (a.el.clientHeight - b.el.clientHeight) * 100 + (b.range - a.range));
    const target = (ranked[0] && ranked[0].el) || root;
    const top = target.scrollTop || 0;
    const height = target.scrollHeight || root.scrollHeight;
    const client = target.clientHeight || window.innerHeight;
    const links = Array.from(document.querySelectorAll('a[href*="/v/"]'))
        .map((a) => a.href);
    return {
        links,
        top,
        height,
        client,
        atBottom: top + client >= height - 12,
        targetIsDocument: target === root
    };
}"""


_SCROLL_LISTING_JS = """() => {
    const root = document.scrollingElement || document.documentElement;
    const candidates = [root, ...document.querySelectorAll('*')].filter((el) => {
        if (!el || !el.clientHeight || el.scrollHeight <= el.clientHeight + 40) return false;
        if (el === root) return true;
        const overflow = getComputedStyle(el).overflowY;
        return overflow === 'auto' || overflow === 'scroll' || overflow === 'overlay';
    });
    const ranked = candidates.map((el) => ({
        el,
        links: el.querySelectorAll('a[href*="/v/"]').length,
        range: el.scrollHeight - el.clientHeight
    })).sort((a, b) => (b.links - a.links) * 100000 + (a.el.clientHeight - b.el.clientHeight) * 100 + (b.range - a.range));
    const target = (ranked[0] && ranked[0].el) || root;
    const before = target.scrollTop || 0;
    const amount = Math.max(500, Math.floor((target.clientHeight || window.innerHeight) * 0.78));
    if (target === root) window.scrollBy(0, amount);
    else target.scrollBy(0, amount);
    const top = target.scrollTop || 0;
    const height = target.scrollHeight || root.scrollHeight;
    const client = target.clientHeight || window.innerHeight;
    return {
        moved: top > before,
        top,
        height,
        client,
        atBottom: top + client >= height - 12
    };
}"""


_WAIT_FOR_NEW_LINK_JS = """(known) => {
    const normalize = (value) => value.split('?')[0].split('#')[0];
    return Array.from(document.querySelectorAll('a[href*="/v/"]'))
        .some((a) => !known.includes(normalize(a.href)));
}"""


class History:
    def __init__(self, db_path=None):
        self.db_path = Path(db_path) if db_path is not None else DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.db_path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS ads (
            ad_id TEXT PRIMARY KEY, url TEXT NOT NULL, status TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, note TEXT)""")
        self.db.commit()

    def exists(self, ad_id):
        row = self.db.execute(
            "SELECT status FROM ads WHERE ad_id=?", (ad_id,)
        ).fetchone()
        return row is not None and row[0] in ("send_clicked", "sent", "skipped")

    def save(self, url, status, note=""):
        self.db.execute("""INSERT INTO ads(ad_id,url,status,note)
            VALUES(?,?,?,?) ON CONFLICT(ad_id) DO UPDATE SET
            url=excluded.url,status=excluded.status,
            updated_at=CURRENT_TIMESTAMP,note=excluded.note""",
            (identifier(url), url, status, note))
        self.db.commit()

    def close(self):
        self.db.close()


class BrowserWorker:
    def __init__(self, events, commands, decisions, config):
        self.events, self.commands, self.decisions, self.config = events, commands, decisions, config
        self.stop_event = threading.Event()
        self.page = None
        self.ads = []
        self.history = None
        self.processing = False
        self.rate_limited = threading.Event()

    def emit(self, kind, value=None):
        self.events.put((kind, value))

    def run(self):
        try:
            # SQLite connection must be created, used, and closed in this worker thread.
            self.history = History(self.config.get("_db_path", DB))
            profile = Path(
                self.config.get("_profile_dir")
                or ROOT / self.config.get("profile_dir", "chrome_profile")
            )
            profile.mkdir(parents=True, exist_ok=True)
            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(
                    user_data_dir=str(profile), channel="chrome", headless=False,
                    viewport={"width": 1365, "height": 900}, args=["--start-maximized"])
                self.page = context.pages[0] if context.pages else context.new_page()
                self.page.on("response", self._on_response)
                self.page.goto(self.config["group_url"], wait_until="domcontentloaded", timeout=60000)
                self.emit("status", "Chrome باز شد. در صورت نیاز وارد دیوار شوید؛ سپس جمع‌آوری آگهی‌ها را بزنید.")
                while not self.stop_event.is_set():
                    try:
                        cmd = self.commands.get(timeout=0.25)
                    except queue.Empty:
                        continue

                    if cmd[0] == "diagnose":
                        self.inspect_dom()
                    elif cmd[0] == "collect":
                        requested_limit = cmd[1] if len(cmd) > 1 else None
                        self.collect(requested_limit)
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
                    elif cmd[0] == "stop":
                        self.stop_event.set()
                context.close()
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
        seen, found = set(), []
        try:
            clear_authorized_ad_ids(self.config.get("_authorized_ad_ids_file"))
        except RuntimeError as exc:
            self.emit("error", str(exc))
            return
        save_extracted_ad_ids(found, self.config.get("_extracted_ids_file"))
        try:
            limit = parse_collection_limit(
                requested_limit
                if requested_limit is not None
                else self.config.get("max_ads_per_run", 10)
            )
            max_scrolls = max(1, min(500, int(self.config.get("max_scrolls", 100))))
            self.config["max_ads_per_run"] = limit
            self.config["max_scrolls"] = max_scrolls
            write_config(self.config, self.config.get("_config_path"))
            if self.rate_limited.is_set():
                self.emit("status", "دیوار پاسخ HTTP 429 داده است؛ برای رعایت محدودیت، استخراج متوقف شد.")
                return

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
                links = state.get("links", [])
                before = len(found)
                found.extend(collect_unique_ad_urls(links, seen, limit - len(found)))
                grew = len(found) > before
                save_extracted_ad_ids(found, self.config.get("_extracted_ids_file"))

                no_growth = 0 if grew else no_growth + 1
                if state.get("atBottom") and not grew:
                    bottom_no_growth += 1
                elif grew or not state.get("atBottom"):
                    bottom_no_growth = 0

                if should_finish_collection(
                    len(found), limit, bool(state.get("atBottom")),
                    no_growth, bottom_no_growth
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
                        timeout=2200,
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
            elif stopped_by_user:
                self.emit("status", f"استخراج به درخواست کاربر متوقف شد؛ {len(self.ads)} آگهی ذخیره شد.")
                self.emit("collection_stopped", "user")
            else:
                self.emit("status", f"{len(self.ads)} آگهی پیدا شد؛ برای تأیید فهرست رضایت، پیام تأیید را بررسی کنید.")
                self.emit("collection_complete", len(self.ads))
        except Exception as exc:
            save_extracted_ad_ids(found, self.config.get("_extracted_ids_file"))
            self.ads = found[:limit] if "limit" in locals() else found
            self.emit("ads", self.ads)
            self.emit("error", f"خطا در جمع‌آوری: {exc}")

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
                return {
                    url: location.href,
                    title: document.title,
                    capturedAt: new Date().toISOString(),
                    controls
                };
            }""")
            folder = Path(self.config.get("_diagnostics_dir") or ROOT / "diagnostics")
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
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


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Divar Browser — دستیار پیام دیوار")
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        initial_width = min(960, max(480, screen_width - 80))
        initial_height = min(760, max(420, screen_height - 100))
        self.geometry(f"{initial_width}x{initial_height}")
        self.minsize(460, 380)
        self.events, self.commands, self.decisions = queue.Queue(), queue.Queue(), queue.Queue()
        self.worker = None
        self.thread = None
        self.ads = []
        self.profile_store = ProfileStore(ROOT, DEFAULT_CONFIG)
        self.active_profile_id = self.profile_store.active_profile_id
        self.config_data = self.profile_store.load_config(self.active_profile_id)
        self._profile_display_to_id = {}
        self.profile_var = tk.StringVar(value="")
        self.build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(150, self.poll)

    def build(self):
        """Build a compact, resizable layout with actions kept above the results list."""
        outer = ttk.Frame(self)
        outer.pack(fill="both", expand=True)

        profile_bar = ttk.Frame(outer, padding=(10, 8, 10, 0))
        profile_bar.pack(fill="x")
        ttk.Label(profile_bar, text="پروفایل فعال").pack(side="right", padx=(0, 6))
        self.profile_combo = ttk.Combobox(
            profile_bar, textvariable=self.profile_var, state="readonly", width=24
        )
        self.profile_combo.pack(side="right", padx=4)
        self.profile_combo.bind("<<ComboboxSelected>>", self.on_profile_selected)
        ttk.Button(profile_bar, text="جدید", command=self.add_profile).pack(side="right", padx=2)
        ttk.Button(profile_bar, text="تغییر نام", command=self.rename_profile).pack(side="right", padx=2)
        ttk.Button(profile_bar, text="حذف", command=self.delete_profile).pack(side="right", padx=2)

        root = ttk.Frame(outer, padding=10)
        root.pack(fill="both", expand=True)
        self.refresh_profile_choices()

        root.columnconfigure(0, weight=1)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(7, weight=1)

        ttk.Label(root, text="لینک گروه دیوار").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self.group = tk.StringVar(value=self.config_data["group_url"])
        ttk.Entry(root, textvariable=self.group).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(3, 7)
        )

        ttk.Label(root, text="متن پیام").grid(
            row=2, column=0, columnspan=2, sticky="w"
        )
        self.message = tk.StringVar(value=self.config_data.get("message", "سلام"))
        ttk.Entry(root, textvariable=self.message).grid(
            row=3, column=0, columnspan=2, sticky="ew", pady=(3, 7)
        )

        action_bar = ttk.Frame(root)
        action_bar.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        action_buttons = [
            ("۱. اجرای Chrome", self.start),
            ("۲. جمع‌آوری آگهی‌ها", self.open_collect_dialog),
            ("بررسی ساختار صفحه", lambda: self.commands.put(("diagnose",))),
            ("توقف", self.stop),
        ]

        def arrange_actions(event=None):
            width = event.width if event is not None else action_bar.winfo_width()
            columns = responsive_column_count(width)
            for index, (label, command) in enumerate(action_buttons):
                row, column = divmod(index, columns)
                button = action_widgets[index]
                button.grid(
                    row=row, column=column, sticky="ew",
                    padx=(0, 4) if column == 0 else (4, 0),
                    pady=2,
                )
            for column in range(2):
                action_bar.columnconfigure(column, weight=1 if column < columns else 0)

        action_widgets = [
            ttk.Button(action_bar, text=label, command=command)
            for label, command in action_buttons
        ]
        action_bar.bind("<Configure>", arrange_actions)

        send_bar = ttk.Frame(root)
        send_bar.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        send_widgets = [
            ttk.Button(send_bar, text="ارسال پیام تکی", command=self.send_selected),
            ttk.Button(send_bar, text="ارسال پیام گروهی", command=self.send_group),
        ]

        def arrange_send_actions(event=None):
            width = event.width if event is not None else send_bar.winfo_width()
            columns = responsive_column_count(width)
            for index, button in enumerate(send_widgets):
                row, column = divmod(index, columns)
                button.grid(
                    row=row, column=column, sticky="ew",
                    padx=(0, 4) if column == 0 else (4, 0),
                    pady=2,
                )
            for column in range(2):
                send_bar.columnconfigure(column, weight=1 if column < columns else 0)

        send_bar.bind("<Configure>", arrange_send_actions)

        ttk.Label(
            root,
            text="آگهی‌های پیدا شده (برای ارسال تکی، یک آگهی را انتخاب کنید)",
        ).grid(row=6, column=0, columnspan=2, sticky="w")

        list_frame = ttk.Frame(root)
        list_frame.grid(row=7, column=0, columnspan=2, sticky="nsew", pady=3)
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        # Keep selection stable when focus moves to an action button.
        self.listbox = tk.Listbox(
            list_frame, height=5, activestyle="dotbox", exportselection=False
        )
        self.listbox.grid(row=0, column=0, sticky="nsew")
        list_scrollbar = ttk.Scrollbar(
            list_frame, orient="vertical", command=self.listbox.yview
        )
        list_scrollbar.grid(row=0, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=list_scrollbar.set)

        self.status = tk.StringVar(value="آماده")
        status_label = ttk.Label(
            root, textvariable=self.status, relief="sunken",
            padding=6, anchor="w", justify="right",
        )
        status_label.grid(
            row=8, column=0, columnspan=2, sticky="ew", pady=(3, 5)
        )
        status_label.bind(
            "<Configure>",
            lambda event: status_label.configure(
                wraplength=max(180, event.width - 16)
            ),
        )

        note_label = ttk.Label(
            root,
            text=(
                "ارسال خودکار فقط برای شناسه‌های آگهیِ دارای رضایت صریح انجام می‌شود. "
                "کلیک ارسال به‌تنهایی تحویل قطعی پیام را ثابت نمی‌کند."
            ),
            justify="right",
            anchor="e",
        )
        note_label.grid(
            row=9, column=0, columnspan=2, sticky="ew", pady=(2, 0)
        )
        note_label.bind(
            "<Configure>",
            lambda event: note_label.configure(
                wraplength=max(180, event.width - 16)
            ),
        )

        # Reflow once Tk has measured the actual client area.
        self.after_idle(arrange_actions)
        self.after_idle(arrange_send_actions)

    def _profile_label(self, profile):
        return f"{profile['name']}  [{profile['id']}]"

    def refresh_profile_choices(self):
        profiles = self.profile_store.list_profiles()
        self._profile_display_to_id = {
            self._profile_label(profile): profile["id"] for profile in profiles
        }
        self.profile_combo.configure(values=list(self._profile_display_to_id))
        active = self.profile_store.get_profile(self.active_profile_id)
        self.profile_var.set(self._profile_label(active))

    def _save_profile_config(self):
        self.config_data["group_url"] = self.group.get().strip()
        self.config_data["message"] = self.message.get()
        self.profile_store.save_config(self.active_profile_id, self.config_data)

    def on_profile_selected(self, _event=None):
        selected_id = self._profile_display_to_id.get(self.profile_var.get())
        if not selected_id or selected_id == self.active_profile_id:
            return
        if self.thread and self.thread.is_alive():
            messagebox.showwarning(
                "مرورگر فعال است",
                "برای جلوگیری از اختلاط نشست‌ها، ابتدا Chrome را با دکمه توقف ببندید.",
                parent=self,
            )
            self.refresh_profile_choices()
            return
        self._save_profile_config()
        self.profile_store.set_active(selected_id)
        self.active_profile_id = selected_id
        self.config_data = self.profile_store.load_config(selected_id)
        self.group.set(self.config_data["group_url"])
        self.message.set(self.config_data.get("message", "سلام"))
        self.ads = []
        self.listbox.delete(0, tk.END)
        self.worker = None
        self.thread = None
        self.refresh_profile_choices()
        self.status.set(f"پروفایل «{self.config_data['_profile_name']}» فعال شد.")

    def add_profile(self):
        if self.thread and self.thread.is_alive():
            messagebox.showwarning("مرورگر فعال است", "ابتدا Chrome را متوقف کنید.", parent=self)
            return
        name = simpledialog.askstring("پروفایل جدید", "نام پروفایل را وارد کنید:", parent=self)
        if name is None:
            return
        try:
            profile = self.profile_store.create(name)
            self.profile_store.set_active(profile["id"])
            self.active_profile_id = profile["id"]
            self.config_data = self.profile_store.load_config(profile["id"])
            self.group.set(self.config_data["group_url"])
            self.message.set(self.config_data.get("message", "سلام"))
            self.ads = []
            self.listbox.delete(0, tk.END)
            self.refresh_profile_choices()
            self.status.set(f"پروفایل «{profile['name']}» ساخته و فعال شد.")
        except Exception as exc:
            messagebox.showerror("خطای پروفایل", str(exc), parent=self)

    def rename_profile(self):
        profile = self.profile_store.get_profile(self.active_profile_id)
        name = simpledialog.askstring(
            "تغییر نام پروفایل", "نام جدید را وارد کنید:",
            initialvalue=profile["name"], parent=self,
        )
        if name is None:
            return
        try:
            self.profile_store.rename(self.active_profile_id, name)
            self.config_data = self.profile_store.load_config(self.active_profile_id)
            self.refresh_profile_choices()
            self.status.set("نام پروفایل تغییر کرد.")
        except Exception as exc:
            messagebox.showerror("خطای پروفایل", str(exc), parent=self)

    def delete_profile(self):
        if self.thread and self.thread.is_alive():
            messagebox.showwarning("مرورگر فعال است", "ابتدا Chrome را متوقف کنید.", parent=self)
            return
        profile = self.profile_store.get_profile(self.active_profile_id)
        if profile["id"] == "default":
            messagebox.showwarning(
                "پروفایل پیش‌فرض", "پروفایل پیش‌فرض قابل حذف نیست.", parent=self
            )
            return
        approved = messagebox.askyesno(
            "حذف کامل پروفایل",
            f"پروفایل «{profile['name']}» و تمام داده‌های مستقل آن حذف شود؟\n\n"
            "این کار نشست و کوکی‌های Chrome، تاریخچه، آگهی‌ها و فهرست رضایت را "
            "به‌صورت دائمی حذف می‌کند.",
            parent=self,
        )
        if not approved:
            return
        try:
            self.profile_store.delete(profile["id"])
            self.profile_store.set_active("default")
            self.active_profile_id = "default"
            self.config_data = self.profile_store.load_config("default")
            self.group.set(self.config_data["group_url"])
            self.message.set(self.config_data.get("message", "سلام"))
            self.ads = []
            self.listbox.delete(0, tk.END)
            self.refresh_profile_choices()
            self.status.set("پروفایل و داده‌های مستقل آن حذف شدند؛ پروفایل پیش‌فرض فعال شد.")
        except Exception as exc:
            messagebox.showerror("خطای حذف پروفایل", str(exc), parent=self)

    def start(self):
        if self.thread and self.thread.is_alive():
            self.status.set("Chrome از قبل اجرا شده است.")
            return
        self._save_profile_config()
        self.worker = BrowserWorker(
            self.events, self.commands, self.decisions, dict(self.config_data)
        )
        self.thread = threading.Thread(target=self.worker.run, daemon=True)
        self.thread.start()

    def _worker_ready(self):
        if not self.thread or not self.thread.is_alive():
            messagebox.showwarning(
                "Chrome اجرا نشده",
                "ابتدا دکمه «اجرای Chrome» را بزنید."
            )
            return False
        return True

    def send_selected(self):
        if not self._worker_ready():
            return
        selection = self.listbox.curselection()
        if not selection:
            messagebox.showwarning(
                "انتخاب آگهی",
                "ابتدا یک آگهی را از فهرست انتخاب کنید."
            )
            return
        index = selection[0]
        if index >= len(self.ads):
            messagebox.showerror("خطا", "آگهی انتخاب‌شده معتبر نیست؛ دوباره استخراج کنید.")
            return
        self.config_data["message"] = self.message.get()
        self.profile_store.save_config(self.active_profile_id, self.config_data)
        self.worker.config["message"] = self.config_data["message"]
        self.commands.put(("process_one", self.ads[index]))
        self.status.set("ارسال تکی در صف پردازش قرار گرفت...")

    def send_group(self):
        if not self._worker_ready():
            return
        if not self.ads:
            messagebox.showwarning("فهرست خالی", "ابتدا آگهی‌ها را جمع‌آوری کنید.")
            return
        if not messagebox.askyesno(
            "تأیید ارسال گروهی",
            f"درخواست پردازش تمام {len(self.ads)} آگهی ثبت شود؟\n\n"
            "ارسال فقط برای آگهی‌هایی انجام می‌شود که رضایت آن‌ها تأیید شده "
            "و قبلاً در سابقه ارسال نشده باشند.",
            parent=self,
        ):
            return
        self.config_data["message"] = self.message.get()
        self.profile_store.save_config(self.active_profile_id, self.config_data)
        self.worker.config["message"] = self.config_data["message"]
        self.commands.put(("process",))
        self.status.set("ارسال گروهی در صف پردازش قرار گرفت...")

    def open_collect_dialog(self):
        if not self.thread or not self.thread.is_alive():
            messagebox.showwarning(
                "Chrome اجرا نشده",
                "ابتدا دکمه «اجرای Chrome» را بزنید."
            )
            return

        dialog = tk.Toplevel(self)
        dialog.title("تعیین تعداد آگهی")
        dialog.transient(self)
        dialog.geometry("420x220")
        dialog.minsize(300, 180)
        dialog.resizable(True, True)
        dialog.grab_set()

        frame = ttk.Frame(dialog, padding=18)
        frame.pack(fill="both", expand=True)

        prompt_label = ttk.Label(
            frame,
            text="چند آگهی از این گروه استخراج شود؟",
            font=("", 11, "bold"),
            justify="right",
        )
        prompt_label.pack(anchor="w", fill="x", pady=(0, 10))
        frame.bind(
            "<Configure>",
            lambda event: prompt_label.configure(
                wraplength=max(220, event.width - 24)
            ),
        )

        count_var = tk.StringVar(
            value=str(self.config_data.get("max_ads_per_run", 10))
        )
        entry = ttk.Entry(frame, textvariable=count_var, width=24, justify="center")
        entry.pack(fill="x", pady=(0, 12))
        entry.focus_set()
        entry.selection_range(0, tk.END)

        def begin_collection():
            try:
                ad_limit = parse_collection_limit(count_var.get())
            except ValueError:
                messagebox.showerror(
                    "تعداد نامعتبر",
                    "لطفاً یک عدد صحیح بزرگ‌تر از صفر وارد کنید.",
                    parent=dialog
                )
                entry.focus_set()
                return

            self.config_data["max_ads_per_run"] = ad_limit
            self.profile_store.save_config(self.active_profile_id, self.config_data)
            self.commands.put(("collect", ad_limit))
            self.status.set(f"در حال استخراج حداکثر {ad_limit} آگهی...")
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(
            buttons, text="شروع استخراج", command=begin_collection
        ).pack(side="right")
        ttk.Button(
            buttons, text="انصراف", command=dialog.destroy
        ).pack(side="right", padx=(0, 8))

        entry.bind("<Return>", lambda _event: begin_collection())
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

    def stop(self):
        if self.worker:
            self.worker.stop_event.set()
            self.decisions.put(("stop",))
        self.status.set("درخواست توقف ثبت شد...")

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind in ("status", "progress"):
                    self.status.set(value)
                elif kind == "ads":
                    self.ads = value
                    self.listbox.delete(0, tk.END)
                    for url in value:
                        self.listbox.insert(tk.END, url)
                elif kind == "diagnostic":
                    self.status.set(f"گزارش ساختار صفحه ذخیره شد: {value}")
                    messagebox.showinfo("گزارش آماده شد", f"گزارش ساختار صفحه ذخیره شد:\n{value}")
                elif kind == "collection_complete":
                    if value < 1:
                        self.status.set("هیچ آگهی‌ای استخراج نشد؛ فایل رضایت ساخته نشد.")
                    else:
                        approved = messagebox.askyesno(
                            "تأیید رضایت صاحبان آگهی",
                            f"{value} آگهی استخراج شد.\n\n"
                            "آیا تأیید می‌کنید صاحبان تمام این آگهی‌ها برای دریافت پیام رضایت داده‌اند؟\n\n"
                            "فقط با تأیید رضایت واقعی ادامه دهید.",
                            parent=self,
                        )
                        if approved and create_authorized_from_extracted(
                            confirmed=True,
                            extracted_path=self.config_data["_extracted_ids_file"],
                            authorized_path=self.config_data["_authorized_ad_ids_file"],
                        ):
                            self.status.set(
                                f"فهرست رضایت با {value} شناسه ساخته شد؛ "
                                "محتوای آن با فایل استخراج یکسان است."
                            )
                        elif approved:
                            self.status.set("ساخت فایل رضایت ناموفق بود؛ ارسال غیرفعال می‌ماند.")
                            messagebox.showerror(
                                "خطا در ساخت فایل رضایت",
                                "فایل رضایت ساخته نشد. هیچ پیامی ارسال نخواهد شد.",
                                parent=self,
                            )
                        else:
                            self.status.set("تأیید نشد؛ فایل رضایت ساخته نشد و ارسال مجاز نیست.")
                elif kind == "finished":
                    self.status.set(value)
                elif kind == "error":
                    self.status.set(value)
                    messagebox.showerror("خطا", value)
        except queue.Empty:
            pass
        self.after(150, self.poll)

    def close(self):
        if self.thread and self.thread.is_alive():
            if not messagebox.askyesno("خروج", "عملیات متوقف و برنامه بسته شود؟"):
                return
            self.stop()
            self.after(1000, self.destroy)
        else:
            self.destroy()


if __name__ == "__main__":
    App().mainloop()
