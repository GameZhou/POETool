# SPDX-License-Identifier: GPL-3.0-only
"""Compare active PoB specialisations using each version's shipped geometry."""

import json
import math
import re
import threading
import tkinter as tk
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from tkinter import ttk

from poe2brain.config import get_pob2_paths
from poe2brain.desktop_picker import ask_path
from poe2brain.knowledge.tw_passives import cache_path, ensure_tree_terms, passive_text
from poe2brain.ninja.xml_inspector import decode_pob2_code_to_xml

COLORS = {"共同": "#67d79b", "僅目前": "#ff727a", "僅參考": "#bd91ff"}
BG = "#13191f"


def active_tree(source):
    root = ET.fromstring(decode_pob2_code_to_xml(source))
    tree = root.find("Tree")
    if tree is None:
        raise ValueError("存檔缺少天賦樹")
    specs = tree.findall("Spec")
    index = int(tree.get("activeSpec", "1")) - 1
    if not 0 <= index < len(specs):
        raise ValueError("找不到使用中的天賦配置")
    spec = specs[index]
    if "nodes" not in spec.attrib and spec.findtext("URL"):
        from poe2brain.pob.bridge import Pob2Bridge
        from poe2brain.pob.service import BuildService

        with Pob2Bridge(use_daemon=False) as bridge, BuildService(bridge=bridge) as service:
            service.load_build(source)
            return service.inspect_build()["tree"]
    return {
        "treeVersion": spec.get("treeVersion", ""),
        "allocatedNodeIds": [int(n) for n in spec.get("nodes", "").split(",") if n.strip()],
    }


def geometry(version):
    if not re.fullmatch(r"\d+_\d+", version):
        raise ValueError("無法辨識天賦樹版本")
    path = get_pob2_paths().src_dir / "TreeData" / version / "tree.json"
    if not path.is_file():
        raise ValueError(f"本機缺少 {version} 版天賦樹圖資")
    return _geometry(path)


