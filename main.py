from __future__ import annotations

import json
import queue
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from profiles import ProfileStore
from core.settings import (
    DEFAULT_CONFIG,
    read_config as _read_config,
    write_config as _write_config,
)
from core.ads import (
    collect_unique_ad_urls,
    identifier,
    is_divar_rate_limit_response,
    parse_collection_limit,
    responsive_column_count,
    should_finish_collection,
    valid_ad,
)
from messaging.consent import (
    AD_ID_PATTERN,
    authorized_ad_ids as _authorized_ad_ids,
    clear_authorized_ad_ids as _clear_authorized_ad_ids,
    create_authorized_from_extracted as _create_authorized_from_extracted,
    is_authorized_ad as _is_authorized_ad,
    save_extracted_ad_ids as _save_extracted_ad_ids,
)
from database.history import HistoryRepository

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
DB = ROOT / "divar_assistant.db"
AD_IDS_FILE = ROOT / "extracted_ad_ids.txt"
AUTHORIZED_AD_IDS_FILE = ROOT / "authorized_ad_ids.txt"

CHAT_BUTTON_NAME = "چت"
CHAT_URL_PATTERN = re.compile(r"^https?://(?:www\.)?divar\.ir/chat/[^/?#]+/?$")
MESSAGE_COMPOSER_SELECTOR = 'textarea[placeholder="متنی بنویسید"]'
SEND_BUTTON_NAME = "ارسال پیام"


def read_config(path=None):
    """Compatibility facade; profile-aware callers pass their own config path."""
    return _read_config(path if path is not None else CONFIG)


def write_config(data, path=None):
    """Compatibility facade that keeps runtime paths out of persisted settings."""
    return _write_config(data, path if path is not None else CONFIG)


def save_extracted_ad_ids(ad_urls, file_path=None):
    return _save_extracted_ad_ids(
        ad_urls, file_path if file_path is not None else AD_IDS_FILE
    )


def clear_authorized_ad_ids(file_path=None):
    return _clear_authorized_ad_ids(
        file_path if file_path is not None else AUTHORIZED_AD_IDS_FILE
    )


def create_authorized_from_extracted(confirmed=False, extracted_path=None, authorized_path=None):
    return _create_authorized_from_extracted(
        confirmed,
        extracted_path if extracted_path is not None else AD_IDS_FILE,
        authorized_path if authorized_path is not None else AUTHORIZED_AD_IDS_FILE,
    )


def authorized_ad_ids(file_path=None):
    return _authorized_ad_ids(
        file_path if file_path is not None else AUTHORIZED_AD_IDS_FILE
    )


def is_authorized_ad(url, file_path=None):
    return _is_authorized_ad(
        url, file_path if file_path is not None else AUTHORIZED_AD_IDS_FILE
    )


class History(HistoryRepository):
    """Backward-compatible repository facade using the active legacy DB path."""

    def __init__(self, db_path=None):
        super().__init__(db_path if db_path is not None else DB)


from browser.worker import BrowserWorker
from messaging.selectors import (
    CHAT_BUTTON_NAME,
    CHAT_URL_PATTERN,
    MESSAGE_COMPOSER_SELECTOR,
    SEND_BUTTON_NAME,
)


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
            profile_bar, textvariable=self.profile_var, state="readonly", width=18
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
