# SPDX-License-Identifier: GPL-3.0-only
"""Browse the local PoE2DB release data separately from the installed PoB rules."""

import ctypes
import json
import sys
import tkinter as tk
import webbrowser
from datetime import datetime
from tkinter import messagebox, ttk

from poe2brain.config import BUNDLED_DATA_DIR
from poe2brain.desktop_rules import rules_label

SNAPSHOT = BUNDLED_DATA_DIR / "poe2db-tw-1.0.0.json"


def search_text(text):
    text = text.casefold().replace("_", " ")
    if sys.platform == "win32" and any("\u3400" <= char <= "\u9fff" for char in text):
        # The TW source sometimes uses traditional Chinese even on its CN pages.
        convert = ctypes.windll.kernel32.LCMapStringEx
        size = convert("zh-CN", 0x02000000, text, -1, None, 0, None, None, 0)
        if size:
            result = ctypes.create_unicode_buffer(size)
            if convert("zh-CN", 0x02000000, text, -1, result, size, None, None, 0):
                return result.value
    return text


class ReleaseBrowser(tk.Toplevel):
    def __init__(self, parent, data):
        super().__init__(parent)
        self.title(f"流放工坊 · 編年史 {data['patch']}")
        self.geometry(
            f"{min(980, self.winfo_screenwidth() - 60)}x{min(650, self.winfo_screenheight() - 90)}"
        )
        self.records = data["records"]
        self.index = [
            search_text(
                "\n".join(
                    [
                        r["name"],
                        r.get("slug", ""),
                        r.get("section", ""),
                        *r.get("aliases", []),
                        *r["lines"],
                    ]
                )
            )
            for r in self.records
        ]
        when = datetime.fromisoformat(data["retrieved"]).astimezone()
        ttk.Label(
            self,
            text=(
                f"編年史 {data['patch']}　·　同步於 {when:%Y-%m-%d %H:%M}　·　"
                f"工坊試算使用 {rules_label()}"
            ),
        ).pack(fill="x", padx=10, pady=7)
        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        catalog = ttk.Frame(tabs, padding=7)
        tree = ttk.Frame(tabs, padding=7)
        tabs.add(catalog, text="資料查詢")
        tabs.add(tree, text="天賦樹位置")

        filters = ttk.Frame(catalog)
        filters.pack(fill="x")
        self.group = tk.StringVar(value="全部")
        types = ["全部", *dict.fromkeys(r["group"] for r in self.records)]
        ttk.Combobox(
            filters, textvariable=self.group, values=types, state="readonly", width=11
        ).pack(side="left", padx=(0, 7))
        ttk.Label(filters, text="搜尋").pack(side="left")
        self.query = tk.StringVar()
        self.search = ttk.Entry(filters, textvariable=self.query)
        self.search.pack(side="left", fill="x", expand=True, padx=6)
        self.count = ttk.Label(filters)
        self.count.pack(side="right")

        split = ttk.Panedwindow(catalog, orient="horizontal")
        split.pack(fill="both", expand=True, pady=(6, 0))
        left = ttk.Frame(split, width=310)
        right = ttk.Frame(split)
        split.add(left, weight=1)
        split.add(right, weight=2)
        self.results = tk.Listbox(
            left,
            exportselection=False,
            borderwidth=0,
            highlightthickness=0,
            background="#171d23",
            foreground="#e7edf3",
            selectbackground="#415266",
        )
        self.results.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(left, command=self.results.yview)
        scroll.pack(side="right", fill="y")
        self.results.configure(yscrollcommand=scroll.set)
        self.results.bind("<<ListboxSelect>>", self.show_record)
        self.source = ttk.Button(right, text="開啟編年史來源", command=self.open_source)
        self.source.pack(side="bottom", anchor="e", pady=4)
        self.detail = tk.Text(right, wrap="word", width=36, padx=10, pady=8, relief="flat")
        detail_scroll = ttk.Scrollbar(right, command=self.detail.yview)
        detail_scroll.pack(side="right", fill="y")
        self.detail.configure(yscrollcommand=detail_scroll.set)
        self.detail.pack(fill="both", expand=True)
        self.detail.tag_configure("title", font=("Microsoft YaHei UI", 13, "bold"), spacing3=6)
        self.detail.tag_configure("section", foreground="#e7b86a", spacing3=6)
        self.query.trace_add("write", self.filter_records)
        self.group.trace_add("write", self.filter_records)
        self.filter_records()
        self.search.focus_set()

        graph = data["passive_graph"]
        ttk.Label(
            tree,
            text=(
                f"{len(graph['nodes']):,} 個節點　·　{len(graph['edges']):,} 條連線　·　"
                "編年史目前提供的位置圖"
            ),
        ).pack(anchor="w", pady=(0, 4))
        canvas = tk.Canvas(tree, bg="#14181c", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        canvas.bind("<Configure>", lambda event: self.draw_graph(canvas, graph, event))

    def filter_records(self, *_args):
        query = search_text(self.query.get().strip())
        group = self.group.get()
        self.matches = [
            i
            for i, r in enumerate(self.records)
            if (group == "全部" or r["group"] == group) and query in self.index[i]
        ]
        if query:
            self.matches.sort(key=lambda i: not self.index[i].startswith(query))
        self.results.delete(0, "end")
        if self.matches:
            self.results.insert("end", *(self.records[i]["name"] for i in self.matches))
            self.results.selection_set(0)
        self.count.configure(text=f"{len(self.matches):,} 筆")
        self.show_record()

    def selected(self):
        selection = self.results.curselection()
        return self.records[self.matches[selection[0]]] if selection else None

    def show_record(self, _event=None):
        row = self.selected()
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        if row:
            self.detail.insert("end", (row.get("section") or row["group"]) + "\n", "section")
            body = row["lines"]
            self.detail.insert("end", row["name"] + "\n", "title")
            if body and body[0] == row["name"]:
                body = body[1:]
            self.detail.insert("end", "\n".join(body))
        self.detail.configure(state="disabled")
        self.detail.yview_moveto(0)
        self.source.configure(state="normal" if row else "disabled")

    def open_source(self):
        row = self.selected()
        if row and row["source"].startswith("https://poe2db.tw/"):
            webbrowser.open(row["source"])

    @staticmethod
    def draw_graph(canvas, graph, event):
        canvas.delete("all")
        nodes = graph["nodes"]
        xs, ys, *_ = zip(*nodes, strict=True)
        x0, y0 = min(xs), min(ys)
        width, height = max(xs) - x0, max(ys) - y0
        scale = min((event.width - 12) / width, (event.height - 12) / height)
        if scale <= 0:
            return
        dx, dy = (event.width - width * scale) / 2, (event.height - height * scale) / 2
        pts = [(dx + (x - x0) * scale, dy + (y - y0) * scale) for x, y, *_ in nodes]
        for a, b, *_ in graph["edges"]:
            canvas.create_line(*pts[a], *pts[b], fill="#65717b")
        for x, y in pts:
            canvas.create_oval(x - 1, y - 1, x + 1, y + 1, fill="#e7b86a", outline="")


def open_release(parent):
    window = getattr(parent, "release_browser", None)
    if window and window.winfo_exists():
        window.deiconify()
        window.lift()
        window.search.focus_set()
        return
    try:
        data = json.loads(SNAPSHOT.read_bytes())
    except (OSError, ValueError) as exc:
        messagebox.showerror(
            "編年史資料", f"無法讀取本機資料檔案\n{SNAPSHOT}\n{exc}", parent=parent
        )
        return
    parent.release_browser = ReleaseBrowser(parent, data)