@lru_cache(maxsize=4)
def _geometry(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    groups = data["groups"]
    const = data["constants"]
    nodes, xy, edges = {}, {}, set()
    for key, node in data["nodes"].items():
        if not key.isdecimal() or "group" not in node:
            continue
        nid = int(key)
        group_id = node["group"]
        group = groups[group_id - 1] if isinstance(groups, list) else groups[str(group_id)]
        orbit = node.get("orbit", 0)
        angle = const["orbitAnglesByOrbit"][orbit][node.get("orbitIndex", 0)]
        radius = const["orbitRadii"][orbit]
        xy[nid] = (group["x"] + radius * math.sin(angle), group["y"] - radius * math.cos(angle))
        nodes[nid] = node
        for other in node.get("connections", ()):
            edges.add(tuple(sorted((nid, int(other["id"])))))
    return nodes, xy, [(a, b) for a, b in edges if a in xy and b in xy]


class TreeComparison(ttk.Frame):
    def __init__(
        self, parent, left, left_name, right=None, right_name="", *, original=None, on_compare=None
    ):
        super().__init__(parent)
        self.specs, self.names = [left, right], [left_name, right_name]
        self.paths = ["", ""]
        self.canvases, self.labels = [], []
        self.scale = 0
        self.center = (0, 0)
        self.anchor = None
        self.auto_fit = True
        self.requested_terms = set()
        self.redraw_id = None
        self.columnconfigure((0, 1), weight=1, uniform="tree")
        self.rowconfigure(1, weight=3)
        self.rowconfigure(3, weight=1)
        for side, title in enumerate(("目前構築", "參考構築")):
            bar = ttk.Frame(self)
            bar.grid(row=0, column=side, sticky="ew", padx=4)
            label = ttk.Label(bar, text=title)
            label.pack(side="left")
            self.labels.append(label)
            if original is None:
                ttk.Button(bar, text="選擇存檔", command=lambda i=side: self.pick(i)).pack(
                    side="right"
                )
            cv = tk.Canvas(
                self,
                background=BG,
                highlightthickness=1,
                highlightbackground="#394550",
                width=240,
                height=165,
            )
            cv.grid(row=1, column=side, sticky="nsew", padx=2)
            self.canvases.append(cv)
            cv.bind("<Configure>", self.resize)
            cv.bind("<MouseWheel>", self.zoom)
            cv.bind("<ButtonPress-1>", self.press)
            cv.bind("<B1-Motion>", self.drag)
            cv.bind("<ButtonRelease-1>", self.release)
        tools = ttk.Frame(self)
        tools.grid(row=2, columnspan=2, sticky="ew")
        self.legend = {}
        for state, color in COLORS.items():
            label = tk.Label(tools, text="● " + state, fg=color, bg=BG, padx=5)
            label.pack(side="left")
            self.legend[state] = label
        ttk.Button(tools, text="適合視窗", command=self.fit).pack(side="left", padx=4)
        self.search = ttk.Entry(tools, width=10)
        self.search.pack(side="left")
        self.search.bind("<Return>", lambda _: self.find_node())
        ttk.Button(tools, text="查節點 ID", command=self.find_node).pack(side="left")
        self.full_compare = None
        if on_compare:
            self.full_compare = ttk.Button(tools, text="完整構築對比", command=on_compare)
            self.full_compare.pack(side="right")
        if original is not None:
            from tkinter.scrolledtext import ScrolledText

            tabs = ttk.Notebook(self)
            tabs.grid(row=3, columnspan=2, sticky="nsew")
            box = ttk.Frame(tabs)
            tabs.add(box, text="天賦明細")
            raw = ScrolledText(tabs, height=5, wrap="word", bg=BG, fg="#e7edf3")
            raw.insert("1.0", "\n".join(line for _, line in original))
            raw.configure(state="disabled")
            tabs.add(raw, text="原構築對照明細")
        else:
            box = ttk.Frame(self)
            box.grid(row=3, columnspan=2, sticky="nsew")
        style = ttk.Style(self)
        style.configure(
            "TreeCompare.Treeview", background=BG, fieldbackground=BG, foreground="#e7edf3"
        )
        style.map(
            "TreeCompare.Treeview",
            background=[("selected", "#32465c")],
            foreground=[("selected", "white")],
        )
        self.table = ttk.Treeview(
            box,
            columns=("state", "id", "name", "stats"),
            show="headings",
            height=4,
            style="TreeCompare.Treeview",
        )
        for state, color in COLORS.items():
            self.table.tag_configure(state, foreground=color, background=BG)
        for key, title, width in (
            ("state", "配置", 65),
            ("id", "ID", 65),
            ("name", "天賦", 150),
            ("stats", "效果", 400),
        ):
            self.table.heading(key, text=title)
            self.table.column(key, width=width, minwidth=40, stretch=key in ("stats", "name"))
        scroll = ttk.Scrollbar(box, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self.select_row)
        self.detail = tk.StringVar(self)
        ttk.Label(self, textvariable=self.detail, wraplength=780).grid(
            row=4, columnspan=2, sticky="w"
        )
        self.refresh()

    def pick(self, side):
        path = ask_path(self, title="選擇 PoB2 構築", filetypes=[("PoB2", "*.xml")])
        if path:
            try:
                spec = active_tree(Path(path).read_text(encoding="utf-8-sig"))
                geometry(spec["treeVersion"])
            except (ValueError, OSError, ET.ParseError) as exc:
                self.detail.set(str(exc))
                return
            self.specs[side], self.names[side] = spec, Path(path).stem
            self.paths[side] = str(path)
            self.refresh()

    def state(self, nid):
        left, right = (nid in ids for ids in self.ids)
        return "共同" if left and right else "僅目前" if left else "僅參考" if right else ""

    def describe(self, nid, side):
        node = self.maps[side][0].get(nid, {})
        return passive_text(
            self.specs[side]["treeVersion"], nid, node.get("name", str(nid)), node.get("stats", ())
        )

    def refresh(self):
        self.maps, self.ids = [], []
        if self.full_compare:
            self.full_compare.configure(state="normal" if all(self.specs) else "disabled")
        for i, spec in enumerate(self.specs):
            if spec:
                version = spec["treeVersion"]
                if version not in self.requested_terms and not cache_path(version).is_file():
                    self.requested_terms.add(version)
                    job = threading.Thread(target=ensure_tree_terms, args=(version,), daemon=True)
                    job.start()
                    self.after(150, self.wait_terms, job)
            self.maps.append(geometry(spec["treeVersion"]) if spec else ({}, {}, []))
            self.ids.append(set(spec["allocatedNodeIds"]) if spec else set())
            self.labels[i].configure(
                text=("目前構築" if i == 0 else "參考構築") + " · " + (self.names[i] or "尚未選擇")
            )
        self.table.delete(*self.table.get_children())
        for nid in sorted(self.ids[0] | self.ids[1]):
            side = 0 if nid in self.ids[0] else 1
            name, stats = self.describe(nid, side)
            state = self.state(nid)
            self.table.insert(
                "", "end", iid=str(nid), values=(state, nid, name, "　".join(stats)), tags=(state,)
            )
        current, reference = self.ids
        counts = (len(current & reference), len(current - reference), len(reference - current))
        for label, count in zip(self.legend.values(), counts, strict=True):
            label.configure(text=label.cget("text").split("（")[0] + f"（{count}）")
        self.detail.set("滾輪同步縮放，拖曳同步平移。點選節點可查看效果。")
        self.fit()

    def wait_terms(self, job):
        if job.is_alive():
            self.after(150, self.wait_terms, job)
        else:
            self.refresh()

    def fit(self):
        self.auto_fit = True
        coords = [
            xy[n]
            for (_, xy, _), ids in zip(self.maps, self.ids, strict=True)
            for n in ids
            if n in xy
        ]
        if not coords:
            self.scale, self.center = 0.04, (0, 0)
        else:
            xs, ys = zip(*coords, strict=True)
            self.center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
            cv = self.canvases[0]
            self.scale = min(
                max(240, cv.winfo_width()) / (max(xs) - min(xs) + 800),
                max(165, cv.winfo_height()) / (max(ys) - min(ys) + 800),
            )
        self.schedule_draw()

    def resize(self, _event):
        if self.auto_fit:
            self.fit()
        else:
            self.schedule_draw()

    def schedule_draw(self, event=None):
        if self.redraw_id is None:
            self.redraw_id = self.after_idle(self.draw)

    def draw(self):
        self.redraw_id = None
        for side, cv in enumerate(self.canvases):
            cv.delete("all")
            nodes, xy, edges = self.maps[side]
            w, h = cv.winfo_width(), cv.winfo_height()
            points = {
                n: (
                    (x - self.center[0]) * self.scale + w / 2,
                    (y - self.center[1]) * self.scale + h / 2,
                )
                for n, (x, y) in xy.items()
            }
            visible = {n for n, (x, y) in points.items() if -8 < x < w + 8 and -8 < y < h + 8}
            for a, b in edges:
                if a in visible or b in visible:
                    active = a in self.ids[side] and b in self.ids[side]
                    cv.create_line(
                        *points[a],
                        *points[b],
                        fill="#758b93" if active else "#28323a",
                        width=2 if active else 1,
                    )
            for n in sorted(visible, key=self.ids[side].__contains__):
                x, y = points[n]
                active = n in self.ids[side]
                radius = max(
                    2 if active else 1,
                    min(11, self.scale * (85 if nodes[n].get("isNotable") else 50)),
                )
                cv.create_oval(
                    x - radius,
                    y - radius,
                    x + radius,
                    y + radius,
                    outline="",
                    fill=COLORS[self.state(n)] if active else "#4a5761",
                    tags=(f"n{n}",),
                )

    def zoom(self, e):
        self.auto_fit = False
        factor = 1.25 if e.delta > 0 else 0.8
        new = min(0.8, max(0.004, self.scale * factor))
        x, y = e.x - e.widget.winfo_width() / 2, e.y - e.widget.winfo_height() / 2
        self.center = (
            self.center[0] + x * (1 / self.scale - 1 / new),
            self.center[1] + y * (1 / self.scale - 1 / new),
        )
        self.scale = new
        self.schedule_draw()

    def press(self, e):
        self.anchor = (e.x, e.y, *self.center)

    def drag(self, e):
        if self.anchor:
            self.auto_fit = False
            x, y, cx, cy = self.anchor
            self.center = (cx - (e.x - x) / self.scale, cy - (e.y - y) / self.scale)
            self.schedule_draw()

    def release(self, e):
        if self.anchor and abs(e.x - self.anchor[0]) + abs(e.y - self.anchor[1]) < 5:
            for obj in reversed(e.widget.find_overlapping(e.x - 3, e.y - 3, e.x + 3, e.y + 3)):
                tag = next(
                    (t for t in e.widget.gettags(obj) if t.startswith("n") and t[1:].isdigit()),
                    None,
                )
                if tag:
                    self.show_node(int(tag[1:]), self.canvases.index(e.widget))
                    break
        self.anchor = None

    def find_node(self):
        query = self.search.get().strip().lstrip("#")
        if query.isdecimal():
            for side, (_, xy, _) in enumerate(self.maps):
                if int(query) in xy:
                    self.auto_fit = False
                    self.center = xy[int(query)]
                    self.scale = max(self.scale, 0.15)
                    self.show_node(int(query), side)
                    self.schedule_draw()
                    return
        self.detail.set("在已載入的天賦樹中找不到此節點 ID。")

    def show_node(self, nid, side):
        name, stats = self.describe(nid, side)
        self.detail.set(f"{name} · #{nid} · {self.state(nid) or '未配置'}　" + "　".join(stats))

    def select_row(self, _):
        if self.table.selection():
            nid = int(self.table.selection()[0])
            self.show_node(nid, 0 if nid in self.ids[0] else 1)
