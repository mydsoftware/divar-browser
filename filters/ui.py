"""Tkinter dialogs for profile-scoped saved filters and search history."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from categories import get_fields, list_categories, list_subcategories
from filters.spec import normalize_filter_spec


class FilterFormDialog(tk.Toplevel):
    def __init__(self, parent, repository, filter_data=None, on_saved=None):
        super().__init__(parent)
        self.repository = repository
        self.filter_data = dict(filter_data or {})
        self.on_saved = on_saved
        self.title("ویرایش فیلتر" if filter_data else "فیلتر جدید")
        self.geometry("780x700")
        self.minsize(620, 560)
        self.transient(parent)
        self.grab_set()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        canvas = tk.Canvas(self, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        body = ttk.Frame(canvas, padding=14)
        window_id = canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window_id, width=e.width))
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)

        self.name_var = tk.StringVar(value=self.filter_data.get("name", ""))
        self.city_var = tk.StringVar(value=self.filter_data.get("city", ""))
        self.neighborhood_var = tk.StringVar(value=self.filter_data.get("neighborhood", ""))
        self.url_var = tk.StringVar(value=self.filter_data.get("search_url", ""))
        self.target_var = tk.StringVar(value=str(self.filter_data.get("target_count", 10)))
        self.category_var = tk.StringVar()
        self.subcategory_var = tk.StringVar()
        self._category_ids = {}
        self._subcategory_ids = {}
        self._field_vars = {}
        self._field_options = {}

        self._entry(body, "نام فیلتر", self.name_var, 0, 0, 2)
        self._entry(body, "شهر (عنوان/متادیتا)", self.city_var, 1, 0)
        self._entry(body, "محله (عنوان/متادیتا)", self.neighborhood_var, 1, 1)
        self._entry(body, "تعداد هدف آگهی", self.target_var, 2, 0)
        self._entry(body, "لینک کامل جست‌وجوی دیوار", self.url_var, 2, 1)

        category_frame = ttk.LabelFrame(body, text="دسته‌بندی و ویژگی‌ها", padding=8)
        category_frame.grid(row=3, column=0, columnspan=2, sticky="ew", pady=6)
        category_frame.columnconfigure(0, weight=1)
        category_frame.columnconfigure(1, weight=1)
        categories = list_categories()
        self._category_ids = {label: key for key, label in categories}
        category_id = self.filter_data.get("category_id", "real_estate")
        category_label = next((label for key, label in categories if key == category_id), categories[0][1])
        self.category_var.set(category_label)
        ttk.Label(category_frame, text="دسته").grid(row=0, column=1, sticky="e", padx=4)
        self.category_combo = ttk.Combobox(
            category_frame, textvariable=self.category_var, state="readonly",
            values=list(self._category_ids),
        )
        self.category_combo.grid(row=1, column=1, sticky="ew", padx=4)
        self.category_combo.bind("<<ComboboxSelected>>", self._category_changed)
        ttk.Label(category_frame, text="زیردسته").grid(row=0, column=0, sticky="e", padx=4)
        self.subcategory_combo = ttk.Combobox(category_frame, textvariable=self.subcategory_var, state="readonly")
        self.subcategory_combo.grid(row=1, column=0, sticky="ew", padx=4)
        self.fields_frame = ttk.Frame(category_frame)
        self.fields_frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self._refresh_subcategories(category_id)

        keyword_frame = ttk.LabelFrame(body, text="شرط‌های متن آگهی", padding=8)
        keyword_frame.grid(row=4, column=0, columnspan=2, sticky="ew", pady=6)
        keyword_frame.columnconfigure(0, weight=1)
        keyword_frame.columnconfigure(1, weight=1)
        ttk.Label(keyword_frame, text="واژه‌های شامل (همه باید وجود داشته باشند)").grid(row=0, column=1, sticky="e")
        ttk.Label(keyword_frame, text="واژه‌های مستثنا (وجود هرکدام، آگهی را رد می‌کند)").grid(row=0, column=0, sticky="e")
        self.include_text = tk.Text(keyword_frame, height=4, wrap="word")
        self.exclude_text = tk.Text(keyword_frame, height=4, wrap="word")
        self.include_text.grid(row=1, column=1, sticky="ew", padx=(4, 8))
        self.exclude_text.grid(row=1, column=0, sticky="ew", padx=(8, 4))
        self.include_text.insert("1.0", "\n".join(self.filter_data.get("include_keywords", [])))
        self.exclude_text.insert("1.0", "\n".join(self.filter_data.get("exclude_keywords", [])))

        note = (
            "نکته: لینک را از صفحه دیوار پس از اعمال دسته، شهر، محله و فیلترهای سایت کپی کنید. "
            "برنامه پارامترهای URL دیوار را حدس نمی‌زند یا بازنویسی نمی‌کند. "
            "شهر/محله و ویژگی‌های دسته در فرم متادیتا هستند و برای اعمال واقعی باید در URL کپی‌شده باشند. "
            "شرط‌های شامل/مستثنا روی متن کارت‌های قابل مشاهده اعمال می‌شوند."
        )
        ttk.Label(body, text=note, wraplength=700, justify="right").grid(
            row=5, column=0, columnspan=2, sticky="ew", pady=8
        )
        buttons = ttk.Frame(body)
        buttons.grid(row=6, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="ذخیره", command=self._save).pack(side="right", padx=4)
        ttk.Button(buttons, text="انصراف", command=self.destroy).pack(side="right")

    def _entry(self, parent, label, variable, row, column, span=1):
        cell = ttk.Frame(parent)
        cell.grid(row=row, column=column, columnspan=span, sticky="ew", padx=4, pady=4)
        cell.columnconfigure(0, weight=1)
        ttk.Label(cell, text=label).grid(row=0, column=0, sticky="e")
        ttk.Entry(cell, textvariable=variable, justify="right").grid(row=1, column=0, sticky="ew")

    def _category_changed(self, _event=None):
        category_id = self._category_ids.get(self.category_var.get())
        if category_id:
            self._refresh_subcategories(category_id)

    def _refresh_subcategories(self, category_id):
        subs = list_subcategories(category_id)
        self._subcategory_ids = {label: key for key, label in subs}
        self.subcategory_combo.configure(values=list(self._subcategory_ids))
        selected = self.filter_data.get("subcategory_id")
        label = next((label for key, label in subs if key == selected), subs[0][1])
        self.subcategory_var.set(label)
        self._render_fields(category_id)

    def _render_fields(self, category_id):
        for child in self.fields_frame.winfo_children():
            child.destroy()
        self._field_vars = {}
        self._field_options = {}
        saved = self.filter_data.get("category_fields", {}) if category_id == self.filter_data.get("category_id", "real_estate") else {}
        for index, field in enumerate(get_fields(category_id)):
            row, col = divmod(index, 2)
            cell = ttk.Frame(self.fields_frame)
            cell.grid(row=row, column=col, sticky="ew", padx=4, pady=3)
            cell.columnconfigure(0, weight=1)
            ttk.Label(cell, text=field["label"]).grid(row=0, column=0, sticky="e")
            variable = tk.StringVar(value=str(saved.get(field["id"], "")))
            self._field_vars[field["id"]] = variable
            if field["type"] == "select":
                options = field["options"]
                self._field_options[field["id"]] = {label: key for key, label in options.items()}
                variable.set(options.get(variable.get(), ""))
                widget = ttk.Combobox(cell, textvariable=variable, state="readonly", values=list(options.values()))
            else:
                widget = ttk.Entry(cell, textvariable=variable, justify="right")
            widget.grid(row=1, column=0, sticky="ew")
        for col in range(2):
            self.fields_frame.columnconfigure(col, weight=1)

    def _save(self):
        category_id = self._category_ids.get(self.category_var.get())
        subcategory_id = self._subcategory_ids.get(self.subcategory_var.get())
        values = {}
        for field_id, variable in self._field_vars.items():
            value = variable.get().strip()
            value = self._field_options.get(field_id, {}).get(value, value)
            if value:
                values[field_id] = value
        payload = {
            "name": self.name_var.get(),
            "city": self.city_var.get(),
            "neighborhood": self.neighborhood_var.get(),
            "search_url": self.url_var.get(),
            "target_count": self.target_var.get(),
            "category_id": category_id,
            "subcategory_id": subcategory_id,
            "category_fields": values,
            "include_keywords": self.include_text.get("1.0", "end-1c"),
            "exclude_keywords": self.exclude_text.get("1.0", "end-1c"),
        }
        try:
            normalized = normalize_filter_spec(payload)
            saved = self.repository.save_filter(normalized, self.filter_data.get("id"))
        except (ValueError, KeyError) as exc:
            messagebox.showerror("فیلتر نامعتبر", str(exc), parent=self)
            return
        except Exception as exc:
            messagebox.showerror("ذخیره ناموفق", f"فیلتر ذخیره نشد: {exc}", parent=self)
            return
        if self.on_saved:
            self.on_saved(saved)
        self.destroy()


class FilterManagerDialog(tk.Toplevel):
    def __init__(self, parent, repository, on_run):
        super().__init__(parent)
        self.repository = repository
        self.on_run = on_run
        self.title("مدیریت فیلترهای ذخیره‌شده")
        self.geometry("760x440")
        self.minsize(600, 340)
        self.transient(parent)
        self.grab_set()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            self, columns=("name", "category", "city", "target"),
            show="headings", selectmode="browse"
        )
        for col, label, width in (
            ("name", "نام فیلتر", 230), ("category", "دسته", 130),
            ("city", "شهر / محله", 180), ("target", "تعداد هدف", 90)
        ):
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, anchor="e" if col == "name" else "center")
        self.tree.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns", pady=10)
        self.tree.configure(yscrollcommand=scrollbar.set)
        actions = ttk.Frame(self, padding=(10, 0, 10, 10))
        actions.grid(row=1, column=0, columnspan=2, sticky="ew")
        buttons = [
            ("جدید", self._new), ("ویرایش", self._edit), ("کپی", self._copy),
            ("حذف", self._delete), ("تاریخچه اجرا", self._history),
            ("اجرای فیلتر", self._run), ("بستن", self.destroy),
        ]
        for label, command in buttons:
            ttk.Button(actions, text=label, command=command).pack(side="right", padx=2)
        self.refresh()

    def refresh(self, selected_id=None):
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._items = {}
        category_labels = dict(list_categories())
        for item in self.repository.list_filters():
            self._items[item["id"]] = item
            location = " / ".join(part for part in (item["city"], item["neighborhood"]) if part)
            self.tree.insert(
                "", "end", iid=item["id"],
                values=(item["name"], category_labels.get(item["category_id"], item["category_id"]), location, item["target_count"]),
            )
        if selected_id and selected_id in self._items:
            self.tree.selection_set(selected_id)

    def _selected(self):
        selection = self.tree.selection()
        return self._items.get(selection[0]) if selection else None

    def _new(self):
        FilterFormDialog(self, self.repository, on_saved=lambda item: self.refresh(item["id"]))

    def _edit(self):
        item = self._selected()
        if item:
            FilterFormDialog(self, self.repository, item, on_saved=lambda saved: self.refresh(saved["id"]))

    def _copy(self):
        item = self._selected()
        if not item:
            return
        name = simpledialog.askstring("کپی فیلتر", "نام نسخه جدید را وارد کنید:", parent=self)
        if name is None:
            return
        try:
            copied = self.repository.copy_filter(item["id"], name)
            self.refresh(copied["id"])
        except Exception as exc:
            messagebox.showerror("کپی ناموفق", str(exc), parent=self)

    def _delete(self):
        item = self._selected()
        if not item:
            return
        if not messagebox.askyesno("حذف فیلتر", f"فیلتر «{item['name']}» حذف شود؟", parent=self):
            return
        try:
            self.repository.delete_filter(item["id"])
            self.refresh()
        except Exception as exc:
            messagebox.showerror("حذف ناموفق", str(exc), parent=self)

    def _run(self):
        item = self._selected()
        if not item:
            return
        if not messagebox.askyesno(
            "اجرای فیلتر",
            f"فیلتر «{item['name']}» اجرا شود؟\nChrome باید باز و آماده باشد.",
            parent=self,
        ):
            return
        if self.on_run(item):
            self.destroy()

    def _history(self):
        window = tk.Toplevel(self)
        window.title("تاریخچه اجرای فیلترها")
        window.geometry("820x360")
        window.columnconfigure(0, weight=1)
        window.rowconfigure(0, weight=1)
        tree = ttk.Treeview(
            window,
            columns=("filter", "status", "count", "started", "reason"),
            show="headings",
        )
        labels = {
            "filter": "فیلتر", "status": "وضعیت", "count": "تعداد",
            "started": "زمان شروع", "reason": "علت توقف",
        }
        widths = {"filter": 160, "status": 100, "count": 70, "started": 180, "reason": 240}
        for col, label in labels.items():
            tree.heading(col, text=label)
            tree.column(col, width=widths[col], anchor="center")
        tree.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        for run in self.repository.list_runs():
            tree.insert(
                "", "end",
                values=(run["filter_name"], run["status"], run["result_count"],
                        run["started_at"], run["stop_reason"]),
            )
