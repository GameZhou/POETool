# SPDX-License-Identifier: GPL-3.0-only
"""Searchable base and affix controls for the local crafting client."""

import queue
import sys
import threading
import tkinter as tk
from collections import Counter
from functools import lru_cache
from tkinter import ttk

from poe2brain.crafting.workshop import WorkshopPool, mod_label
from poe2brain.desktop_rules import preview_enabled
from poe2brain.knowledge.tw_names import english_candidates, glossary_path, read_snapshot, tw_name
from poe2brain.models.common import AffixSide

PAPER = "#0f1317"
RARITIES = {"自动判断": "auto", "普通": "normal", "魔法": "magic", "稀有": "rare"}
SLOTS = ("无", "前缀 1", "前缀 2", "前缀 3", "后缀 1", "后缀 2", "后缀 3")


@lru_cache(maxsize=16384)
def search_text(text):
    if sys.platform == "win32" and not text.isascii():
        # Windows' built-in Simplified Chinese mapping also handles pasted Traditional names.
        import ctypes

        buf = ctypes.create_unicode_buffer(len(text) * 2 + 1)
        if ctypes.windll.kernel32.LCMapStringW(0x0804, 0x02000000, text, -1, buf, len(buf)):
            text = buf.value
    return text.strip().casefold()


def distinct_labels(labels):
    counts = Counter(labels.values())
    return {
        key: label if counts[label] == 1 else f"{label}  [{key}]" for key, label in labels.items()
    }


