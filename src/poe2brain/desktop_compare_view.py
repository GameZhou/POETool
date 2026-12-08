# SPDX-License-Identifier: GPL-3.0-only
"""Tabbed comparison of two loaded PoB builds."""

import tkinter as tk
from tkinter import ttk

from poe2brain.desktop_compare_data import (
    calculation_groups,
    config_groups,
    equipment_groups,
    skill_groups,
)
from poe2brain.desktop_results import sections
from poe2brain.desktop_tree import TreeComparison


class ComparisonTable(ttk.Frame):
    def __init__(self, parent, groups, names, *, numeric=False, only_changes=False):
        super().__init__(parent)
        self.groups = groups
        self.only_changes = tk.BooleanVar(self, only_changes)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, sticky="ew", pady=4)
        ttk.Checkbutton(bar, text="只看差異", variable=self.only_changes, command=self.fill).pack(
            side="left"
        )
        self.jump = ttk.Combobox(bar, state="readonly", width=21)
        self.jump.pack(side="left", padx=8)
        self.jump.bind("<<ComboboxSelected>>", self.jump_to_group)
        self.count = ttk.Label(bar)
        self.count.pack(side="right", padx=5)
        frame = ttk.Frame(self)
        frame.grid(row=1, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        columns = ("left", "right", "delta", "relative") if numeric else ("left", "right", "delta")
        self.tree = tree = ttk.Treeview(
            frame, columns=columns, style="BuildDiff.Treeview", selectmode="browse"
        )
        tree.heading("#0", text="項目")
        tree.column("#0", width=175, minwidth=110, stretch=True)
        for key, name in zip(("left", "right"), names, strict=True):
            tree.heading(key, text=name)
            tree.column(
                key, width=155 if numeric else 260, minwidth=90, anchor="e" if numeric else "w"
            )
        tree.heading("delta", text="差值（參考 − 目前）" if numeric else "差異")
        tree.column(
            "delta",
            width=145 if numeric else 65,
            minwidth=60,
            stretch=False,
            anchor="e" if numeric else "center",
        )
        if numeric:
            tree.heading("relative", text="相對變化")
            tree.column("relative", width=90, minwidth=55, stretch=False, anchor="e")
        tree.tag_configure(
            "section",
            background="#25333c",
            foreground="#e9c588",
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        tree.tag_configure("different", background="#182128", foreground="#ecf2f5")
        tree.tag_configure("same", background="#171d23", foreground="#a1adb6")
        tree.grid(row=0, column=0, sticky="nsew")
        for orientation, row, col, sticky, command in (
            ("vertical", 0, 1, "ns", tree.yview),
            ("horizontal", 1, 0, "ew", tree.xview),
        ):
            scroll = ttk.Scrollbar(frame, orient=orientation, command=command)
            scroll.grid(row=row, column=col, sticky=sticky)
            tree.configure(
                **{"yscrollcommand" if orientation == "vertical" else "xscrollcommand": scroll.set}
            )
        self.detail = tk.StringVar(self)
        info = ttk.Label(self, textvariable=self.detail, anchor="w", justify="left", wraplength=720)
        info.grid(row=2, column=0, sticky="ew", padx=4, pady=4)
        self.bind("<Configure>", lambda e: info.configure(wraplength=max(200, e.width - 16)))
        tree.bind("<<TreeviewSelect>>", self.select)
        self.numeric = numeric
        self.fill()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        self.detail.set("")
        self.showing = []
        names = []
        total = changes = 0
        for i, group in enumerate(self.groups):
            changed = sum(bool(row.difference) for row in group.rows)
            changes += changed
            total += len(group.rows)
            rows = [r for r in group.rows if not self.only_changes.get() or r.difference]
            if not rows:
                continue
            names.append(group.label)
            parent = self.tree.insert(
                "",
                "end",
                iid=f"g{i}",
                text=group.label,
                values=(group.left, group.right, f"{changed} 項差異" if changed else "相同"),
                open=self.numeric or not self.showing,
                tags=("section",),
            )
            self.showing.append(parent)
            for record in rows:
                values = [record.left, record.right, record.difference or "相同"]
                if self.numeric:
                    values.append(record.relative or "—")
                self.tree.insert(
                    parent,
                    "end",
                    text=record.label,
                    values=values,
                    tags=("different" if record.difference else "same",),
                )
        self.count.configure(text=f"{changes} / {total} 項有差異")
        self.jump.configure(values=names)
        self.jump.set("")
        if names:
            self.jump.current(0)
        else:
            self.detail.set(
                "兩份構築在此頁沒有差異。" if self.only_changes.get() else "PoB 未提供此項資料。"
            )

    def jump_to_group(self, _event):
        index = self.jump.current()
        if index >= 0:
            item = self.showing[index]
            self.tree.item(item, open=True)
            self.tree.selection_set(item)
            self.tree.see(item)

    def select(self, _event):
        selected = self.tree.selection()
        if selected:
            row = self.tree.item(selected[0])
            left, right, *_ = row["values"]
            self.detail.set(
                f"{row['text']}　目前：{left}　　參考：{right}" if left or right else row["text"]
            )


class BuildComparison(ttk.Frame):
    def __init__(self, parent, data):
        super().__init__(parent)
        self.data = data
        style = ttk.Style(self)
        style.configure(
            "BuildDiff.Treeview",
            background="#171d23",
            fieldbackground="#171d23",
            foreground="#e7edf3",
            rowheight=27,
        )
        style.map(
            "BuildDiff.Treeview",
            background=[("selected", "#38526a")],
            foreground=[("selected", "white")],
        )
        style.configure("BuildDiff.TNotebook.Tab", padding=(13, 5))
        style.map(
            "BuildDiff.TNotebook.Tab",
            background=[("selected", "#354b60")],
            foreground=[("selected", "#ffffff")],
        )
        for role, name in zip(("目前", "參考"), data["tree_captions"], strict=True):
            ttk.Label(self, text=f"{role}　{name}").pack(anchor="w", padx=6, pady=1)
        self.tabs = ttk.Notebook(self, style="BuildDiff.TNotebook")
        self.tabs.pack(fill="both", expand=True, pady=(5, 0))
        self.pages = {}
        sides = data["comparison_sides"]
        names = (f"目前 · {data['slot_a']}", f"參考 · {data['slot_b']}")
        for name, factory in (
            ("PoB 數值", calculation_groups),
            ("裝備", equipment_groups),
            ("技能", skill_groups),
        ):
            page = ComparisonTable(self.tabs, factory(*sides), names, numeric=name == "PoB 數值")
            self.tabs.add(page, text=name)
            self.pages[name] = page
        # An older tree may lack local geometry. The other comparisons still work.
        self.tree_box = ttk.Frame(self.tabs)
        self.tabs.add(self.tree_box, text="天賦樹")
        page = ComparisonTable(self.tabs, config_groups(*sides), names, only_changes=True)
        self.tabs.add(page, text="計算條件")
        self.pages["計算條件"] = page
        self.tabs.bind("<<NotebookTabChanged>>", self.select_tab)

    def select_tab(self, _event):
        if self.tabs.select() != str(self.tree_box) or "天賦樹" in self.pages:
            return
        data = self.data
        names = data["tree_captions"]
        a, b = data["trees"]
        original = sections(
            "pob compare",
            {
                k: v
                for k, v in data.items()
                if k not in ("trees", "tree_captions", "comparison_sides")
            },
        )
        try:
            page = TreeComparison(self.tree_box, a, names[0], b, names[1], original=original)
        except (ValueError, OSError) as exc:
            page = ttk.Label(self.tree_box, text=str(exc))
        page.pack(fill="both", expand=True)
        self.pages["天賦樹"] = page
