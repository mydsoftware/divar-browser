"""Searchable tree dialog for discovered Divar category catalogs."""
from __future__ import annotations

import webbrowser
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from categories.explorer import category_path, load_city_catalog, matching_node_ids


class CategoryExplorerDialog(tk.Toplevel):
    """Browse a validated city catalog and return a selected category URL."""

    def __init__(self, parent, catalog_path: str | Path, on_select):
        super().__init__(parent)
        self.parent = parent
        self.on_select = on_select
        self.catalog_path = Path(catalog_path)
        self.catalog = load_city_catalog(self.catalog_path.parents[2], self.catalog_path.stem)
        self.nodes = {node["id"]: node for node in self.catalog["nodes"]}
        self.title(f"مرور دسته‌بندی‌های دیوار — {self.catalog['city']}")
        self.geometry("760x590")
        self.minsize(420, 360)
        self.transient(parent)

        self.query_var = tk.StringVar()
        self.selection_var = tk.StringVar(value="یک دسته را از درخت انتخاب کنید.")
        self._tree_items: set[str] = set()

        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=1)

        summary = self.catalog.get("summary", {})
        complete = bool(self.catalog.get("complete"))
        state_text = "کاتالوگ کامل و تأییدشده" if complete else "کاتالوگ ناقص؛ بعضی شاخه‌ها ممکن است جا افتاده باشند"
        ttk.Label(
            outer,
            text=(
                f"شهر: {self.catalog['city']} | دسته‌ها: {len(self.nodes)} | "
                f"ریشه‌ها: {summary.get('root_categories', '—')} | {state_text}"
            ),
            justify="right",
            anchor="e",
            wraplength=700,
        ).grid(row=0, column=0, sticky="ew", pady=(0, 8))

        search_row = ttk.Frame(outer)
        search_row.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        search_row.columnconfigure(0, weight=1)
        ttk.Label(search_row, text="جستجوی دسته").grid(row=0, column=1, padx=(8, 0))
        search_entry = ttk.Entry(search_row, textvariable=self.query_var, justify="right")
        search_entry.grid(row=0, column=0, sticky="ew")
        self.query_var.trace_add("write", self._refresh_tree)

        tree_frame = ttk.Frame(outer)
        tree_frame.grid(row=2, column=0, sticky="nsew")
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            tree_frame,
            columns=("status", "url"),
            show="tree headings",
            selectmode="browse",
        )
        self.tree.heading("#0", text="دسته‌بندی")
        self.tree.heading("status", text="وضعیت")
        self.tree.heading("url", text="شناسه مسیر")
        self.tree.column("#0", width=290, minwidth=150, stretch=True)
        self.tree.column("status", width=95, minwidth=75, stretch=False, anchor="center")
        self.tree.column("url", width=210, minwidth=110, stretch=True)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ybar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        ybar.grid(row=0, column=1, sticky="ns")
        xbar = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.tree.xview)
        xbar.grid(row=1, column=0, sticky="ew")
        self.tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda _event: self.open_selected())

        details = ttk.LabelFrame(outer, text="مسیر دسته انتخاب‌شده", padding=8)
        details.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(
            details, textvariable=self.selection_var, justify="right",
            anchor="e", wraplength=700,
        ).pack(fill="x")

        actions = ttk.Frame(outer)
        actions.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        ttk.Button(actions, text="بستن", command=self.destroy).pack(side="left")
        ttk.Button(actions, text="بازکردن در مرورگر", command=self.open_selected).pack(side="right", padx=4)
        ttk.Button(actions, text="انتخاب برای برنامه", command=self.choose_selected).pack(side="right", padx=4)

        self._refresh_tree()
        search_entry.focus_set()

    def _refresh_tree(self, *_args):
        query = self.query_var.get()
        visible = matching_node_ids(self.catalog, query)
        self.tree.delete(*self.tree.get_children())
        self._tree_items.clear()

        def insert_children(parent_id, parent_item=""):
            children = [
                node for node in self.catalog["nodes"]
                if node.get("parent_id") == parent_id and node["id"] in visible
            ]
            children.sort(key=lambda node: (node.get("title", "").casefold(), node["id"]))
            for node in children:
                status = "تأییدشده" if node.get("verified") else "تأییدنشده"
                slug = node.get("url", "").rstrip("/").rsplit("/", 1)[-1]
                self.tree.insert(
                    parent_item, "end", iid=node["id"],
                    text=node.get("title", node["id"]),
                    values=(status, slug),
                    open=bool(query),
                )
                self._tree_items.add(node["id"])
                insert_children(node["id"], node["id"])

        insert_children(None)

    def _selected_node(self):
        selected = self.tree.selection()
        return self.nodes.get(selected[0]) if selected else None

    def _on_tree_select(self, _event=None):
        node = self._selected_node()
        if not node:
            self.selection_var.set("یک دسته را از درخت انتخاب کنید.")
            return
        path = category_path(self.catalog, node["id"])
        breadcrumb = " ← ".join(item.get("title", item["id"]) for item in path)
        self.selection_var.set(f"{breadcrumb}\n{node['url']}")

    def open_selected(self):
        node = self._selected_node()
        if not node:
            messagebox.showinfo("انتخاب دسته", "ابتدا یک دسته را انتخاب کنید.", parent=self)
            return
        webbrowser.open(node["url"])

    def choose_selected(self):
        node = self._selected_node()
        if not node:
            messagebox.showinfo("انتخاب دسته", "ابتدا یک دسته را انتخاب کنید.", parent=self)
            return
        self.on_select(node["url"], node)
        self.destroy()
