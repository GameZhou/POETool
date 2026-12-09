# SPDX-License-Identifier: GPL-3.0-only
"""Waystone, tablet and equipment stash searches, presets and local testing."""

import json
import os
import re
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import simpledialog, ttk

from poe2brain.desktop_toolbox import (
    option,
    read_settings,
    replace_text,
    search_text,
    textbox,
    toolbar,
    tree,
)
from poe2brain.toolbox_data import LANGS, SIDES, SPAN, label, shape
from poe2brain.toolbox_regex import (
    CURRENCY,
    RARITY,
    affix_pattern,
    divine_roll,
    expression,
    field_pattern,
    price_pattern,
)

MODES = ["換界石", "碑牌", "裝備", "自訂測試"]
FIELDS = {
    "換界石": ["階級", "群怪大小", "物品稀有度", "換界石掉落", "怪物稀有度", "怪物效用"],
    "碑牌": ["使用次數"],
    "裝備": ["物品等級", "品質", "插槽", "移動速度"],
    "自訂測試": [],
}


class RegexPage:
    def __init__(self, parent, owner):
        self.parent, self.owner, self.data = parent, owner, owner.catalogue
        self.current = ""
        self.drafts = {}
        self.notes = None
        self.saver = None
        self.diagnostic_timer = None
        self.dialogs = {}
        self.active = set()
        self.ranges = {}
        self.flags = {}
        self.sim = None
        settings = read_settings()
        top = toolbar(parent)
        self.mode, _ = option(top, MODES, width=10)
        self.lang, _ = option(
            top,
            list(LANGS),
            settings.get("language", "繁體") if settings.get("language") in LANGS else "繁體",
            width=6,
        )
        self.logic, _ = option(top, ["或", "和"], width=3)
        self.display, _ = option(top, ["高亮", "排除"], width=5)
        menu_button = ttk.Menubutton(top, text="更多工具")
        menu_button.pack(side="left", padx=2)
        menu = tk.Menu(menu_button, tearoff=False)
        menu_button.configure(menu=menu)
        for title, cmd in (
            ("目前條件", self.explain),
            ("設定檔", self.profiles),
            ("備忘錄", self.memos),
            ("神聖模擬", self.simulator),
        ):
            menu.add_command(label=title, command=cmd)
        self.bottom = ttk.Frame(parent)
        self.bottom.pack(side="bottom", fill="x")
        row = toolbar(self.bottom)
        self.feedback = tk.StringVar()
        ttk.Label(row, textvariable=self.feedback).pack(side="left", fill="x", expand=True)
        ttk.Button(
            row, text="複製", command=lambda: owner.copy(self.result.get("1.0", "end-1c"))
        ).pack(side="right")
        ttk.Button(row, text="測試", command=self.test).pack(side="right", padx=2)
        ttk.Button(row, text="重設條件", command=self.reset).pack(side="right")
        self.result = textbox(self.bottom, height=2)
        self.result.pack(fill="x")
        self.result.bind("<KeyRelease>", self.manual_edit)
        self.body = ttk.Frame(parent)
        self.body.pack(fill="both", expand=True)
        for v in (self.logic, self.display):
            v.trace_add("write", self.generate)
        self.mode.trace_add("write", self.change_mode)
        self.lang.trace_add("write", self.change_language)
        self.change_mode()

    def snapshot(self):
        return {
            "mode": self.current,
            "group": getattr(self, "slug", ""),
            "language": self.lang.get(),
            "logic": self.logic.get(),
            "display": self.display.get(),
            "selected": sorted(self.active),
            "ranges": {k: [v.get() for v in pair] for k, pair in self.ranges.items()},
            "flags": [k for k, v in self.flags.items() if v.get()],
            "expression": self.result.get("1.0", "end-1c"),
            "sample": self.sample.get("1.0", "end-1c") if self.current == "自訂測試" else "",
        }

    def change_language(self, *_):
        self.owner.save("language", self.lang.get())
        if self.current and self.current != "自訂測試":
            self.fill_choices()
            self.generate()
        elif self.current == "自訂測試":
            self.diagnose()

    def change_mode(self, *_, state=None):
        if self.diagnostic_timer:
            self.parent.after_cancel(self.diagnostic_timer)
            self.diagnostic_timer = None
        if self.current:
            self.drafts[self.current] = self.snapshot()
        self.current = self.mode.get()
        state = self.drafts.get(self.current, {}) if state is None else state
        self.loading = True
        for child in self.body.winfo_children():
            child.destroy()
        self.active = set(state.get("selected", []))
        self.ranges, self.flags = {}, {}
        self.logic.set(state.get("logic", "或"))
        self.display.set(state.get("display", "高亮"))
        if self.current == "自訂測試":
            self.custom_body(state)
        else:
            self.generator_body(state)
        self.loading = False
        if self.current == "自訂測試":
            self.feedback.set("輸入自訂搜尋式後按測試")
        else:
            self.generate()
        self.owner.style_widgets(self.body)

    def custom_body(self, state):
        ttk.Label(self.body, text="物品測試文字").pack(anchor="w")
        self.sample = textbox(self.body, height=5)
        self.sample.pack(fill="both", expand=True)
        self.sample.insert("1.0", state.get("sample", ""))
        row = toolbar(self.body)
        ttk.Label(row, text="詞綴診斷").pack(side="left")
        self.show_misses = tk.BooleanVar()
        ttk.Checkbutton(
            row, text="顯示未命中", variable=self.show_misses, command=self.diagnose
        ).pack(side="right")
        self.diagnosis = textbox(self.body, height=4)
        self.diagnosis.pack(fill="both", expand=True)
        replace_text(self.result, state.get("expression", ""), readonly=False)
        self.sample.bind("<<Modified>>", self.sample_changed)
        ttk.Label(self.body, text=r"速查　| 任一　　[0-9]+ 數字　　.* 任意文字　　! 排除").pack(
            anchor="w"
        )

    def sample_changed(self, _event=None):
        if self.sample.edit_modified():
            self.sample.edit_modified(False)
            if self.diagnostic_timer:
                self.parent.after_cancel(self.diagnostic_timer)
            self.diagnostic_timer = self.parent.after(200, self.diagnose)

    def diagnose(self, details=()):
        if self.diagnostic_timer:
            self.parent.after_cancel(self.diagnostic_timer)
            self.diagnostic_timer = None
        hits, misses = self.data.diagnose(self.sample.get("1.0", "end-1c"), LANGS[self.lang.get()])
        lines = [*details, f"命中 {len(hits)} 組詞綴　·　未命中 {len(misses)} 組"]
        lines.extend(f"✓　{name}　→　{text}" for name, text in hits)
        if self.show_misses.get():
            lines.extend(f"×　{name}" for name in misses)
        replace_text(self.diagnosis, "\n".join(lines))

    def generator_body(self, state):
        self.split = ttk.Panedwindow(self.body, orient="horizontal")
        self.split.pack(fill="both", expand=True)
        left = ttk.Frame(self.split, width=215)
        right = ttk.Frame(self.split, width=370)
        self.split.add(left, weight=0)
        self.split.add(right, weight=1)
        canvas = tk.Canvas(left, width=204, height=120, highlightthickness=0, bg="#171d23")
        scroll = ttk.Scrollbar(left, orient="vertical", command=canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.config(yscrollcommand=scroll.set)
        canvas.pack(fill="both", expand=True)
        controls = ttk.Frame(canvas)
        canvas.create_window(0, 0, anchor="nw", window=controls)
        controls.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        if self.current == "換界石":
            groups = [s for s in self.data.groups if s.startswith("Waystones_")]
            default = "Waystones_top_tier"
        elif self.current == "碑牌":
            groups = [s for s in self.data.groups if s.endswith("_Tablet")]
            default = "Breach_Tablet"
        else:
            groups = [
                s
                for s in self.data.groups
                if not s.startswith("Waystones_") and not s.endswith("_Tablet")
            ]
            default = "Bows"
        self.group_map = {self.data.name(s): s for s in groups}
        self.group_slugs = groups
        if self.current in ("換界石", "裝備"):
            self.group_map["全部換界石" if self.current == "換界石" else "全部裝備"] = ""
            default = ""
        self.slug = state.get("group") if state.get("group") in self.group_map.values() else default
        picker = toolbar(controls)
        current_name = next(k for k, slug in self.group_map.items() if slug == self.slug)
        self.group, _ = option(picker, sorted(self.group_map), current_name, width=12)
        self.group.trace_add("write", self.select_group)
        for field in FIELDS[self.current]:
            self.range_row(controls, field, state)
        if self.current == "換界石":
            self.flag_row(controls, "復活次數", [str(v) for v in range(6)], state)
            self.flag_row(controls, "腐化狀態", ["已腐化", "未腐化"], state)
        if self.current in ("碑牌", "裝備"):
            self.flag_row(controls, "稀有度", list(RARITY), state)
        if self.current == "裝備":
            self.flag_row(controls, "裝備屬性", ["有品質", "有插槽"], state)
        if self.current != "換界石":
            self.flag_row(controls, "分類", ["包含類型名稱"], state)
        self.range_row(controls, "價格", state)
        self.flag_row(controls, "標價通貨", list(CURRENCY), state)
        if self.current == "裝備":
            row = toolbar(controls)
            for n in (81, 82, 85):
                ttk.Button(
                    row,
                    text=f"{n}+",
                    width=4,
                    command=lambda v=n: self.ranges["物品等級"][0].set(str(v)),
                ).pack(side="left")
            self.quick_speed = tk.StringVar(value="移速下限")
            quick = ttk.Combobox(
                controls,
                state="readonly",
                width=12,
                textvariable=self.quick_speed,
                values=["1%", "15%", "20%", "25%", "30%", "35%"],
            )
            quick.pack(anchor="w")
            quick.bind(
                "<<ComboboxSelected>>",
                lambda _: self.ranges["移動速度"][0].set(self.quick_speed.get().rstrip("%")),
            )
        filters = toolbar(right)
        self.side, _ = option(filters, ["全部詞綴", "前綴", "後綴"], width=8)
        self.query = tk.StringVar()
        ttk.Entry(filters, textvariable=self.query, width=12).pack(
            side="left", fill="x", expand=True
        )
        self.choices = tree(
            right, [("on", "選取", 42), ("text", "詞綴", 270), ("side", "位置", 50)]
        )
        self.choices.bind("<ButtonRelease-1>", self.toggle_click)
        self.choices.bind("<space>", self.toggle_key)
        row = toolbar(right)
        ttk.Button(row, text="全選顯示項", command=lambda: self.select_visible(True)).pack(
            side="left"
        )
        ttk.Button(row, text="取消顯示項", command=lambda: self.select_visible(False)).pack(
            side="left", padx=3
        )
        self.side.trace_add("write", self.fill_choices)
        self.query.trace_add("write", self.fill_choices)
        self.fill_choices()

    def range_row(self, parent, field, state):
        ttk.Label(parent, text=field + "（範圍）").pack(anchor="w")
        row = toolbar(parent)
        values = state.get("ranges", {}).get(field) or ["", ""]
        pair = [tk.StringVar(value=v) for v in values]
        for i, v in enumerate(pair):
            if i:
                ttk.Label(row, text="～").pack(side="left")
            ttk.Entry(row, textvariable=v, width=4).pack(side="left")
            v.trace_add("write", self.generate)
        self.ranges[field] = pair

    def flag_row(self, parent, heading, choices, state):
        ttk.Label(parent, text=heading).pack(anchor="w")
        frame = ttk.Frame(parent)
        frame.pack(fill="x", pady=(0, 4))
        columns = 3 if all(c.isdigit() for c in choices) else 2
        for i, name in enumerate(choices):
            flag = self.flags[name] = tk.BooleanVar(value=name in state.get("flags", []))
            ttk.Checkbutton(frame, text=name, variable=flag, command=self.generate).grid(
                row=i // columns, column=i % columns, sticky="w"
            )

    def select_group(self, *_):
        self.slug = self.group_map[self.group.get()]
        self.active.clear()
        self.fill_choices()
        self.generate()

    def fill_choices(self, *_):
        lang = LANGS[self.lang.get()]
        q = search_text(self.query.get().strip())
        self.choices.delete(*self.choices.get_children())
        self.all_mods = {}
        families = (
            f
            for slug in ([self.slug] if self.slug else self.group_slugs)
            for f in self.data.families(slug)
        )
        for f in families:
            if f.pool not in ("normal", "desecrated"):
                continue
            row = f.rows[0]
            key = f.pool + "|" + f.side + "|" + shape(row[6][0].split(" / ")[0])
            self.all_mods[key] = row
            side = SIDES.get(f.side, "")
            if self.side.get() not in ("全部詞綴", side) or q not in search_text(" ".join(row[6])):
                continue
            if not self.choices.exists(key):
                self.choices.insert(
                    "",
                    "end",
                    iid=key,
                    values=("✓" if key in self.active else "·", f.text(lang).split(" / ")[0], side),
                )

    def toggle_click(self, event):
        if key := self.choices.identify_row(event.y):
            self.toggle(key)

    def toggle_key(self, _):
        if selection := self.choices.selection():
            self.toggle(selection[0])
        return "break"

    def toggle(self, key):
        self.active.symmetric_difference_update([key])
        self.choices.set(key, "on", "✓" if key in self.active else "·")
        self.generate()

    def select_visible(self, state):
        keys = self.choices.get_children()
        if state:
            self.active.update(keys)
        else:
            self.active.difference_update(keys)
        self.fill_choices()
        self.generate()

    def generate(self, *_):
        if getattr(self, "loading", True) or self.current == "自訂測試":
            return
        lang = LANGS[self.lang.get()]
        flags = {k for k, v in self.flags.items() if v.get()}
        terms = []
        try:
            for key, pair in self.ranges.items():
                bounds = [v.get().strip() for v in pair]
                if key == "價格":
                    terms.append(price_pattern(*bounds, [c for c in CURRENCY if c in flags]))
                else:
                    terms.append(field_pattern(key, *bounds, lang))
            if revives := sorted(flags.intersection("012345")):
                terms.append(
                    field_pattern("復活次數", "0", "5", lang).replace(
                        "[0-5]", "[" + "".join(revives) + "]"
                    )
                )
            if "已腐化" in flags or "未腐化" in flags:
                if not {"已腐化", "未腐化"}.issubset(flags):
                    corrupt = ("Corrupted", "已[汙污腐]染|已腐化", "已腐化|被腐化")[lang]
                    terms.append(
                        corrupt if "已腐化" in flags else r"\A(?![\s\S]*(" + corrupt + "))"
                    )
            if rarities := [RARITY[c][lang] for c in RARITY if c in flags]:
                terms.append(
                    ("Rarity", "稀有度", "稀有度")[lang] + r"[:：]\s*(" + "|".join(rarities) + ")"
                )
            if "包含類型名稱" in flags and self.slug:
                terms.append(re.escape(self.data.name(self.slug, lang).split(" (")[0]))
            if "有品質" in flags:
                terms.append(("Quality", "品質", "品质")[lang] + r"[:：][^\r\n]*[0-9]")
            if "有插槽" in flags:
                terms.append(("Sockets", "插槽", "插槽")[lang] + r"[:：][ \t]*\S")
            for key in sorted(self.active.intersection(self.all_mods)):
                terms.append(affix_pattern(label(self.all_mods[key][6], lang)))
            result = expression(terms, self.logic.get(), self.display.get() == "排除")
            count = len(result)
            self.feedback.set(f"{count} / 250 字元" + ("　超過搜尋欄長度" if count > 250 else ""))
        except ValueError as exc:
            result = ""
            self.feedback.set(str(exc))
        replace_text(self.result, result, readonly=False)

    def manual_edit(self, _event=None):
        count = len(self.result.get("1.0", "end-1c"))
        self.feedback.set(f"{count} / 250 字元" + ("　超過搜尋欄長度" if count > 250 else ""))

    def reset(self):
        self.change_mode(state={})

    def test(self):
        pattern = self.result.get("1.0", "end-1c")
        if self.current != "自訂測試":
            self.mode.set("自訂測試")
            replace_text(self.result, pattern, readonly=False)
        sample = self.sample.get("1.0", "end-1c")
        if not sample.strip():
            self.feedback.set("貼上物品文字後，再按測試")
            self.sample.focus_set()
            return
        if not pattern.strip():
            self.diagnose()
            self.feedback.set("已檢查物品詞綴")
            return
        # A custom regex can backtrack indefinitely. Evaluate it in a bounded worker.
        try:
            python = Path(sys.executable)
            if python.name.lower() == "pythonw.exe":
                python = python.with_name("python.exe")
            result = subprocess.run(
                [
                    str(python),
                    "-c",
                    "import sys; sys.path.insert(0, sys.argv[1]); "
                    "from poe2brain.toolbox_regex import run_test; run_test()",
                    str(Path(__file__).resolve().parents[1]),
                ],
                input=json.dumps([pattern, sample]),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=2,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env={**os.environ, "PYTHONUTF8": "1"},
            )
            if result.returncode:
                raise ValueError("測試程序未能啟動")
            out = json.loads(result.stdout)
            if "error" in out:
                raise ValueError(out["error"])
            self.feedback.set("物品匹配" if out["matched"] else "物品未匹配")
            details = [f"{'✓' if ok else '×'}　{term}　{found}" for ok, term, found in out["terms"]]
            self.diagnose(details)
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            self.feedback.set(
                "測試超時" if isinstance(exc, subprocess.TimeoutExpired) else f"測試失敗 · {exc}"
            )
            replace_text(self.diagnosis, "")

    def window(self, key, title, size):
        old = self.dialogs.get(key)
        if old and old.winfo_exists():
            old.deiconify()
            old.lift()
            return None
        win = self.dialogs[key] = tk.Toplevel(self.parent)
        win.title(title + " · 資料工具")
        win.geometry(size)
        win.transient(self.parent.winfo_toplevel())
        win.after_idle(lambda: self.owner.style_widgets(win) if win.winfo_exists() else None)
        return win

    def profiles(self):
        win = self.window("profiles", "正則設定檔", "430x310")
        if win is None:
            return
        box = tk.Listbox(win, exportselection=False)
        box.pack(fill="both", expand=True, padx=8, pady=8)

        def refresh():
            box.delete(0, "end")
            for name in sorted(read_settings().get("profiles", {})):
                box.insert("end", name)

        def save():
            name = simpledialog.askstring("新增設定檔", "設定檔名稱", parent=win)
            if name and name.strip():
                profiles = read_settings().get("profiles", {})
                name = name.strip()
                if name in profiles:
                    from tkinter import messagebox

                    if not messagebox.askyesno("覆寫設定檔", f"取代「{name}」？", parent=win):
                        return
                profiles[name] = self.snapshot()
                self.owner.save("profiles", profiles)
                refresh()

        def selected(remove=False):
            if not box.curselection():
                return
            name = box.get(box.curselection()[0])
            profiles = read_settings().get("profiles", {})
            if name not in profiles:
                refresh()
                return
            if remove:
                del profiles[name]
                self.owner.save("profiles", profiles)
                refresh()
            else:
                state = profiles[name]
                self.mode.set(state["mode"])
                self.lang.set(state.get("language", "繁體"))
                self.change_mode(state=state)
                replace_text(self.result, state.get("expression", ""), readonly=False)
                self.manual_edit()
                win.destroy()

        refresh()
        row = toolbar(win)
        for text, command in [
            ("儲存目前條件", save),
            ("載入", selected),
            ("刪除", lambda: selected(True)),
        ]:
            ttk.Button(row, text=text, command=command).pack(side="left", padx=4)
        box.bind("<Double-1>", lambda _: selected())

    def explain(self):
        win = self.window("explain", "目前搜尋條件", "505x370")
        if win is None:
            return
        state = self.snapshot()
        lines = [
            f"{self.current}　·　{self.lang.get()}　·　{self.logic.get()}　·　{self.display.get()}"
        ]
        for key, (low, high) in state["ranges"].items():
            if low or high:
                lines.append(f"{key}　{low or '0'} ～ {high or '不限'}")
        lines.extend(state["flags"])
        if self.current != "自訂測試":
            for key in sorted(self.active.intersection(self.all_mods)):
                lines.append(label(self.all_mods[key][6], LANGS[self.lang.get()]).split(" / ")[0])
        lines.extend(["", state["expression"]])
        text = textbox(win)
        text.pack(fill="both", expand=True)
        replace_text(text, "\n".join(lines))

    def memos(self):
        win = self.window("notes", "備忘錄", "550x480")
        if win is None:
            return
        split = ttk.Panedwindow(win, orient="vertical")
        split.pack(fill="both", expand=True)
        self.notes = []
        values = read_settings().get("memos", [])
        for i in range(3):
            frame = ttk.Frame(split)
            split.add(frame, weight=1)
            ttk.Label(frame, text=f"筆記 {i + 1}").pack(anchor="w")
            edit = textbox(frame, height=3)
            edit.pack(fill="both", expand=True)
            edit.insert("1.0", values[i] if i < len(values) else "")
            edit.edit_modified(False)
            self.notes.append(edit)
            edit.bind("<<Modified>>", self.note_changed)

        def close():
            self.flush()
            self.notes = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", close)

    def note_changed(self, event):
        if event.widget.edit_modified():
            event.widget.edit_modified(False)
            if self.saver:
                self.parent.after_cancel(self.saver)
            self.saver = self.parent.after(350, self.flush)

    def flush(self):
        if self.saver:
            self.parent.after_cancel(self.saver)
            self.saver = None
        if self.notes:
            self.owner.save("memos", [e.get("1.0", "end-1c") for e in self.notes])

    def simulator(self):
        win = self.window("divine", "神聖石模擬", "525x370")
        if win is None:
            return
        top = toolbar(win)
        ttk.Label(top, text="裝備類型").pack(side="left")
        groups = {
            self.data.name(s): s
            for s in self.data.groups
            if not s.startswith("Waystones_") and not s.endswith("_Tablet")
        }
        group, _ = option(
            top,
            sorted(groups),
            self.data.name(self.slug)
            if getattr(self, "slug", None) in groups.values()
            else self.data.name("Bows"),
        )
        text = textbox(win, height=8)
        text.pack(fill="both", expand=True)
        row = toolbar(win)
        status = ttk.Label(row)
        status.pack(side="right")
        state = {}

        def show(roll):
            if roll and not state["remaining"]:
                return
            if roll:
                state["remaining"] -= 1
            self.sim = [divine_roll(t) if roll else t for t in state["mods"]]
            replace_text(text, "\n".join(self.sim))
            status.configure(text=f"剩餘 {state['remaining']} 顆")

        def reset(*_):
            families = self.data.families(groups[group.get()])
            lang = LANGS[self.lang.get()]
            rows = []
            for side in ("1", "2"):
                candidates = [
                    f
                    for f in families
                    if f.pool == "normal"
                    and f.side == side
                    and SPAN.search(label(f.tiers()[0][1][6], lang))
                ]
                rows.extend(label(f.tiers()[0][1][6], lang) for f in candidates[:3])
            state.update(remaining=20, mods=rows, armed=False)
            show(False)

        def arm(_event):
            state["armed"] = bool(state["remaining"])
            if state["armed"]:
                status.configure(text="點擊裝備重擲")

        orb = ttk.Button(row, text="使用神聖石", command=lambda: show(True))
        orb.pack(side="left", padx=3)
        orb.bind("<Button-3>", arm)
        text.bind("<Button-1>", lambda _: show(True) if state["armed"] else None)
        ttk.Button(row, text="重設", command=reset).pack(side="left")
        group.trace_add("write", reset)
        reset()
