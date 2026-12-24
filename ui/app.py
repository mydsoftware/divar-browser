"""Tkinter presentation layer for Divar Browser."""
from __future__ import annotations

import json
import queue
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from core.controller import ApplicationController
from core.ads import parse_collection_limit, responsive_column_count
from core.settings import DEFAULT_CONFIG
from categories import list_categories, list_subcategories, get_fields, normalize_filter_values
from categories.explorer import catalog_path_for_city, city_from_divar_url
from filters import FilterRepository, normalize_filter_spec
from filters.ui import FilterManagerDialog
from ui.category_explorer import CategoryExplorerDialog
from messaging.consent import create_authorized_from_extracted
from profiles import ProfileStore
from extraction.excel_export import export_records

ROOT = Path(__file__).resolve().parents[1]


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
        self.controller = ApplicationController()
        self.events = self.controller.events
        self.commands = self.controller.commands
        self.decisions = self.controller.decisions
        self.worker = None
        self.thread = None
        self.ads = []
        self.profile_store = ProfileStore(ROOT, DEFAULT_CONFIG)
        self.active_profile_id = self.profile_store.active_profile_id
        self.config_data = self.profile_store.load_config(self.active_profile_id)
        self._profile_display_to_id = {}
        self.profile_var = tk.StringVar(value="")
        self.category_var = tk.StringVar(value="")
        self.subcategory_var = tk.StringVar(value="")
        self._category_display_to_id = {}
        self._subcategory_display_to_id = {}
        self._category_field_vars = {}
        self._category_field_option_maps = {}
        self._rendered_category_id = None
        self._rendered_subcategory_id = None
        self._active_run_id = None
        self._active_run_db_path = None
        self._collection_pending = False
        self._details_pending = False
        self._keyword_auto_send_pending = False
        self._keyword_authorized = False
        self._active_keyword = ""
        self.build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(150, self.poll)

    def build(self):
        """Build a compact, resizable layout with actions kept above the results list."""
        outer = ttk.Frame(self)
        outer.pack(fill="both", expand=True)

        self.home_frame = ttk.Frame(outer, padding=28)
        self.home_frame.pack(fill="both", expand=True)
        ttk.Label(self.home_frame, text="Divar Browser", font=("", 18, "bold")).pack(pady=(40, 12))
        ttk.Label(self.home_frame, text="مسیر کاری موردنظر را انتخاب کنید.", justify="center").pack(pady=(0, 24))
        ttk.Button(
            self.home_frame, text="استخراج بر اساس کلمه کلیدی",
            command=self.open_keyword_dialog,
        ).pack(fill="x", ipady=12, pady=8)
        ttk.Button(
            self.home_frame, text="استخراج آگهی‌ها (فرم فعلی)",
            command=self.open_legacy_workspace,
        ).pack(fill="x", ipady=12, pady=8)

        self.workspace = ttk.Frame(outer)
        profile_bar = ttk.Frame(self.workspace, padding=(10, 8, 10, 0))
        profile_bar.pack(fill="x")
        ttk.Button(profile_bar, text="صفحه اصلی", command=self.show_home).pack(side="left", padx=2)
        ttk.Label(profile_bar, text="پروفایل فعال").pack(side="right", padx=(0, 6))
        self.profile_combo = ttk.Combobox(
            profile_bar, textvariable=self.profile_var, state="readonly", width=18
        )
        self.profile_combo.pack(side="right", padx=4)
        self.profile_combo.bind("<<ComboboxSelected>>", self.on_profile_selected)
        ttk.Button(profile_bar, text="جدید", command=self.add_profile).pack(side="right", padx=2)
        ttk.Button(profile_bar, text="تغییر نام", command=self.rename_profile).pack(side="right", padx=2)
        ttk.Button(profile_bar, text="حذف", command=self.delete_profile).pack(side="right", padx=2)

        root = ttk.Frame(self.workspace, padding=10)
        root.pack(fill="both", expand=True)
        self.refresh_profile_choices()

        root.columnconfigure(0, weight=1)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(8, weight=1)

        ttk.Label(root, text="لینک گروه دیوار").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self.group = tk.StringVar(value=self.config_data["group_url"])
        ttk.Entry(root, textvariable=self.group).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(3, 7)
        )

        category_frame = ttk.LabelFrame(root, text="دسته‌بندی و ویژگی‌های اختصاصی", padding=8)
        category_frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 7))
        category_frame.columnconfigure(0, weight=1)
        category_frame.columnconfigure(1, weight=1)
        category_top = ttk.Frame(category_frame)
        category_top.grid(row=0, column=0, columnspan=2, sticky="ew")
        category_top.columnconfigure(0, weight=1)
        category_top.columnconfigure(1, weight=1)
        ttk.Label(category_top, text="دسته").grid(row=0, column=1, sticky="e", padx=4)
        self.category_combo = ttk.Combobox(category_top, textvariable=self.category_var, state="readonly")
        self.category_combo.grid(row=1, column=1, sticky="ew", padx=4)
        self.category_combo.bind("<<ComboboxSelected>>", self.on_category_selected)
        ttk.Label(category_top, text="زیردسته").grid(row=0, column=0, sticky="e", padx=4)
        self.subcategory_combo = ttk.Combobox(category_top, textvariable=self.subcategory_var, state="readonly")
        self.subcategory_combo.grid(row=1, column=0, sticky="ew", padx=4)
        self.subcategory_combo.bind("<<ComboboxSelected>>", self.on_subcategory_selected)
        self.category_fields_frame = ttk.Frame(category_frame)
        self.category_fields_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(7, 0))
        ttk.Label(
            category_frame,
            text="این ویژگی‌ها در تنظیمات همین پروفایل ذخیره می‌شوند؛ اتصال آن‌ها به فیلتر جست‌وجوی دیوار در فاز بعد انجام می‌شود.",
            wraplength=850, justify="right",
        ).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(5, 0))
        ttk.Button(
            category_frame, text="مدیریت فیلترهای ذخیره‌شده",
            command=self.open_filter_manager,
        ).grid(row=3, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(
            category_frame, text="مرور درخت دسته‌بندی‌ها",
            command=self.open_category_explorer,
        ).grid(row=4, column=0, columnspan=2, sticky="e", pady=(5, 0))
        self.refresh_category_controls()

        ttk.Label(root, text="متن پیام").grid(
            row=3, column=0, columnspan=2, sticky="w"
        )
        self.message = tk.StringVar(value=self.config_data.get("message", "سلام"))
        ttk.Entry(root, textvariable=self.message).grid(
            row=4, column=0, columnspan=2, sticky="ew", pady=(3, 7)
        )

        action_bar = ttk.Frame(root)
        action_bar.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        action_buttons = [
            ("۱. اجرای Chrome", self.start),
            ("۲. جمع‌آوری آگهی‌ها", self.open_collect_dialog),
            ("۳. استخراج جزئیات", self.extract_details),
            ("بررسی ساختار صفحه", lambda: self.controller.command("diagnose")),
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
        send_bar.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(0, 5))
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
        ).grid(row=7, column=0, columnspan=2, sticky="w")

        list_frame = ttk.Frame(root)
        list_frame.grid(row=8, column=0, columnspan=2, sticky="nsew", pady=3)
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
            row=9, column=0, columnspan=2, sticky="ew", pady=(3, 5)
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
            row=10, column=0, columnspan=2, sticky="ew", pady=(2, 0)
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
        self.workspace.pack(fill="both", expand=True)
        self.workspace.pack_forget()

    def show_home(self):
        if self.thread and self.thread.is_alive():
            messagebox.showwarning("عملیات فعال است", "ابتدا عملیات جاری را متوقف یا تمام کنید.", parent=self)
            return
        self.workspace.pack_forget()
        self.home_frame.pack(fill="both", expand=True)

    def open_legacy_workspace(self):
        self.home_frame.pack_forget()
        self.workspace.pack(fill="both", expand=True)

    def open_keyword_dialog(self):
        """Show a compact, responsive dialog for keyword and requested ad count."""
        from extraction.search import normalize_keyword_request

        dialog = tk.Toplevel(self)
        dialog.title("جستجو و استخراج با کلمه کلیدی")
        dialog.transient(self)
        dialog.resizable(True, False)
        dialog.minsize(320, 220)

        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)

        ttk.Label(
            frame, text="کلمه کلیدی موردنظر را وارد کنید:",
            justify="right", anchor="e",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 7))

        keyword_var = tk.StringVar()
        keyword_entry = ttk.Entry(frame, textvariable=keyword_var, justify="right")
        keyword_entry.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        ttk.Label(
            frame, text="چند آگهی استخراج شود؟",
            justify="right", anchor="e",
        ).grid(row=2, column=0, sticky="ew", pady=(0, 5))
        count_var = tk.StringVar(value="30")
        count_entry = ttk.Entry(frame, textvariable=count_var, justify="center")
        count_entry.grid(row=3, column=0, sticky="ew", pady=(0, 12))

        def begin():
            try:
                request = normalize_keyword_request({
                    "keyword": keyword_var.get(),
                    "target_count": count_var.get(),
                    "message": self.config_data.get("message", "سلام"),
                })
            except ValueError as exc:
                messagebox.showerror("ورودی نامعتبر", str(exc), parent=dialog)
                keyword_entry.focus_set()
                return

            if self._collection_pending or self._details_pending or (
                self.thread and self.thread.is_alive()
                and getattr(self.worker, "collecting", False)
            ):
                messagebox.showwarning(
                    "عملیات فعال است",
                    "ابتدا عملیات جاری را تمام یا متوقف کنید.",
                    parent=dialog,
                )
                return

            self._save_profile_config()
            if not self.thread or not self.thread.is_alive():
                self.start()
            if not self.thread or not self.thread.is_alive():
                messagebox.showerror(
                    "Chrome", "مرورگر راه‌اندازی نشد؛ گزارش وضعیت را بررسی کنید.",
                    parent=dialog,
                )
                return

            self.config_data["max_ads_per_run"] = request["target_count"]
            self._save_profile_config()
            self._active_keyword = request["keyword"]
            self._keyword_started_at = datetime.now(timezone.utc).isoformat()
            self._keyword_auto_send_pending = True
            self._keyword_authorized = False
            self._collection_pending = True
            self.controller.command("keyword_search", request)
            self.open_legacy_workspace()
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, sticky="ew")
        buttons.columnconfigure(0, weight=1)
        ttk.Button(
            buttons, text="شروع جستجو و استخراج", command=begin,
        ).grid(row=0, column=1, sticky="e")
        ttk.Button(
            buttons, text="انصراف", command=dialog.destroy,
        ).grid(row=0, column=0, sticky="w")

        keyword_entry.bind("<Return>", lambda _event: begin())
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        keyword_entry.focus_set()
        dialog.grab_set()
        dialog.update_idletasks()
        width = max(320, min(520, self.winfo_width() - 40))
        height = 225
        x = self.winfo_rootx() + max(0, (self.winfo_width() - width) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - height) // 2)
        dialog.geometry(f"{width}x{height}+{x}+{y}")

    def _load_keyword_result_records(self):
        """Load the latest detail snapshot for ads collected by the active keyword run."""
        path = self.config_data.get("_extracted_details_file")
        wanted_ids = {
            str(url).rstrip("/").split("/")[-1].split("?")[0]
            for url in self.ads
        }
        latest = {}
        if not path or not Path(path).exists():
            return []
        try:
            with Path(path).open("r", encoding="utf-8") as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    ad_id = str(record.get("ad_id") or "")
                    extracted_at = str(record.get("extracted_at") or "")
                    started_at = getattr(self, "_keyword_started_at", "")
                    if ad_id in wanted_ids and extracted_at >= started_at:
                        latest[ad_id] = record
        except (OSError, UnicodeError) as exc:
            messagebox.showerror("خواندن جزئیات", f"فایل جزئیات خوانده نشد: {exc}", parent=self)
            return []
        return list(latest.values())

    def _save_keyword_result_message(self, message_widget):
        message = message_widget.get("1.0", "end-1c").strip()
        if not message:
            messagebox.showwarning("متن پیام", "متن پیام را وارد کنید.", parent=self)
            return False
        if len(message) > 2000:
            messagebox.showwarning("متن پیام", "طول پیام نباید بیشتر از ۲۰۰۰ نویسه باشد.", parent=self)
            return False
        self.message.set(message)
        self.config_data["message"] = message
        self._save_profile_config()
        if self.worker is not None:
            self.worker.config["message"] = message
        return True

    def open_keyword_results(self):
        """Show all available details for the current keyword before any chat action."""
        records = self._load_keyword_result_records()
        dialog = tk.Toplevel(self)
        dialog.title(f"نتایج جستجوی کلمه کلیدی: {self._active_keyword}")
        dialog.transient(self)
        dialog.geometry("1100x720")
        dialog.minsize(620, 460)
        dialog.rowconfigure(1, weight=1)
        dialog.columnconfigure(0, weight=1)

        heading = ttk.Frame(dialog, padding=(12, 10))
        heading.grid(row=0, column=0, sticky="ew")
        ttk.Label(
            heading,
            text=f"کلمه کلیدی: {self._active_keyword}    |    آگهی‌های پیدا‌شده: {len(self.ads)}    |    جزئیات ذخیره‌شده: {len(records)}",
            justify="right",
        ).pack(fill="x")

        content = ttk.Frame(dialog, padding=(12, 0, 12, 8))
        content.grid(row=1, column=0, sticky="nsew")
        content.rowconfigure(0, weight=1)
        content.rowconfigure(2, weight=1)
        content.columnconfigure(0, weight=1)

        columns = ("title", "price", "location", "phone")
        table = ttk.Treeview(content, columns=columns, show="headings", height=9)
        headings = {
            "title": ("عنوان آگهی", 320),
            "price": ("قیمت", 140),
            "location": ("موقعیت", 180),
            "phone": ("شماره تماس", 130),
        }
        for key, (label, width) in headings.items():
            table.heading(key, text=label)
            table.column(key, width=width, minwidth=80, anchor="e")
        table.grid(row=0, column=0, sticky="nsew")
        table_scroll = ttk.Scrollbar(content, orient="vertical", command=table.yview)
        table_scroll.grid(row=0, column=1, sticky="ns")
        table.configure(yscrollcommand=table_scroll.set)

        for index, record in enumerate(records):
            table.insert(
                "", "end", iid=str(index),
                values=(
                    record.get("title", ""),
                    record.get("price", ""),
                    record.get("location", ""),
                    record.get("phone", ""),
                ),
            )

        ttk.Label(content, text="تمام جزئیات رکورد انتخاب‌شده (از جمله توضیحات، ویژگی‌ها، تصاویر و هشدارهای استخراج):").grid(
            row=1, column=0, sticky="e", pady=(8, 4)
        )
        details = tk.Text(content, height=10, wrap="word")
        details.grid(row=2, column=0, sticky="nsew")
        details_scroll = ttk.Scrollbar(content, orient="vertical", command=details.yview)
        details_scroll.grid(row=2, column=1, sticky="ns")
        details.configure(yscrollcommand=details_scroll.set, state="disabled")

        def show_record(_event=None):
            selected = table.selection()
            if not selected:
                return
            record = records[int(selected[0])]
            details.configure(state="normal")
            details.delete("1.0", "end")
            details.insert("1.0", json.dumps(record, ensure_ascii=False, indent=2))
            details.configure(state="disabled")

        table.bind("<<TreeviewSelect>>", show_record)
        if records:
            table.selection_set("0")
            show_record()

        message_frame = ttk.LabelFrame(dialog, text="پیام آماده برای ارسال در چت", padding=10)
        message_frame.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 8))
        message_frame.columnconfigure(0, weight=1)
        message_widget = tk.Text(message_frame, height=4, wrap="word")
        message_widget.grid(row=0, column=0, sticky="ew")
        message_widget.insert("1.0", self.config_data.get("message", "سلام"))

        actions = ttk.Frame(dialog, padding=(12, 0, 12, 12))
        actions.grid(row=3, column=0, sticky="ew")
        ttk.Label(
            actions,
            text=(
                "ارسال فقط پس از تأیید رضایت و انتخاب صریح شما انجام می‌شود. "
                "اطلاعات ذخیره‌شده حتی در صورت بروز HTTP 429 باقی می‌ماند."
            ),
            wraplength=680, justify="right",
        ).pack(side="right", fill="x", expand=True)

        def send_selected_result():
            selected = table.selection()
            if not selected:
                messagebox.showwarning("انتخاب آگهی", "ابتدا یک آگهی را انتخاب کنید.", parent=dialog)
                return
            if not self._keyword_authorized:
                messagebox.showwarning("رضایت ثبت نشده", "برای این فهرست تأیید رضایت ثبت نشده است؛ ارسال غیرفعال است.", parent=dialog)
                return
            if not self._save_keyword_result_message(message_widget):
                return
            record = records[int(selected[0])]
            self.controller.command("process_urls", [record["url"]])
            self.status.set("پردازش چت آگهی انتخاب‌شده در صف قرار گرفت.")

        def send_all_results():
            if not records:
                messagebox.showwarning("فهرست خالی", "هیچ جزئیات ذخیره‌شده‌ای برای ارسال وجود ندارد.", parent=dialog)
                return
            if not self._keyword_authorized:
                messagebox.showwarning("رضایت ثبت نشده", "برای این فهرست تأیید رضایت ثبت نشده است؛ ارسال غیرفعال است.", parent=dialog)
                return
            if not messagebox.askyesno(
                "تأیید ارسال گروهی",
                f"پیام برای حداکثر {len(records)} آگهی دارای جزئیات ارسال شود؟",
                parent=dialog,
            ):
                return
            if not self._save_keyword_result_message(message_widget):
                return
            selected_urls = [record["url"] for record in records]
            self.controller.command("process_urls", selected_urls)
            self.status.set(
                f"پردازش چت {len(selected_urls)} آگهیِ دارای جزئیات در صف قرار گرفت."
            )

        def export_keyword_results():
            if not records:
                messagebox.showwarning("خروجی Excel", "هیچ جزئیات ذخیره‌شده‌ای برای خروجی وجود ندارد.", parent=dialog)
                return
            output_path = self.config_data.get("_excel_export_file")
            if not output_path:
                messagebox.showerror("خروجی Excel", "مسیر خروجی پروفایل فعال مشخص نیست.", parent=dialog)
                return
            try:
                result = export_records(
                    records,
                    output_path,
                    profile_id=self.config_data.get("_profile_id", self.active_profile_id),
                    profile_name=self.config_data.get("_profile_name", ""),
                    keyword=self._active_keyword,
                )
            except Exception as exc:
                messagebox.showerror("خطای خروجی Excel", str(exc), parent=dialog)
                return
            messagebox.showinfo(
                "خروجی Excel ذخیره شد",
                f"فایل پروفایل «{self.config_data.get('_profile_name', '')}» به‌روزرسانی شد.\n"
                f"رکورد جدید: {result['added']}\n"
                f"رکورد به‌روزشده: {result['updated']}\n"
                f"مجموع آگهی‌ها: {result['total']}\n\n{result['path']}",
                parent=dialog,
            )

        ttk.Button(actions, text="ذخیره در Excel", command=export_keyword_results).pack(side="left", padx=4)
        ttk.Button(actions, text="ارسال در چت آگهی انتخاب‌شده", command=send_selected_result).pack(side="left", padx=4)
        ttk.Button(actions, text="ارسال گروهی", command=send_all_results).pack(side="left", padx=4)
        ttk.Button(actions, text="بستن", command=dialog.destroy).pack(side="left", padx=4)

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

    def _capture_category_fields(self):
        category_id = self._rendered_category_id or self.config_data.get("category_id", "real_estate")
        subcategory_id = self._rendered_subcategory_id or self.config_data.get("subcategory_id", "residential_sale")
        values = {}
        for field_id, variable in self._category_field_vars.items():
            value = variable.get().strip()
            value = self._category_field_option_maps.get(field_id, {}).get(value, value)
            if value:
                values[field_id] = value
        filter_sets = dict(self.config_data.get("category_filter_sets", {}))
        filter_sets[category_id] = values
        self.config_data["category_id"] = category_id
        self.config_data["subcategory_id"] = subcategory_id
        self.config_data["category_filter_sets"] = filter_sets

    def _save_profile_config(self):
        self.config_data["group_url"] = self.group.get().strip()
        self.config_data["message"] = self.message.get()
        self._capture_category_fields()
        self.profile_store.save_config(self.active_profile_id, self.config_data)

    def refresh_category_controls(self):
        categories = list_categories()
        self._category_display_to_id = {label: key for key, label in categories}
        self.category_combo.configure(values=[label for _key, label in categories])
        category_id = self.config_data.get("category_id", "real_estate")
        if category_id not in {key for key, _label in categories}:
            category_id = "real_estate"
        self.category_var.set(next(label for key, label in categories if key == category_id))
        self._refresh_subcategory_controls(category_id)

    def _refresh_subcategory_controls(self, category_id):
        subcategories = list_subcategories(category_id)
        self._subcategory_display_to_id = {label: key for key, label in subcategories}
        self.subcategory_combo.configure(values=[label for _key, label in subcategories])
        selected = self.config_data.get("subcategory_id")
        if selected not in {key for key, _label in subcategories}:
            selected = subcategories[0][0]
        self.subcategory_var.set(next(label for key, label in subcategories if key == selected))
        self.config_data["category_id"] = category_id
        self.config_data["subcategory_id"] = selected
        self._rendered_category_id = category_id
        self._rendered_subcategory_id = selected
        self.render_category_fields(category_id)

    def on_category_selected(self, _event=None):
        self._capture_category_fields()
        category_id = self._category_display_to_id.get(self.category_var.get())
        if not category_id:
            return
        self.config_data["category_id"] = category_id
        self.config_data["subcategory_id"] = ""
        self._refresh_subcategory_controls(category_id)

    def on_subcategory_selected(self, _event=None):
        subcategory_id = self._subcategory_display_to_id.get(self.subcategory_var.get())
        if subcategory_id:
            self._rendered_subcategory_id = subcategory_id
            self.config_data["subcategory_id"] = subcategory_id

    def render_category_fields(self, category_id):
        for child in self.category_fields_frame.winfo_children():
            child.destroy()
        self._category_field_vars = {}
        self._category_field_option_maps = {}
        saved = self.config_data.get("category_filter_sets", {}).get(category_id, {})
        for index, field in enumerate(get_fields(category_id)):
            row, column = divmod(index, 2)
            cell = ttk.Frame(self.category_fields_frame)
            cell.grid(row=row, column=column, sticky="ew", padx=4, pady=3)
            cell.columnconfigure(0, weight=1)
            ttk.Label(cell, text=field["label"]).grid(row=0, column=0, sticky="e")
            field_id = field["id"]
            variable = tk.StringVar(value=str(saved.get(field_id, "")))
            self._category_field_vars[field_id] = variable
            if field["type"] == "select":
                options = field["options"]
                self._category_field_option_maps[field_id] = {label: key for key, label in options.items()}
                variable.set(options.get(variable.get(), ""))
                widget = ttk.Combobox(
                    cell, textvariable=variable, state="readonly", values=list(options.values())
                )
            else:
                widget = ttk.Entry(cell, textvariable=variable, justify="right")
            widget.grid(row=1, column=0, sticky="ew")
        for column in range(2):
            self.category_fields_frame.columnconfigure(column, weight=1)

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
        self.refresh_category_controls()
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
            self._save_profile_config()
            profile = self.profile_store.create(name)
            self.profile_store.set_active(profile["id"])
            self.active_profile_id = profile["id"]
            self.config_data = self.profile_store.load_config(profile["id"])
            self.group.set(self.config_data["group_url"])
            self.message.set(self.config_data.get("message", "سلام"))
            self.refresh_category_controls()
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
            self.refresh_category_controls()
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
        self._capture_category_fields()
        try:
            normalize_filter_values(
                self.config_data.get("category_id", "real_estate"),
                self.config_data.get("category_filter_sets", {}).get(
                    self.config_data.get("category_id", "real_estate"), {}
                ),
            )
        except ValueError as exc:
            messagebox.showerror("ویژگی نامعتبر", str(exc), parent=self)
            return
        self._save_profile_config()
        self.worker = self.controller.start(dict(self.config_data))
        self.thread = self.controller.thread

    def _worker_ready(self):
        if not self.thread or not self.thread.is_alive():
            messagebox.showwarning(
                "Chrome اجرا نشده",
                "ابتدا دکمه «اجرای Chrome» را بزنید."
            )
            return False
        return True

    def extract_details(self):
        if not self._worker_ready():
            return
        if not self.ads:
            messagebox.showwarning("فهرست خالی", "ابتدا آگهی‌ها را جمع‌آوری کنید.", parent=self)
            return
        if self._collection_pending or self._details_pending or getattr(self.worker, "collecting", False):
            messagebox.showwarning("عملیات فعال است", "ابتدا عملیات جاری را متوقف یا تمام کنید.", parent=self)
            return
        self._details_pending = True
        self.controller.command("extract_details")
        self.status.set(f"استخراج جزئیات {len(self.ads)} آگهی در صف قرار گرفت...")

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
        self._save_profile_config()
        self.worker.config["message"] = self.config_data["message"]
        self.controller.command("process_one", self.ads[index])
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
        self._save_profile_config()
        self.worker.config["message"] = self.config_data["message"]
        self.controller.command("process")
        self.status.set("ارسال گروهی در صف پردازش قرار گرفت...")

    def open_category_explorer(self):
        """Open the discovered catalog matching the city in the current group URL."""
        city = city_from_divar_url(self.group.get())
        if not city:
            messagebox.showerror(
                "شهر نامشخص",
                "ابتدا یک لینک معتبر شهر یا دسته دیوار در کادر لینک گروه وارد کنید.",
                parent=self,
            )
            return

        catalog_path = catalog_path_for_city(ROOT, city)
        if not catalog_path.is_file():
            messagebox.showwarning(
                "کاتالوگ پیدا نشد",
                f"فایل کاتالوگ این شهر وجود ندارد:\n{catalog_path}\n\n"
                "فایل JSON خروجی کشف دسته‌بندی را در این مسیر قرار دهید.",
                parent=self,
            )
            return

        def apply_category(url, node):
            self.group.set(url)
            self.config_data["group_url"] = url
            self._save_profile_config()
            self.status.set(f"دسته «{node.get('title', node['id'])}» انتخاب شد.")

        try:
            CategoryExplorerDialog(self, catalog_path, apply_category)
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror(
                "بارگذاری کاتالوگ",
                f"کاتالوگ دسته‌بندی قابل بارگذاری نیست:\n{exc}",
                parent=self,
            )

    def open_filter_manager(self):
        repository = FilterRepository(self.config_data["_db_path"])
        FilterManagerDialog(self, repository, self.run_saved_filter)

    def run_saved_filter(self, filter_data):
        if not self._worker_ready():
            return False
        if self._collection_pending or self._active_run_id or getattr(self.worker, "collecting", False):
            messagebox.showwarning(
                "عملیات فعال است",
                "تا پایان جمع‌آوری یا اجرای فیلتر فعلی، فیلتر دیگری اجرا نمی‌شود.",
                parent=self,
            )
            return False
        try:
            spec = normalize_filter_spec(filter_data)
            self._save_profile_config()
            self.config_data["group_url"] = spec["search_url"]
            self.config_data["max_ads_per_run"] = spec["target_count"]
            self.config_data["category_id"] = spec["category_id"]
            self.config_data["subcategory_id"] = spec["subcategory_id"]
            filter_sets = dict(self.config_data.get("category_filter_sets", {}))
            filter_sets[spec["category_id"]] = dict(spec["category_fields"])
            self.config_data["category_filter_sets"] = filter_sets
            self.group.set(spec["search_url"])
            self.refresh_category_controls()
            self._save_profile_config()
            repository = FilterRepository(self.config_data["_db_path"])
            run_id = repository.start_run(filter_data.get("id"), spec)
        except (ValueError, KeyError) as exc:
            messagebox.showerror("فیلتر نامعتبر", str(exc), parent=self)
            return False
        except Exception as exc:
            messagebox.showerror("اجرای فیلتر", f"ثبت اجرای فیلتر ناموفق بود: {exc}", parent=self)
            return False
        self._active_run_id = run_id
        self._active_run_db_path = self.config_data["_db_path"]
        self._collection_pending = True
        self.ads = []
        self.worker.ads = []
        self.listbox.delete(0, tk.END)
        self.controller.command("run_filter", spec)
        self.status.set(f"فیلتر «{spec['name']}» برای {spec['target_count']} آگهی در صف اجرا قرار گرفت.")
        return True

    def _finish_active_run(self, status, result_count=0, reason=""):
        if not self._active_run_id or not self._active_run_db_path:
            return
        try:
            FilterRepository(self._active_run_db_path).finish_run(
                self._active_run_id, status, result_count, reason
            )
        except Exception as exc:
            self.status.set(f"ثبت نتیجه اجرای فیلتر ناموفق بود: {exc}")
        finally:
            self._active_run_id = None
            self._active_run_db_path = None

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
            self._save_profile_config()
            if self._collection_pending or getattr(self.worker, "collecting", False):
                messagebox.showwarning("عملیات فعال است", "جمع‌آوری دیگری در حال اجراست.", parent=dialog)
                return
            self._collection_pending = True
            self.controller.command("collect", ad_limit)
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

    def _extracted_result_count(self):
        if not getattr(self.worker, "collecting", False):
            return len(getattr(self.worker, "ads", self.ads))
        path = self.config_data.get("_extracted_ids_file")
        try:
            return len([
                line for line in Path(path).read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]) if path else len(self.ads)
        except (OSError, UnicodeError):
            return len(self.ads)

    def stop(self):
        self.controller.stop()
        self.worker = self.controller.worker
        self.thread = self.controller.thread
        self.status.set("درخواست توقف ثبت شد...")

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind in ("status", "progress"):
                    if kind == "status" and value == "برنامه متوقف شد.":
                        self._collection_pending = False
                        self._finish_active_run(
                            "stopped", self._extracted_result_count(), "worker_stopped"
                        )
                    self.status.set(value)
                elif kind == "ads":
                    self.ads = value
                    self.listbox.delete(0, tk.END)
                    for url in value:
                        self.listbox.insert(tk.END, url)
                elif kind == "detail_progress":
                    self.status.set(value)
                elif kind == "details_complete":
                    self._details_pending = False
                    self.status.set(
                        f"استخراج جزئیات تمام شد؛ {value.get('records', 0)} موفق، "
                        f"{value.get('errors', 0)} ناموفق. فایل: {value.get('path', '')}"
                    )
                    if self._keyword_auto_send_pending:
                        self._keyword_auto_send_pending = False
                        self.status.set(
                            "استخراج جزئیات تمام شد؛ صفحه بررسی اطلاعات و آماده‌سازی پیام باز می‌شود. "
                            "ارسال فقط با انتخاب شما انجام خواهد شد."
                        )
                        self.open_keyword_results()
                    else:
                        messagebox.showinfo("استخراج جزئیات", self.status.get(), parent=self)
                elif kind == "details_stopped":
                    self._details_pending = False
                    was_keyword_run = self._keyword_auto_send_pending
                    self._keyword_auto_send_pending = False
                    reason = "محدودیت HTTP 429" if value.get("reason") == "http_429" else "درخواست کاربر"
                    self.status.set(
                        f"استخراج جزئیات متوقف شد؛ {value.get('records', 0)} رکورد ذخیره شد. علت: {reason}"
                    )
                    if was_keyword_run and value.get("records", 0) > 0:
                        self.open_keyword_results()
                elif kind == "diagnostic":
                    self.status.set(f"گزارش ساختار صفحه ذخیره شد: {value}")
                    messagebox.showinfo("گزارش آماده شد", f"گزارش ساختار صفحه ذخیره شد:\n{value}")
                elif kind == "collection_complete":
                    self._collection_pending = False
                    self._finish_active_run("completed", value)
                    if value < 1:
                        self._keyword_auto_send_pending = False
                        self._keyword_authorized = False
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
                            if self._keyword_auto_send_pending:
                                self._keyword_authorized = True
                        elif approved:
                            self._keyword_authorized = False
                            self.status.set("ساخت فایل رضایت ناموفق بود؛ ارسال غیرفعال می‌ماند.")
                            messagebox.showerror(
                                "خطا در ساخت فایل رضایت",
                                "فایل رضایت ساخته نشد. هیچ پیامی ارسال نخواهد شد.",
                                parent=self,
                            )
                        else:
                            self._keyword_authorized = False
                            self.status.set("تأیید نشد؛ فایل رضایت ساخته نشد و ارسال مجاز نیست. صفحه بررسی نتایج پس از استخراج باز می‌شود.")
                elif kind == "collection_stopped":
                    self._collection_pending = False
                    self._keyword_auto_send_pending = False
                    self._keyword_authorized = False
                    status = "rate_limited" if value == "http_429" else "stopped"
                    self._finish_active_run(status, len(self.ads), value)
                elif kind == "finished":
                    self.status.set(value)
                elif kind == "error":
                    self._collection_pending = False
                    self._details_pending = False
                    self._keyword_auto_send_pending = False
                    self._keyword_authorized = False
                    self._finish_active_run("failed", len(self.ads), value)
                    self.status.set(value)
                    messagebox.showerror("خطا", value)
        except queue.Empty:
            pass
        self.after(150, self.poll)

    def close(self):
        if self.thread and self.thread.is_alive():
            if not messagebox.askyesno("خروج", "عملیات متوقف و برنامه بسته شود؟"):
                return
            self._finish_active_run(
                "stopped", self._extracted_result_count(), "application_closed"
            )
            self.stop()
            self.after(1000, self.destroy)
        else:
            self._finish_active_run(
                "stopped", self._extracted_result_count(), "application_closed"
            )
            self.destroy()