class SearchField(ttk.Frame):
    def __init__(self, parent, choices, changed):
        super().__init__(parent)
        self.choices = choices
        self.changed = changed
        self.value = tk.StringVar(self)
        self.entry = ttk.Entry(self, textvariable=self.value, width=10)
        self.entry.pack(side="left", fill="x", expand=True)
        self.arrow = ttk.Button(self, text="▾", width=2, takefocus=False, command=self.toggle)
        self.arrow.pack(side="right")
        self.popup = None
        self.pending = None
        self.selecting = False
        self.value.trace_add("write", self.edit)
        self.entry.bind("<Down>", lambda _: self.move(1))
        self.entry.bind("<Up>", lambda _: self.move(-1))
        self.entry.bind("<Return>", lambda _: self.accept())
        self.entry.bind("<Escape>", lambda _: self.hide())
        self.entry.bind("<FocusOut>", lambda _: self.after_idle(self.check_focus))

    def edit(self, *_):
        self.changed()
        if not self.selecting and self.entry == self.focus_get():
            if self.pending:
                self.after_cancel(self.pending)
            self.pending = self.after_idle(self.refresh)

    def check_focus(self):
        if self.popup and self.focus_get() not in (self.entry, self.listbox, self.arrow):
            self.hide()

    def toggle(self):
        if self.popup:
            self.hide()
        else:
            self.entry.focus_set()
            self.refresh(show_all=True)

    def refresh(self, show_all=False):
        self.pending = None
        if not self.winfo_exists() or self.entry.instate(["disabled"]):
            return
        options = self.choices()
        raw = self.value.get()
        words = (
            []
            if show_all and any(raw == label for label, _ in options)
            else search_text(raw).split()
        )
        labels = [label for label, haystack in options if all(w in haystack for w in words)]
        if not labels:
            self.hide()
            return
        if not self.popup:
            self.popup = tk.Frame(self.winfo_toplevel(), bg="#293846", bd=1)
            self.listbox = tk.Listbox(
                self.popup,
                activestyle="none",
                exportselection=False,
                takefocus=False,
                bg="#fffefa",
                selectbackground="#b99155",
                font=("Microsoft YaHei UI", 10),
            )
            scroll = ttk.Scrollbar(self.popup, command=self.listbox.yview)
            self.listbox.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            self.listbox.pack(fill="both", expand=True)
            self.listbox.bind("<ButtonRelease-1>", lambda e: self.accept(self.listbox.nearest(e.y)))
            self.listbox.bind("<FocusOut>", lambda _: self.after_idle(self.check_focus))
        box = self.listbox
        box.delete(0, "end")
        box.insert("end", *labels)
        box.selection_set(0)
        box.activate(0)
        root = self.winfo_toplevel()
        x = self.winfo_rootx() - root.winfo_rootx()
        y = self.winfo_rooty() - root.winfo_rooty() + self.winfo_height()
        width = min(max(self.winfo_width(), 420), root.winfo_width())
        height = min(len(labels), 8) * max(20, box.winfo_reqheight() // 10) + 6
        if y + height > root.winfo_height():
            y = max(0, y - self.winfo_height() - height)
        self.popup.place(
            x=max(0, min(x, root.winfo_width() - width)), y=y, width=width, height=height
        )
        self.popup.lift()

    def move(self, direction):
        if not self.popup:
            self.refresh(show_all=True)
        else:
            box = self.listbox
            pos = max(0, min(box.size() - 1, box.index("active") + direction))
            box.selection_clear(0, "end")
            box.selection_set(pos)
            box.activate(pos)
            box.see(pos)
        return "break"

    def accept(self, index=None):
        if self.popup:
            label = self.listbox.get("active" if index is None else index)
            self.selecting = True
            try:
                self.entry.focus_set()
                self.value.set(label)
                self.entry.icursor(0)
                self.entry.xview_moveto(0)
            finally:
                self.selecting = False
            self.hide()
        return "break"

    def hide(self):
        if self.pending:
            self.after_cancel(self.pending)
            self.pending = None
        if self.popup:
            self.popup.destroy()
            self.popup = None
        return "break"

    def enable(self, enabled):
        state = "normal" if enabled else "disabled"
        self.entry.configure(state=state)
        self.arrow.configure(state=state)
        if not enabled:
            self.hide()

    def destroy(self):
        self.hide()
        super().destroy()


class CraftForm(tk.Frame):
    def __init__(self, parent, mode, draft, changed, upgrade=None, character_name=""):
        super().__init__(parent, bg=PAPER)
        self.mode, self.changed = mode, changed
        self.on_upgrade = upgrade
        self.character_name = character_name or ""
        self.upgrade_state = "missing"
        self.pool = WorkshopPool()
        self.bases = self.pool.bases()
        self.base_labels = distinct_labels({k: tw_name(b.name) for k, b in self.bases.items()})
        self.base_legacy_keys = {tw_name(b.name, bilingual=True): k for k, b in self.bases.items()}
        self.base_keys = {label: k for k, label in self.base_labels.items()}
        aliases = {en: cn for en, _, cn in read_snapshot(glossary_path()).get("names", [])}
        self.base_rows = [
            (
                label,
                search_text(
                    " ".join(
                        (
                            label,
                            self.bases[k].name,
                            self.bases[k].poe2db_slug,
                            aliases.get(self.bases[k].name) or "",
                        )
                    )
                ),
            )
            for k, label in self.base_labels.items()
        ]
        self.current = None
        self.locked = False
        self.options, self.labels, self.keys, self.rows = {}, {}, {}, {}
        self.fields = {"initial": [], "target": []}
        self.upgrade_btn = None
        self.upgrade_note = None
        self.upgrade_objective = tk.StringVar(self, value=draft.get("upgrade_objective", "dps"))
        top = tk.Frame(self, bg=PAPER)
        top.pack(fill="x")
        tk.Label(top, text="物品基底", bg=PAPER).pack(side="left")
        self.base = SearchField(top, lambda: self.base_rows, self.sync)
        self.base.pack(side="left", fill="x", expand=True, padx=(4, 12))
        tk.Label(top, text="物品等级", bg=PAPER).pack(side="left")
        self.level = tk.StringVar(self, value=draft.get("level", "82"))
        self.level_box = ttk.Spinbox(top, from_=1, to=100, width=4, textvariable=self.level)
        self.level_box.pack(side="left", padx=(4, 10))
        self.rarity = tk.StringVar(self, value=draft.get("rarity", "自动判断"))
        tk.Label(top, text="稀有度", bg=PAPER).pack(side="left")
        self.rarity_box = ttk.Combobox(
            top, values=list(RARITIES), state="readonly", width=8, textvariable=self.rarity
        )
        self.rarity_box.pack(side="left", padx=(4, 0))
        body = tk.Frame(self, bg=PAPER)
        body.pack(fill="x", pady=(7, 0))
        panes = []
        for column, (group, title) in enumerate((("initial", "初始词缀"), ("target", "目标词缀"))):
            pane = tk.LabelFrame(body, text=title, bg=PAPER, fg="#b99155", padx=5, pady=4)
            pane.grid(row=0, column=column, sticky="nsew", padx=(0, 4) if column == 0 else (4, 0))
            body.columnconfigure(column, weight=1, uniform="craft")
            panes.append(pane)
            for side, caption in enumerate(("前缀", "后缀")):
                tk.Label(pane, text=caption, bg=PAPER, anchor="w").grid(
                    row=0, column=side, sticky="ew"
                )
                pane.columnconfigure(side, weight=1, uniform="affix")
                for slot in range(3):
                    i = 3 * side + slot
                    field = SearchField(pane, lambda g=group, n=i: self.choices(g, n), changed)
                    field.grid(row=slot + 1, column=side, sticky="ew", padx=2, pady=1)
                    self.fields[group].append(field)
            if group == "initial":
                upgrade_row = tk.Frame(pane, bg=PAPER)
                upgrade_row.grid(row=4, column=0, columnspan=2, sticky="ew", padx=2, pady=(6, 1))
                tk.Label(upgrade_row, text="升級目標", bg=PAPER).pack(side="left")
                self.upgrade_goal_box = ttk.Combobox(
                    upgrade_row,
                    state="readonly",
                    width=12,
                    values=("最高每秒傷害", "最高有效生命"),
                )
                self.upgrade_goal_box.pack(side="left", padx=(4, 8))
                self.upgrade_goal_box.set(
                    "最高有效生命" if self.upgrade_objective.get() == "ehp" else "最高每秒傷害"
                )
                self.upgrade_goal_box.bind(
                    "<<ComboboxSelected>>",
                    lambda *_: (
                        self.upgrade_objective.set(
                            "ehp" if self.upgrade_goal_box.get() == "最高有效生命" else "dps"
                        ),
                        changed(),
                    ),
                )
                self.upgrade_btn = ttk.Button(
                    upgrade_row,
                    text="更新裝備",
                    command=self.trigger_upgrade,
                )
                self.upgrade_btn.pack(side="left")
                self.upgrade_note = tk.Label(
                    pane, bg=PAPER, fg="#a6b4c0", anchor="w", wraplength=310, justify="left"
                )
                self.upgrade_note.grid(row=5, column=0, columnspan=2, sticky="ew", padx=3)

        def fit_fields(event):
            stacked = event.width < 740
            if getattr(self, "stack_fields", None) == stacked:
                return
            self.stack_fields = stacked
            body.columnconfigure(1, weight=0 if stacked else 1, uniform="" if stacked else "craft")
            for n, pane in enumerate(panes):
                pane.grid(
                    row=n if stacked else 0, column=0 if stacked else n, sticky="ew", padx=2, pady=3
                )

        body.bind("<Configure>", fit_fields)
        self.budget = tk.BooleanVar(self, value=draft.get("budget", False))
        market_bar = tk.Frame(self, bg=PAPER)
        market_bar.pack(fill="x", pady=(4, 0))
        tk.Label(market_bar, text="行情赛季", bg=PAPER).pack(side="left")
        self.league = tk.StringVar(self, value=draft.get("league", "自动"))
        self.league_box = ttk.Combobox(
            market_bar,
            textvariable=self.league,
            width=11,
            values=draft.get("league_options", ("自动",)),
        )
        self.league_box.pack(side="left", padx=(4, 10))
        self.league.trace_add("write", lambda *_: changed())
        self.season_queue = queue.SimpleQueue()
        self.season_poll = None
        self.league_box.configure(postcommand=self.request_seasons)
        self.note = tk.Label(self, bg=PAPER, fg="#a6b4c0", anchor="w")
        self.note.pack(side="left", fill="x", expand=True)
        if mode == "plan":
            self.budget_box = ttk.Checkbutton(
                market_bar,
                text="估算預算分位數",
                variable=self.budget,
                command=changed,
            )
            self.budget_box.pack(side="right")
        self.fracture = tk.StringVar(self, value=draft.get("fracture", "无"))
        self.fracture_box = ttk.Combobox(
            self, values=SLOTS, state="readonly", width=6, textvariable=self.fracture
        )
        self.fracture_box.pack(side="right", padx=(3, 8))
        tk.Label(self, text="已破裂", bg=PAPER).pack(side="right")
        self.fracture.trace_add("write", lambda *_: changed())
        self.desecration = tk.StringVar(self, value=draft.get("desecration", "无"))
        self.desecration_box = None
        if preview_enabled():
            self.desecration_box = ttk.Combobox(
                self, values=SLOTS, state="readonly", width=6, textvariable=self.desecration
            )
            self.desecration_box.pack(side="right", padx=(3, 8))
            tk.Label(self, text="亵渎词缀", bg=PAPER).pack(side="right")
            self.desecration.trace_add("write", lambda *_: changed())
        self.level.trace_add("write", self.sync)
        self.rarity.trace_add("write", lambda *_: changed())
        self.base.value.set(draft.get("base", ""))
        for group, fields in self.fields.items():
            ids = draft.get("ids", {}).get(group, [None] * 6)
            for field, value, mid in zip(fields, draft.get(group, ()), ids, strict=False):
                field.value.set(self.labels.get(mid, value))
        self.set_upgrade_state("missing", "請先載入 PoB 角色")
        if self.character_name:
            self.set_upgrade_state("ready", self.character_name)

    def set_character(self, name, ready=False):
        self.character_name = (name or "").strip()
        if ready and self.character_name:
            self.set_upgrade_state("ready", self.character_name)
        else:
            self.set_upgrade_state("missing", "請先載入 PoB 角色")

    def objective_code(self):
        return (
            "ehp"
            if self.upgrade_goal_box and self.upgrade_goal_box.get() == "最高有效生命"
            else "dps"
        )

    def trigger_upgrade(self):
        if not self.on_upgrade or not self.upgrade_btn:
            return
        action = "cancel" if self.upgrade_state == "running" else "run"
        self.on_upgrade(action, self.objective_code())

    def set_upgrade_state(self, state, detail=""):
        self.upgrade_state = state
        if not self.upgrade_btn:
            return
        if state == "running":
            self.upgrade_btn.configure(text="取消模擬", state="normal")
            self.upgrade_note.config(text="模擬計算中...")
        elif state == "ready":
            self.upgrade_btn.configure(text="更新裝備", state="normal")
            name = detail or self.character_name or "角色"
            self.upgrade_note.config(text=f"試算角色　{name}")
        elif state == "failed":
            self.upgrade_btn.configure(text="更新裝備", state="normal")
            self.upgrade_note.config(text=f"模擬失敗：{detail or '未知原因'}")
        else:
            self.upgrade_btn.configure(text="更新裝備", state="disabled")
            self.upgrade_note.config(text="未載入 PoB 角色（請先載入 PoB 角色）")
        self.lock(self.locked)

    def request_seasons(self):
        if self.season_poll is not None:
            return

        def fetch():
            from poe2brain.trade.craft_market import current_leagues

            try:
                self.season_queue.put(current_leagues())
            except Exception:
                self.season_queue.put([])

        threading.Thread(target=fetch, daemon=True).start()
        self.season_poll = self.after(100, self.show_seasons)

    def show_seasons(self):
        try:
            seasons = self.season_queue.get_nowait()
        except queue.Empty:
            self.season_poll = self.after(100, self.show_seasons)
            return
        self.season_poll = None
        if seasons:
            self.league_box.configure(values=("自动", *seasons))

    def resolve_base(self):
        raw = self.base.value.get().strip()
        if raw in self.base_keys:
            return self.base_keys[raw]
        if raw in self.base_legacy_keys:
            return self.base_legacy_keys[raw]
        if not raw:
            return None
        names = {raw.casefold(), *(n.casefold() for n in english_candidates(raw))}
        found = [k for k, b in self.bases.items() if b.name.casefold() in names]
        return found[0] if len(found) == 1 else None

    def sync(self, *_):
        try:
            ilvl = int(self.level.get())
        except ValueError:
            ilvl = 0
        key = self.resolve_base(), ilvl
        if self.current != key:
            previous = self.current
            self.current = key
            base = self.bases.get(key[0])
            self.options = self.pool.options(base, ilvl) if base and 1 <= ilvl <= 100 else {}
            self.labels = distinct_labels({k: mod_label(m) for k, m in self.options.items()})
            self.keys = {v: k for k, v in self.labels.items()}
            self.rows = {
                k: search_text(f"{label} {self.options[k].stat_text} {k}")
                for k, label in self.labels.items()
            }
            for fields in self.fields.values():
                for i, field in enumerate(fields):
                    if previous and self.options and field.value.get() not in self.keys:
                        field.value.set("")
                    limit = (base.max_prefixes if i < 3 else base.max_suffixes) if base else 0
                    field.enable(bool(self.options) and i % 3 < limit and not self.locked)
            self.note.configure(
                text=(
                    f"{len(self.options)} 条可选词缀  ·  基底上限 "
                    f"{base.max_prefixes} 前缀 / {base.max_suffixes} 后缀"
                    if base and self.options
                    else "选择基底并输入有效物品等级，即可设置词缀。"
                )
            )
        self.changed()

    def choices(self, group, slot):
        fields = self.fields[group]
        selected = [
            self.options[self.keys[f.value.get()]]
            for i, f in enumerate(fields)
            if i != slot and f.value.get() in self.keys
        ]
        side = AffixSide.PREFIX if slot < 3 else AffixSide.SUFFIX
        result = []
        for k, m in self.options.items():
            if m.affix_side != side:
                continue
            try:
                self.pool.compatible(self.bases[self.current[0]], [*selected, m])
            except ValueError:
                continue
            result.append((self.labels[k], self.rows[k]))
        return result

    def snapshot(self):
        return {
            "base": self.base.value.get(),
            "level": self.level.get(),
            "rarity": self.rarity.get(),
            "budget": self.budget.get(),
            "league": self.league.get(),
            "league_options": self.league_box.cget("values"),
            "fracture": self.fracture.get(),
            "desecration": self.desecration.get(),
            "upgrade_objective": self.objective_code(),
            "ids": {k: [self.keys.get(f.value.get()) for f in fs] for k, fs in self.fields.items()},
            **{k: [f.value.get() for f in fs] for k, fs in self.fields.items()},
        }

    def payload(self, *, initial_only=False):
        base, ilvl = self.current
        if not base or not 1 <= ilvl <= 100:
            raise ValueError("请从下拉列表选定物品基底，并输入 1–100 的物品等级。")
        data = {
            "base": base,
            "ilvl": ilvl,
            "rarity": RARITIES[self.rarity.get()],
            "mode": self.mode,
            "budget": self.mode == "plan" and self.budget.get(),
            "league": "" if self.league.get().strip() == "自动" else self.league.get().strip(),
        }
        for group, fields in self.fields.items():
            if initial_only and group == "target":
                data[group] = [None] * 6
                continue
            slots = []
            for i, f in enumerate(fields):
                raw = f.value.get().strip()
                if raw and raw not in self.keys:
                    if initial_only and group == "target":
                        slots.append(None)
                        continue
                    part = "初始" if group == "initial" else "目标"
                    side = "前缀" if i < 3 else "后缀"
                    raise ValueError(f"请从列表选定{part}{side} {i % 3 + 1}，或清空该栏。")
                slots.append(self.keys.get(raw))
            data[group] = slots
        if self.fracture.get() != "无":
            data["fractured"] = data["initial"][SLOTS.index(self.fracture.get()) - 1]
            if not data["fractured"]:
                raise ValueError("请先选定标记为破裂的初始词缀。")
        if self.desecration_box is not None and self.desecration.get() != "无":
            data["desecrated"] = data["initial"][SLOTS.index(self.desecration.get()) - 1]
            if not data["desecrated"]:
                raise ValueError("请先选定标记为亵渎的初始词缀。")
        return data

    def lock(self, locked):
        self.locked = locked
        self.base.enable(not locked)
        self.level_box.configure(state="disabled" if locked else "normal")
        self.rarity_box.configure(state="disabled" if locked else "readonly")
        self.league_box.configure(state="disabled" if locked else "normal")
        self.fracture_box.configure(state="disabled" if locked else "readonly")
        if self.desecration_box is not None:
            self.desecration_box.configure(state="disabled" if locked else "readonly")
        if self.mode == "plan":
            self.budget_box.configure(state="disabled" if locked else "normal")
        if self.upgrade_goal_box is not None:
            self.upgrade_goal_box.configure(state="disabled" if locked else "readonly")
        if self.upgrade_btn is not None:
            if self.upgrade_state == "missing" or not self.on_upgrade:
                self.upgrade_btn.configure(state="disabled")
            elif self.upgrade_state == "running":
                self.upgrade_btn.configure(state="normal")
            else:
                self.upgrade_btn.configure(state="disabled" if locked else "normal")
        base = self.bases.get(self.current[0])
        for fields in self.fields.values():
            for i, f in enumerate(fields):
                cap = (base.max_prefixes if i < 3 else base.max_suffixes) if base else 0
                f.enable(not locked and bool(self.options) and i % 3 < cap)

    def destroy(self):
        if self.season_poll is not None:
            self.after_cancel(self.season_poll)
        self.pool.close()
        super().destroy()
