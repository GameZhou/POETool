# SPDX-License-Identifier: GPL-3.0-only
"""Exile Workshop, a local Windows client for the public poe2brain CLI."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import uuid
import webbrowser
import xml.etree.ElementTree as ET
from concurrent.futures import Future
from pathlib import Path
from tkinter import messagebox, ttk

from poe2brain import ATTRIBUTION
from poe2brain.config import POE2_PATCH, REPO_ROOT
from poe2brain.desktop_catalog import CATALOG
from poe2brain.desktop_character import (
    available_saves,
    builds_directory,
    character_settings,
    editor_command,
    find_launcher,
    load_character_report,
    read_character_save,
    remember_character,
    remember_launcher,
    save_character_report,
    save_import_for_editing,
    source_path,
)
from poe2brain.desktop_first_run import load_skip_workshop_guide, save_skip_workshop_guide
from poe2brain.desktop_picker import ask_path
from poe2brain.desktop_poecharm import invoke_poecharm_start, is_poecharm, poecharm_environment
from poe2brain.desktop_recipe_view import configure_recipe, write_report
from poe2brain.desktop_release import open_release
from poe2brain.desktop_results import equipped_label, equipped_sections, sections, slot_dps_metric
from poe2brain.desktop_rules import activate_desktop_rules, preview_enabled
from poe2brain.desktop_slots import comparison_pair, comparison_sources, new_slot, saved_slots
from poe2brain.desktop_split import ScrollForm, SplitPane, load_craft_layout, save_craft_layout

NAV, NAV_HI, GOLD = "#14181c", "#222a31", "#e7b86a"
PAPER, WHITE, INK, MUTED, RULE = "#0f1317", "#171d23", "#e7edf3", "#95a2ae", "#2b3540"
FONT = "Microsoft YaHei UI"
MONO = "Consolas"


def label(parent, text, size=10, color=INK, bg=PAPER, *, bold=False, **kwargs):
    return tk.Label(
        parent,
        text=text,
        fg=color,
        bg=bg,
        anchor="w",
        font=(FONT, size, "bold" if bold else "normal"),
        **kwargs,
    )


def button(parent, title, command, *, primary=False):
    return tk.Button(
        parent,
        text=title,
        command=command,
        relief="flat",
        borderwidth=0,
        font=(FONT, 10),
        padx=12,
        pady=5,
        cursor="hand2",
        bg=GOLD if primary else NAV_HI,
        fg="#1a1f24" if primary else INK,
        activebackground="#f0c77d",
        activeforeground="#101418",
    )


class Workshop(tk.Tk):
    def __init__(self, *, open_character=False, open_crafting=False):
        super().__init__()
        self.title("流放工坊 · 流亡黯道 2")
        if os.name == "nt":
            self.iconbitmap(default=str(Path(__file__).with_name("workshop.ico")))
        width, height = self.winfo_screenwidth(), self.winfo_screenheight()
        scale = self.winfo_fpixels("1i") / 96
        self.craft_layout = load_craft_layout()
        self.layout_needs_save = False
        window = self.craft_layout.get("window", {})
        self.normal_size = (
            min(window.get("width", min(int(1060 * scale), width - 40)), width),
            min(window.get("height", min(int(720 * scale), height - 90)), height),
        )
        self.geometry(f"{self.normal_size[0]}x{self.normal_size[1]}")
        self.minsize(min(760, width - 40), min(590, height - 90))
        if os.name == "nt" and window.get("zoomed"):
            self.state("zoomed")
        self.configure(bg=PAPER)
        self.option_add("*Font", (FONT, 10))
        self.option_add("*TCombobox*Listbox.font", (FONT, 10))
        self.option_add("*TCombobox*Listbox.background", WHITE)
        self.option_add("*TCombobox*Listbox.foreground", INK)
        self.option_add("*Label.foreground", INK)
        self.option_add("*Text.foreground", INK)
        self.option_add("*Text.background", WHITE)
        self.option_add("*Text.insertBackground", INK)
        self._init_styles()
        self.jobs = queue.Queue()
        self.process = None
        self.pending_group = None
        self.nav = {}
        self.toolbox = None
        self.last_data = None
        self.inputs = []
        self.drafts = {}
        self.last_imported_slot = ""
        self.craft_form = None
        self.craft_draft = {}
        self.character_prefs = character_settings()
        self.character_directory = self.character_prefs.get("directory", "")
        self.launcher = find_launcher(
            self.character_directory, self.character_prefs.get("launcher")
        )
        self.analysis_history = {}
        self.priority_window = None
        self.tree_page = None
        self.compare_page = None
        self.comparison_report = None
        self.skill_page = None
        self.audit_snapshot = load_character_report()
        self.last_complete_audit = (self.audit_snapshot or {}).get("report")
        last = self.last_complete_audit or {}
        self.last_audit_code = last.get("equipment_build_code", "")
        self.last_audit_name = last.get("name", "")
        self.submitted_audit_source = ""
        self.cancel_requested = False
        self.initial_upgrade_active = False
        self.drawer = None
        self.character_controls = []
        self.action = None
        if last.get("file") and last.get("revision"):
            self.analysis_history[Path(last["file"])] = (
                last["revision"],
                last["audit"]["sustainable_pinnacle_stats"],
                last.get("previous_stats"),
            )
        self.protocol("WM_DELETE_WINDOW", self.close)
        self._sidebar()
        self._workspace()
        self.bind("<<CraftLayoutChanged>>", self.remember_craft_layout)
        self.bind("<MouseWheel>", ScrollForm.scroll_wheel, add="+")
        self.bind("<Configure>", self.fit_workspace, add="+")
        self.select_group("装备制作模拟" if open_crafting else "BD 分析与优化")
        if os.environ.get("WORKSHOP_ROOT"):
            from poe2brain.desktop_update import attach

            attach(self)
        self.guide_status_var = tk.StringVar(value="")
        self.after_idle(self._open_startup_guide_if_needed)

    def _refresh_audit_title(self):
        title = "角色報告"
        if self.audit_snapshot:
            name = self.last_audit_name
            if len(name) > 28:
                name = name[:27] + "…"
            timestamp = self.audit_snapshot["updated_at"][:16].replace("T", " ")
            title += f" · {name}"
            if timestamp:
                title += f" · 上次更新 {timestamp}"
            if self.inputs and self.inputs[0]() != self.audit_snapshot["source"]:
                title += " · 所選來源待更新"
        self.panel_title.config(text=title)

    def _init_styles(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            ".",
            background=WHITE,
            foreground=INK,
            fieldbackground=WHITE,
            arrowcolor=INK,
            bordercolor=RULE,
        )
        style.map("TButton", background=[("active", NAV_HI)], foreground=[("active", INK)])
        style.configure(
            "TCombobox", fieldbackground=WHITE, background=WHITE, foreground=INK, bordercolor=RULE
        )
        style.map(
            "TCombobox", fieldbackground=[("readonly", WHITE)], foreground=[("readonly", INK)]
        )
        style.configure("TEntry", fieldbackground=WHITE, foreground=INK, insertcolor=INK)
        style.configure("TCheckbutton", background=WHITE, foreground=INK)
        style.configure(
            "Vertical.TScrollbar",
            troughcolor=WHITE,
            background=NAV_HI,
            bordercolor=RULE,
            arrowcolor=INK,
        )
        style.configure("Amber.TLabel", background=PAPER, foreground=GOLD, font=(MONO, 10, "bold"))

    def _sidebar(self):
        side = self.sidebar = tk.Frame(self, bg=NAV, padx=10, pady=14, width=172)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        label(side, "流放工坊", 15, INK, NAV, bold=True).pack(anchor="w", padx=6)

        for name in (*CATALOG, "資料工具"):
            btn = tk.Button(
                side,
                text={"BD 分析与优化": "角色分析", "装备制作模拟": "裝備製作"}.get(name, name),
                width=12,
                anchor="w",
                bd=0,
                relief="flat",
                bg=NAV,
                fg="#c5d1dc",
                activebackground=NAV_HI,
                activeforeground=INK,
                padx=10,
                pady=7,
                cursor="hand2",
                font=(FONT, 10),
                command=lambda n=name: self.select_group(n),
            )
            btn.pack(fill="x", pady=2)
            self.nav[name] = btn
        button(side, "編年史 1.0", lambda: open_release(self)).pack(fill="x", pady=2)
        version = "1.0 預覽" if preview_enabled() else POE2_PATCH
        label(side, f"試算 {version}", 9, GOLD, NAV).pack(side="bottom", anchor="w", padx=8)
        tk.Button(
            side,
            text="工坊指南",
            bg=NAV,
            fg=INK,
            bd=0,
            relief="flat",
            cursor="hand2",
            command=self.guide,
            font=(FONT, 10),
        ).pack(side="bottom", anchor="w", padx=5, pady=(0, 8))

    def _workspace(self):
        main = self.main_area = tk.Frame(self, bg=PAPER, padx=18, pady=14)
        main.pack(side="left", fill="both", expand=True)
        top = tk.Frame(main, bg=PAPER)
        top.pack(fill="x")
        self.breadcrumb = ttk.Label(top, text="首頁", style="Amber.TLabel")

        self.heading = label(top, "", 20, bold=True)
        self.heading.pack(side="left")
        self.selector = ttk.Combobox(top, state="readonly", width=18, font=(FONT, 11))
        self.selector.pack(side="right", pady=7)
        self.selector.bind("<<ComboboxSelected>>", lambda _: self.select_action())
        self.hint = label(main, "", 10, MUTED, wraplength=650, justify="left")
        self.hint.pack(fill="x", pady=(6, 16))
        self.work_area = SplitPane(main, self.craft_layout.setdefault("workspace", {}))
        self.work_area.bind("<Configure>", lambda _event: self.layout_body(), add="+")
        self.form = tk.Frame(self.work_area, bg=PAPER)
        bar = self.run_bar = tk.Frame(main, bg=PAPER)
        bar.pack(fill="x", pady=(8, 15))
        self.settings_button = button(
            bar, "收合設定", lambda: self.set_settings(not bool(self.form.winfo_manager()))
        )
        self.settings_button.pack(side="right")
        self.go = button(bar, "執行", self.run, primary=True)
        self.go.pack(side="left")
        self.follow_btn = button(bar, "跟著步驟製作", self.open_follow)
        self.status = label(bar, "", 10, MUTED)
        self.status.pack(side="left", padx=12)
        self.cancel_btn = button(bar, "取消執行", self.cancel)
        self.example_btn = button(bar, "載入範例構築", self.fill_sample)
        self.sync_craft_btn = button(bar, "更新製作資料", lambda: self.run(refresh=True))
        self.work_area.pack(fill="both", expand=True)
        panel = self.report_panel = tk.Frame(
            self.work_area, bg=WHITE, highlightbackground=RULE, highlightthickness=1
        )
        panel.grid(row=1, column=0, sticky="nsew")
        toolbar = tk.Frame(panel, bg=WHITE, padx=13, pady=7)
        toolbar.pack(fill="x")
        self.panel_title = label(toolbar, "角色報告", 11, bg=WHITE, bold=True)
        self.panel_title.pack(side="left")

        self.raw = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="原始 JSON", variable=self.raw, command=self.show_data).pack(
            side="right", padx=4
        )
        self.report_divider = tk.Frame(panel, bg=RULE, height=1)
        self.report_divider.pack(fill="x")
        self.report_tabs = tk.Frame(panel, bg=WHITE, padx=6, pady=3)
        self.report_view = tk.StringVar(value="总览")
        self.slot_tabs = tk.Frame(panel, bg=WHITE, padx=6, pady=3)
        for tab in ("總覽", "技能", "裝備", "天賦"):
            self.report_choice(self.slot_tabs, tab, tab, self.report_view, self.show_data)
        button(self.slot_tabs, "對比此構築…", self.compare_imported).pack(side="right")
        button(self.slot_tabs, "匯入另一份", self.import_another).pack(side="right", padx=4)
        self.equipment_row = tk.Frame(panel, bg=WHITE, padx=13)
        label(self.equipment_row, "選擇裝備", bg=WHITE).pack(side="left")
        self.equipment_box = ttk.Combobox(self.equipment_row, state="readonly", width=32)
        self.equipment_box.pack(side="left", padx=6, pady=4)
        self.equipment_box.bind("<<ComboboxSelected>>", lambda _: self.show_data())
        button(self.equipment_row, "單項試作", self.single_craft).pack(side="left", padx=4)
        button(self.equipment_row, "逐步跟做", self.open_follow).pack(side="left", padx=6)
        self.equipment_report = None
        self.equipment_plans = {}
        self.equipment_job = None
        self.equipment_slot = None
        self.section_var = tk.StringVar(self, "总览")
        self.subnav = tk.Frame(self.report_tabs, bg=WHITE)
        self.section_options = {
            "总览": ("總覽", ()),
            "主力输出": ("技能", ()),
            "天賦樹": ("天賦樹", ()),
            "实战与承伤": ("生存", ()),
            "装备与词缀": ("裝備", (("装备与词缀", "裝備清單"), ("当前装备提升", "製作提升"))),
            "提升方案": (
                "提升",
                (("實際替換", "實際替換"), ("提升方案", "提升方向"), ("提升排序", "提升排序")),
            ),
        }
        sections = tk.Frame(self.report_tabs, bg=WHITE)
        sections.pack(fill="x")
        for key, (caption, _) in self.section_options.items():
            self.report_choice(sections, caption, key, self.section_var, self.select_section)
        self.result_body = tk.Frame(panel, bg=WHITE)
        self.result_body.pack(fill="both", expand=True)
        self.text_body = tk.Frame(self.result_body, bg=WHITE)
        self.text_body.pack(fill="both", expand=True)
        self.metrics_strip = tk.Frame(self.text_body, bg=WHITE)
        self.metrics_strip.pack(fill="x")
        scroll = ttk.Scrollbar(self.text_body)
        scroll.pack(side="right", fill="y")
        self.output = tk.Text(
            self.text_body,
            bg=WHITE,
            fg=INK,
            wrap="word",
            relief="flat",
            padx=15,
            pady=10,
            font=(FONT, 10),
            yscrollcommand=scroll.set,
            state="disabled",
            width=1,
            height=6,
        )
        self.output.pack(fill="both", expand=True)
        scroll.config(command=self.output.yview)
        for name, size, color, above, below in (
            ("heading", 13, INK, 0, 6),
            ("title", 11, GOLD, 8, 2),
            ("body", 10, INK, 1, 3),
            ("error", 11, "#ff998e", 3, 5),
        ):
            self.output.tag_configure(
                name,
                foreground=color,
                spacing1=above,
                spacing3=below,
                font=(FONT, size, "bold" if name != "body" else "normal"),
            )
        self.output.tag_configure("json", font=(MONO, 10), foreground=GOLD)
        configure_recipe(self.output)
        self.output.tag_configure("trade_link", foreground=GOLD, underline=True, spacing1=8)
        self.output.tag_bind("trade_link", "<Button-1>", self.open_trade)
        self.output.tag_bind("trade_link", "<Enter>", lambda _: self.output.config(cursor="hand2"))
        self.output.tag_bind("trade_link", "<Leave>", lambda _: self.output.config(cursor="xterm"))
        self.output.tag_configure("craft_link", foreground=GOLD, underline=True, spacing1=8)
        self.output.tag_bind("craft_link", "<Button-1>", self.open_craft_source)
        self.output.tag_bind("craft_link", "<Enter>", lambda _: self.output.config(cursor="hand2"))
        self.output.tag_bind("craft_link", "<Leave>", lambda _: self.output.config(cursor="xterm"))

    def open_craft_source(self, _event):
        from urllib.parse import quote

        slug = (self.last_data or {}).get("source")
        if slug and self.craft_form:
            webbrowser.open("https://poe2db.tw/tw/" + quote(slug, safe=""))

    def open_trade(self, _event):
        url = (self.last_data or {}).get("trade_url") or ""
        if url.startswith("https://www.pathofexile.com/trade2/"):
            webbrowser.open(url)

    def select_group(self, name):
        tools_open = self.toolbox is not None and self.toolbox.winfo_manager()
        returning = tools_open and name == self.group
        if self.process and name != "資料工具" and not returning:
            if self.action.command == "pob audit" and name != self.group:
                self.pending_group = name
                self.cancel()
            return
        if name == "資料工具":
            if self.toolbox is None:
                from poe2brain.desktop_toolbox import Toolbox

                try:
                    self.toolbox = Toolbox(self)
                except (OSError, ValueError) as exc:
                    messagebox.showerror("資料工具", f"無法讀取本機資料庫。\n{exc}", parent=self)
                    return
            self.close_drawer()
            self.main_area.pack_forget()
            self.toolbox.pack(side="left", fill="both", expand=True)
        elif tools_open:
            self.toolbox.pack_forget()
            self.main_area.pack(side="left", fill="both", expand=True)
        caption = self.nav[name].cget("text")
        self.title(f"{caption} · 流放工坊")
        for n, btn in self.nav.items():
            btn.config(bg=NAV_HI if n == name else NAV, fg=GOLD if n == name else "#c5d1dc")
        if name == "資料工具" or returning:
            return
        self.group = name
        self.heading.config(text=caption)

        choices = CATALOG[name]
        self.selector.config(values=[a.title for a in choices])
        self.selector.current(0)
        self.select_action()

    def select_action(self, values=None):
        self.close_drawer()
        self.clear_panels()
        self.set_settings(True)
        self.set_priority_report(None)
        self.follow_btn.pack_forget()
        self.equipment_row.pack_forget()
        self.open_after_analysis = False
        if self.craft_form is not None:
            self.craft_draft = self.craft_form.snapshot()
            self.craft_form = None
        elif self.action:
            self.drafts[self.action.command] = [read() for read in self.inputs]
        self.action = CATALOG[self.group][self.selector.current()]
        self.layout_body()
        self.panel_title.config(
            text="角色報告" if self.action.command == "pob audit" else self.action.title + " · 結果"
        )
        self.hint.config(text=self.action.hint)
        character = self.action.command == "pob audit"
        self.slot_tabs.pack_forget()
        self.report_tabs.pack_forget()
        self.report_view.set("总览")
        self.section_var.set("总览")
        self.subnav.pack_forget()
        if character:
            self.report_tabs.pack(fill="x", before=self.report_divider)

        elif self.action.command == "craft plan":
            self.follow_btn.pack(side="left", after=self.go, padx=5)
        self.go.config(text="更新" if character else "執行")
        self.character_controls = []
        self.example_btn.pack_forget()
        self.sync_craft_btn.pack_forget()
        if self.action.command == "pob load":
            self.example_btn.pack(side="right")
        for child in self.form.winfo_children():
            child.destroy()
        self.inputs = []
        saved = (
            values
            if values is not None
            else self.drafts.get(self.action.command, [f.default for f in self.action.fields])
        )
        slot_choices = ()
        if self.action.command == "pob load" and values is None and "pob load" not in self.drafts:
            saved = ["", new_slot(saved_slots())]
        if self.action.command in ("pob stats", "pob compare"):
            slots = saved_slots()
            slot_choices = list(slots)
            if self.action.command == "pob stats" and values is None:
                saved = [
                    next(
                        (
                            s
                            for s in (*saved, self.last_imported_slot, "main", *slots)
                            if s in slots
                        ),
                        "",
                    )
                ]
            elif self.action.command == "pob compare":
                if self.comparison_report:
                    name = self.comparison_report["label"]
                    slots[name] = self.comparison_report
                    slot_choices.append(name)
                character_file = self.character_prefs.get("file", "")
                draft = self.drafts.get("pob audit", [""])[0]
                if draft and (path := source_path(draft)) and path.is_file():
                    character_file = str(path)
                if character_file and Path(character_file).is_file():
                    slot_choices.append(character_file)
                saved = comparison_pair(slots, character_file, previous=saved)
                self.go.config(text="對比")
        if self.action.command in ("craft plan", "craft odds"):
            from poe2brain.desktop_crafting import CraftForm

            mode = self.action.command.split()[1]
            viewport = ScrollForm(self.form)
            viewport.pack(fill="both", expand=True)
            self.craft_form = CraftForm(
                viewport.canvas,
                mode,
                self.craft_draft,
                self.craft_changed,
                upgrade=self.handle_initial_upgrade,
                character_name=self.last_audit_name,
                layout=self.craft_layout,
            )
            self.craft_form.set_character(self.last_audit_name, bool(self.last_audit_code))
            viewport.display(self.craft_form)
            self.go.config(text="計算製作路線" if mode == "plan" else "計算命中率")
            self.sync_craft_btn.pack(side="right")
        for field, value in [] if self.craft_form else zip(self.action.fields, saved, strict=True):
            if field.kind == "character":
                source = value
                if values is None and self.action.command not in self.drafts:
                    source = (self.audit_snapshot or {}).get("source") or self.character_prefs.get(
                        "file", ""
                    )
                self.character_form(source)
                continue
            label(self.form, field.label, 10, bold=True).pack(anchor="w")
            row = tk.Frame(self.form, bg=PAPER)
            row.pack(fill="x", pady=(3, 6))
            if field.kind == "multiline":
                entry = tk.Text(row, height=4, wrap="word", font=(FONT, 10), relief="solid", bd=1)
                entry.insert("1.0", value)
                entry.pack(fill="x")
                self.inputs.append(lambda e=entry: e.get("1.0", "end-1c"))
                continue
            var = tk.StringVar(value=value)
            if field.kind in ("compare_build", "saved_slot"):
                entry = ttk.Combobox(row, textvariable=var, values=slot_choices, state="readonly")
            elif field.kind == "choice":
                entry = ttk.Combobox(row, textvariable=var, values=field.choices, state="readonly")
            else:
                entry = ttk.Entry(row, textvariable=var, font=(FONT, 11))
                entry.bind("<Return>", lambda _: self.run())
            entry.pack(side="left", fill="x", expand=True, ipady=4)
            self.inputs.append(var.get)
            if field.kind in ("build", "compare_build", "filter", "save_filter"):
                button(row, "瀏覽…", lambda k=field.kind, v=var: self.browse(k, v)).pack(
                    side="left", padx=(8, 0)
                )
        self.raw.set(False)
        self.status.config(text="")
        if character:
            if self.last_complete_audit is not None:
                self.last_data = self.last_complete_audit
                self._refresh_audit_title()
                self.show_data()
                if self.inputs[0]() == self.audit_snapshot["source"]:
                    self.set_settings(False)
            else:
                self.last_data = None
                self._refresh_audit_title()
                self.write([("body", "尚無已儲存的報告。請選擇角色或填入分享碼，再點擊「更新」。")])
        else:
            self.last_data = None
            hint = (
                "左右各選一份構築，再點「對比」。"
                if self.action.command == "pob compare"
                else "執行後可在這裡查看結果。"
            )
            self.write([("body", hint)])

    def craft_changed(self):
        if self.last_data is not None:
            self.last_data = None
            self.raw.set(False)
            self.write([("body", "設定已變更，請重新計算。")])
        self.status.config(text="")

    def character_form(self, selected):
        root = Path(self.character_directory) if self.character_directory else None
        choices = {}

        def refresh_choices():
            paths = available_saves(self.character_directory, self.launcher)
            choices.clear()
            for p in paths:
                key = p.relative_to(root) if root and p.is_relative_to(root) else p
                choices[str(key)] = str(p)
            entry.config(values=list(choices))

        label(self.form, "角色存檔、PoB2 分享碼或連結", 10, bold=True).pack(anchor="w")
        row = tk.Frame(self.form, bg=PAPER)
        row.pack(fill="x", pady=(4, 3))
        value = tk.StringVar()
        entry = ttk.Combobox(row, textvariable=value, postcommand=refresh_choices, font=(FONT, 11))
        value.set(selected)
        entry.pack(side="left", fill="x", expand=True, ipady=3)
        self.inputs.append(lambda: choices.get(value.get(), value.get().strip()))
        pick_file = button(row, "選擇檔案…", self.pick_character)
        pick_dir = button(row, "選擇資料夾…", self.pick_character_dir)
        for b in (pick_file, pick_dir):
            b.pack(side="left", padx=(6, 0))
        self.character_controls = [entry, pick_file, pick_dir]
        connection = tk.Frame(self.form, bg=PAPER)
        connection.pack(fill="x", pady=(4, 0))
        open_label = "開啟中文 PoB2" if is_poecharm(self.launcher) else "開啟 PoB2"
        button(connection, open_label, self.open_pob).pack(side="left")
        import_button = button(connection, "匯入分享碼或連結…", self.import_dialog)
        import_button.pack(side="left", padx=(6, 0))
        self.character_controls.append(import_button)
        self.launcher_button = button(connection, "選擇編輯器…", self.choose_launcher)
        self.launcher_button.pack(side="left", padx=6)
        self.character_controls.append(self.launcher_button)
        self.connection_label = label(
            connection,
            "PoeCharm · 簡體中文"
            if is_poecharm(self.launcher)
            else (self.launcher.parent.name if self.launcher else "首次使用可指定 PoeCharm3.exe"),
            9,
            MUTED,
        )
        self.connection_label.pack(side="left")

        def mark_pending(*_):
            self._refresh_audit_title()
            if self.last_complete_audit is None:
                self.write([("body", "尚無已儲存的報告。請選擇角色或填入分享碼，再點擊「更新」。")])

        value.trace_add("write", mark_pending)

    def import_dialog(self):
        dialog = self.open_drawer("匯入角色")
        dialog.configure(bg=PAPER, padx=14, pady=12)
        label(dialog, "PoB2 分享碼或角色連結", bold=True).pack(anchor="w")
        entry = tk.Text(dialog, height=6, width=62, wrap="char")
        entry.pack(fill="both", expand=True, pady=8)
        bar = tk.Frame(dialog, bg=PAPER)
        bar.pack(fill="x")

        def read_text():
            path = ask_path(parent=dialog, filetypes=[("分享碼文字檔", "*.txt")])
            if path:
                try:
                    code = Path(path).read_text(encoding="utf-8-sig").strip()
                except (OSError, ValueError) as exc:
                    self.status.config(text=str(exc))
                    return
                entry.delete("1.0", "end")
                entry.insert("1.0", code)

        def submit():
            source = entry.get("1.0", "end-1c").strip()
            if not source:
                entry.focus_set()
                return
            self.close_drawer()
            self.select_action([source])

        button(bar, "從文字檔讀取…", read_text).pack(side="left")
        button(bar, "使用此來源", submit, primary=True).pack(side="right")
        entry.focus_set()

    def choose_launcher(self):
        path = ask_path(
            parent=self,
            title="選擇 PoeCharm3.exe（中文）或 PoB2 桌面程式",
            initialdir=str(self.launcher.parent) if self.launcher else None,
            filetypes=[("PoB2 程式", "*.exe")],
        )
        if not path:
            return False
        self.launcher = Path(path).resolve()
        try:
            remember_launcher(self.launcher)
        except OSError as exc:
            self.status.config(text=f"無法儲存程式路徑：{exc}")
        if not self.process:
            self.select_action([self.inputs[0]()])
        else:
            self.connection_label.config(text=self.launcher.parent.name)
        return True

    def open_pob(self):
        source = self.inputs[0]().strip()
        path = source_path(source) if source else None
        try:
            if source and not (path and path.is_file() and path.suffix.lower() == ".xml"):
                if self.process:
                    self.open_after_analysis = True
                else:
                    self.run(import_for_edit=True)
                return
            if path:
                cmd = editor_command(self.launcher, path)
            else:
                if not self.launcher or not self.launcher.is_file():
                    if not self.choose_launcher():
                        return
                    if self.inputs[0]().strip():
                        self.open_pob()
                        return
                cmd = editor_command(self.launcher, None)
            chinese = is_poecharm(self.launcher)
            receipt = (
                Path(cmd[0]).parent / f".opened-{uuid.uuid4().hex}" if path and chinese else None
            )
            self.open_receipt = receipt
            opts = {"env": poecharm_environment(path, receipt)} if receipt else {}
            editor = subprocess.Popen(cmd, cwd=Path(cmd[0]).parent, **opts)
            if path:
                self.connection_label.config(
                    text=f"正在開啟 {path.name}" if chinese else f"連動存檔：{path.name}"
                )
            if chinese:
                try:
                    helper = invoke_poecharm_start(editor.pid)
                except OSError:
                    self.connection_label.config(
                        text="無法啟動 PoeCharm 聯動程序，請檢查編輯器路徑。"
                    )
                else:
                    self.after(
                        300,
                        self.check_charm_start,
                        helper,
                        path,
                        receipt,
                        time.monotonic() + 60,
                        self.connection_label,
                    )
        except (OSError, ValueError, ET.ParseError) as exc:
            self.status.config(text=str(exc))

    def check_charm_start(self, helper, path, receipt, deadline, label):
        received = False
        if receipt:
            try:
                received = (
                    receipt.read_text(encoding="ascii") == path.resolve().as_posix().encode().hex()
                )
                if received:
                    receipt.unlink(missing_ok=True)
            except (OSError, UnicodeError):
                pass
        if not received and time.monotonic() < deadline and (receipt or helper.poll() is None):
            self.after(300, self.check_charm_start, helper, path, receipt, deadline, label)
            return
        if (
            receipt == self.open_receipt
            and label.winfo_exists()
            and self.inputs
            and self.inputs[0]() == (str(path) if path else "")
        ):
            if received:
                label.config(text=f"已在中文 PoB2 載入 {path.name}")
            elif receipt or helper.poll():
                label.config(text="PoB2 未確認載入；請核對目前編輯器是否支援此存檔。")

    def pick_character(self):
        path = ask_path(
            parent=self,
            initialdir=self.character_directory or None,
            filetypes=[("PoB2 角色存檔", "*.xml *.build")],
        )
        if path:
            selected = Path(path).resolve()
            root = Path(self.character_directory) if self.character_directory else None
            if not root or not selected.is_relative_to(root):
                self.character_directory = str(selected.parent)
            self.select_action([str(selected)])

    def pick_character_dir(self, path=None):
        if path is None:
            path = ask_path(
                parent=self, mode="directory", initialdir=self.character_directory or None
            )
        if not path:
            return
        folder = Path(path)
        launcher = find_launcher(str(folder.parent if folder.is_file() else folder))
        linked = launcher and (launcher == folder or launcher.is_relative_to(folder))
        if linked:
            self.launcher = launcher
        self.character_directory = str(builds_directory(Path(path)))
        self.character_prefs = {"directory": self.character_directory}
        self.select_action([""])
        try:
            remember_character(self.character_directory)
            if linked:
                remember_launcher(launcher)
        except OSError as exc:
            self.status.config(text=f"無法儲存資料夾設定：{exc}")
        if not self.inputs[0]():
            self.status.config(text="在 PoB2 儲存後，請展開存檔清單選擇角色。")

    def browse(self, kind, var):
        types = (
            [("PoB2 構築", "*.xml *.build")]
            if kind in ("build", "compare_build")
            else [("物品篩選器", "*.filter")]
        )
        if kind == "save_filter":
            path = ask_path(
                mode="save",
                parent=self,
                defaultextension=".filter",
                filetypes=types,
                initialfile="流放工坊.filter",
            )
        else:
            path = ask_path(parent=self, filetypes=[*types, ("所有文件", "*.*")])
        if path:
            var.set(path)

    def fill_sample(self):
        sample = REPO_ROOT / "benchmarks" / "fixtures" / "amazon_ice_shot_0_5_5.xml"
        if not sample.is_file():
            self.status.config(text="找不到隨附的範例檔案。")
            return
        self.select_action([str(sample), "demo"])

    def compare_imported(self):
        slot = Path(self.last_data["snapshot_path"]).stem
        pair = comparison_pair(
            saved_slots(),
            self.character_prefs.get("file", ""),
            slot,
            self.drafts.get("pob compare", ()),
        )
        index = next(
            i for i, action in enumerate(CATALOG[self.group]) if action.command == "pob compare"
        )
        self.selector.current(index)
        self.select_action(pair)
        if all(self.inputs[i]() for i in (0, 1)):
            self.run()

    def import_another(self):
        index = next(
            i for i, action in enumerate(CATALOG[self.group]) if action.command == "pob load"
        )
        self.selector.current(index)
        self.select_action(["", new_slot(saved_slots())])

    def compare_character_tree(self):
        left, right = self.tree_page.paths
        if not left:
            code = (self.last_data.get("skill_analysis") or {}).get("code") or self.last_data.get(
                "equipment_build_code"
            )
            if not code:
                return
            left = f"角色報告 · {self.tree_page.names[0]}"
            self.comparison_report = {"label": left, "code": code}
        index = next(
            i for i, action in enumerate(CATALOG[self.group]) if action.command == "pob compare"
        )
        self.selector.current(index)
        self.select_action([left, right])
        self.run()

    def write(self, lines):
        self.update_metrics()
        write_report(self.output, list(lines))
        self.output.yview_moveto(0)

    def report_choice(self, parent, caption, value, var, command):
        tk.Radiobutton(
            parent,
            text=caption,
            value=value,
            variable=var,
            command=command,
            indicatoron=False,
            bd=0,
            relief="flat",
            padx=12,
            pady=4,
            bg=WHITE,
            fg=INK,
            selectcolor="#354b60",
            activebackground=NAV_HI,
            activeforeground=INK,
            font=(FONT, 10),
            cursor="hand2",
        ).pack(side="left", padx=(0, 3))

    def select_section(self):
        key = self.section_var.get()
        show_replacements = key == "提升方案" and (self.last_data or {}).get("skill_analysis")
        self.report_view.set("實際替換" if show_replacements else key)
        self.subnav.pack_forget()
        for w in self.subnav.winfo_children():
            w.destroy()
        options = self.section_options[key][1]
        if options:
            self.subnav.pack(fill="x", pady=(3, 0))
            for value, caption in options:
                self.report_choice(self.subnav, caption, value, self.report_view, self.show_data)
        self.show_data()

    def layout_body(self):
        crafting = self.action and self.action.command in ("craft plan", "craft odds")
        if crafting and self.settings_expanded:
            horizontal_minimum = (self.winfo_pixels("300p"), self.winfo_pixels("165p"))
            wide = self.winfo_width() >= 1280 and self.work_area.winfo_width() >= (
                sum(horizontal_minimum) + 8
            )
            direction = "horizontal" if wide else "vertical"
            if self.work_area.direction != direction:
                self.form.grid_forget()
                self.report_panel.grid_forget()
                self.work_area.show_pair(
                    self.form,
                    self.report_panel,
                    direction,
                    horizontal_minimum if wide else (100, 90),
                    default=0.55,
                )
            return
        self.work_area.clear_pair()
        self.work_area.columnconfigure(0, weight=1)
        self.work_area.rowconfigure(1, weight=1)
        if self.settings_expanded:
            self.form.grid(row=0, column=0, sticky="new", pady=(0, 6))
        else:
            self.form.grid_remove()
        self.report_panel.grid(row=1, column=0, sticky="nsew")

    def fit_workspace(self, event):
        if event.widget is not self:
            return
        if self.state() == "normal" and event.width > 1 and event.height > 1:
            self.normal_size = event.width, event.height
        self.layout_body()
        compact = event.width < 1040
        if compact == getattr(self, "_compact", None):
            return
        self._compact = compact
        self.sidebar.config(width=108 if compact else 184, padx=4 if compact else 10)
        for child in self.sidebar.winfo_children():
            if isinstance(child, tk.Label):
                if child.cget("text") == "流放工坊":
                    child.config(font=(FONT, 10 if compact else 15, "bold"))
                elif child.cget("text") == "流亡黯道 2":
                    child.config(text="流亡 2" if compact else "流亡黯道 2")
                elif child.cget("text") == "流亡 2" and not compact:
                    child.config(text="流亡黯道 2")
        self.main_area.config(padx=6 if compact else 18, pady=5 if compact else 12)
        for btn in self.nav.values():
            btn.config(padx=5 if compact else 10)

    def update_metrics(self):
        for widget in self.metrics_strip.winfo_children():
            widget.destroy()
        if not self.last_data or self.raw.get() or not self.action:
            return
        source = self.last_data
        if self.action.command == "pob audit" and self.report_view.get() == "总览":
            source = source.get("scenarios", {}).get("configured", {}).get("stats", {})
            keys = (
                ("綜合每秒傷害", "CombinedDPS"),
                ("有效生命", "TotalEHP"),
                ("生命", "Life"),
                ("能量護盾", "EnergyShield"),
            )
        elif self.action.command in ("pob load", "pob stats"):
            keys = (slot_dps_metric(source), ("有效生命", "total_ehp"), ("生命", "life"))
        else:
            return
        for i, (name, key) in enumerate(keys):
            v = source.get(key)
            if not isinstance(v, (int, float)):
                continue
            card = tk.Frame(self.metrics_strip, bg=NAV_HI, padx=8, pady=5)
            card.grid(row=0, column=i, sticky="ew", padx=2, pady=3)
            self.metrics_strip.columnconfigure(i, weight=1, uniform="stat")
            label(card, name, 9, MUTED, NAV_HI).pack(anchor="w")
            tk.Label(card, text=f"{v:,.0f}", bg=NAV_HI, fg=GOLD, font=(MONO, 14, "bold")).pack(
                anchor="w"
            )

    def set_settings(self, expanded):
        self.settings_expanded = expanded
        self.layout_body()
        if expanded:
            self.hint.pack(fill="x", before=self.run_bar, pady=(2, 4))
        else:
            self.hint.pack_forget()
        self.settings_button.config(text="收合設定" if expanded else "展開設定")

    def close_drawer(self):
        picker = getattr(self, "path_picker", None)
        if picker is not None and picker.winfo_exists():
            picker.destroy()
        if self.drawer is not None:
            self.drawer.destroy()
            self.drawer = None

    def open_drawer(self, title, *, welcome=False):
        self.close_drawer()
        drawer = self.drawer = tk.Frame(
            self.main_area if welcome else self.result_body, bg=WHITE, padx=10, pady=6
        )
        drawer.place(x=0, y=0, relwidth=1, relheight=1)
        drawer.lift()
        top = tk.Frame(drawer, bg=WHITE)
        top.pack(fill="x")
        label(top, title, 13, bg=WHITE, bold=True).pack(side="left")
        if not welcome:
            button(top, "返回報告", self.close_drawer).pack(side="right")
        inner = tk.Frame(drawer, bg=WHITE)
        inner.pack(fill="both", expand=True)
        return inner

    def clear_panels(self):
        for pane in (self.skill_page, self.priority_window, self.tree_page, self.compare_page):
            if pane is not None:
                pane.destroy()
        self.skill_page = self.priority_window = self.tree_page = self.compare_page = None
        self.text_body.pack(fill="both", expand=True)

    def show_data(self):
        self.close_drawer()
        for pane in (self.skill_page, self.priority_window, self.tree_page, self.compare_page):
            if pane is not None:
                pane.pack_forget()
        self.text_body.pack(fill="both", expand=True)
        self.equipment_row.pack_forget()
        if self.action.command == "pob audit":
            self.follow_btn.pack_forget()
        if self.last_data is None:
            self.write([("body", "正在讀取角色資料…" if self.process else "請先執行分析。")])
            return
        if self.raw.get():
            self.write([("json", json.dumps(self.last_data, ensure_ascii=False, indent=2))])
        elif "error" in self.last_data:
            self.write(
                [
                    ("error", str(self.last_data["error"])),
                    ("body", self.last_data.get("hint") or ""),
                ]
            )
        elif (
            self.action.command == "pob audit"
            and self.report_view.get() in ("主力输出", "實際替換")
            and self.last_data.get("skill_analysis")
        ):
            from poe2brain.desktop_skill_view import SkillAnalysisPage

            self.text_body.pack_forget()
            if self.skill_page is None:
                self.skill_page = SkillAnalysisPage(
                    self.result_body, self.last_data["skill_analysis"], None
                )
            self.skill_page.pack(fill="both", expand=True)
            if self.report_view.get() == "實際替換":
                self.skill_page._switch_tab("compare")
        elif self.action.command == "pob audit" and self.report_view.get() == "提升排序":
            from poe2brain.desktop_guidance import PriorityWindow

            self.text_body.pack_forget()
            if self.priority_window is None:
                self.priority_window = PriorityWindow(self.result_body, self.last_data)
            self.priority_window.pack(fill="both", expand=True)
        elif self.action.command == "pob audit" and self.report_view.get() == "当前装备提升":
            self.show_equipped()
        elif self.action.command == "pob compare" and self.last_data.get("comparison_sides"):
            from poe2brain.desktop_compare_view import BuildComparison

            if self.compare_page is None:
                self.compare_page = BuildComparison(self.result_body, self.last_data)
            self.text_body.pack_forget()
            self.compare_page.pack(fill="both", expand=True)
        elif self.report_view.get() == "天賦樹" or (
            self.action.command == "pob compare" and "trees" in self.last_data
        ):
            from poe2brain.desktop_tree import TreeComparison, active_tree

            try:
                if self.tree_page is None:
                    original = None
                    if self.action.command == "pob compare":
                        current, reference = self.last_data["trees"]
                        names = self.last_data.get("tree_captions") or (
                            self.last_data["slot_a"],
                            self.last_data["slot_b"],
                        )
                        args = (
                            current,
                            names[0],
                            reference,
                            names[1],
                        )
                        original = sections(
                            "pob compare",
                            {
                                k: v
                                for k, v in self.last_data.items()
                                if k not in ("trees", "tree_captions")
                            },
                        )
                    else:
                        code = (self.last_data.get("skill_analysis") or {}).get(
                            "code"
                        ) or self.last_data.get("equipment_build_code")
                        args = active_tree(code) if code else None, self.last_data.get("name", "")
                    self.tree_page = TreeComparison(
                        self.result_body,
                        *args,
                        original=original,
                        on_compare=self.compare_character_tree if original is None else None,
                    )
                self.text_body.pack_forget()
                self.tree_page.pack(fill="both", expand=True)
            except (ValueError, OSError, ET.ParseError) as exc:
                self.write([("error", str(exc))])
        else:
            self.write(sections(self.action.command, self.last_data, self.report_view.get()))

    def show_equipped(self):
        report = self.last_data
        items = report.get("items") or []
        if not items:
            self.write([("body", "尚無此角色的裝備資料，請先分析角色。")])
            return
        changed = self.equipment_report is not report
        if changed:
            self.equipment_report = report
            self.equipment_plans = {}
            self.equipment_box.config(values=[equipped_label(i) for i in items])
            self.equipment_box.current(
                next((n for n, i in enumerate(items) if i["slot"] == self.equipment_slot), 0)
            )
        self.equipment_row.pack(fill="x", before=self.report_divider)
        item = items[self.equipment_box.current()]
        slot = item["slot"]
        if changed or self.equipment_slot != slot:
            self.equipment_slot = slot
        suggestions = report.get("suggestions") or {}
        if not report.get("equipment_build_code"):
            self.write([("body", "请重新分析角色。这份报告缺少换装试算所需的存档。")])
            return
        if slot in self.equipment_plans:
            result = self.equipment_plans[slot]
            if "error" in result:
                self.write([("error", result["error"])])
            else:
                self.write(equipped_sections(item, result, suggestions.get("affix_names", {})))
            return
        self.write([("body", f"正在核对{equipped_label(item)}的词池、材料和可行步骤…")])
        if self.equipment_job:
            return
        ranking = next((r for r in suggestions.get("affixes", []) if r["slot"] == slot), {})
        job = self.equipment_job = Future()

        def calculate():
            try:
                from poe2brain.crafting.equipped import equipped_plan

                job.set_result(
                    equipped_plan(
                        item, ranking, report.get("equipment_build_code"), materials_only=True
                    )
                )
            except Exception as exc:
                job.set_result({"error": f"無法計算這件裝備的製作路線。{exc}"})

        def finish():
            if not job.done():
                self.after(150, finish)
                return
            self.equipment_job = None
            if self.equipment_report is report:
                self.equipment_plans[slot] = job.result()
            if (
                self.action.command == "pob audit"
                and self.report_view.get() == "当前装备提升"
                and self.drawer is None
            ):
                self.show_data()

        threading.Thread(target=calculate, daemon=True).start()
        self.after(150, finish)

    def set_priority_report(self, report):
        if self.priority_window and self.priority_window.winfo_exists():
            self.priority_window.set_report(report)

    def handle_initial_upgrade(self, action, objective):
        _ = objective
        if action == "cancel":
            self.cancel()
            if self.craft_form:
                if self.last_audit_code:
                    self.craft_form.set_upgrade_state("ready", self.last_audit_name)
                else:
                    self.craft_form.set_upgrade_state("missing", "請先載入 PoB 角色")
            return
        self.run(upgrade=True)

    def single_craft(self):
        from poe2brain.desktop_guidance import BudgetCraftWindow

        if self.last_data and self.equipment_box.current() >= 0:
            item = self.last_data["items"][self.equipment_box.current()]
            BudgetCraftWindow(self.open_drawer("單項試作"), self.last_data, item).pack(
                fill="both", expand=True
            )

    def open_follow(self):
        from poe2brain.desktop_guidance import FollowWindow

        if self.last_data and self.last_data.get("initial_upgrade"):
            follow = self.last_data.get("follow")
            labels = self.last_data.get("targets") or []
            if follow:
                FollowWindow(
                    self.open_drawer("製作跟做"),
                    "PoB 升級建議",
                    {"升級路線": {**follow, "labels": labels}},
                ).pack(fill="both", expand=True)
            else:
                self.status.config(text="此結果尚無可跟做的製作路線。")
            return

        if self.craft_form:
            try:
                payload = self.craft_form.payload()
                labels = [
                    f.value.get() for f in self.craft_form.fields["target"] if f.value.get().strip()
                ]
                if not labels:
                    raise ValueError("請先選擇目標詞綴。")
            except ValueError as exc:
                self.status.config(text=str(exc))
                return
            FollowWindow(
                self.open_drawer("製作跟做"),
                "自選基底與目標",
                {"自選路線": {**payload, "labels": labels}},
            ).pack(fill="both", expand=True)
        elif self.last_data is self.equipment_report:
            result = self.equipment_plans.get(self.equipment_slot, {})
            plans = result.get("plans", [])
            levels = ("简单", "中等", "复杂")
            sessions = {
                levels[p["level"] - 1]: {**p["follow"], "labels": p["targets"]}
                for p in plans
                if p.get("follow")
            }
            if alt := result.get("alternative"):
                sessions["提高成品收益"] = {**alt["follow"], "labels": alt["targets"]}
            if sessions:
                FollowWindow(self.open_drawer("製作跟做"), self.equipment_box.get(), sessions).pack(
                    fill="both", expand=True
                )
            else:
                self.status.config(text="此部位尚無可跟做的製作路線。")

    def run(self, *, refresh=False, import_for_edit=False, upgrade=False):
        if self.process:
            return
        try:
            values = [read() for read in self.inputs]
            self.initial_upgrade_active = False
            if refresh and self.craft_form:
                args = {"refresh_craft": True}
            elif self.craft_form and upgrade:
                if not self.last_audit_code:
                    raise ValueError("請先載入 PoB 角色，再執行升級模擬。")
                payload = self.craft_form.payload(initial_only=True)
                payload["mode"] = "initial_upgrade"
                payload["code"] = self.last_audit_code
                payload["objective"] = self.craft_form.objective_code()
                args = {"craft": payload}
                self.initial_upgrade_active = True
                self.craft_form.set_upgrade_state("running")
            elif self.craft_form:
                args = {"craft": self.craft_form.payload()}
            else:
                if self.action.command == "pob compare":
                    comparison_sources(values, self.comparison_report)
                args = self.action.arguments(values)
            if import_for_edit:
                args = {"import_character_source": values[0].strip()}
            elif self.action.command == "pob compare":
                args = {"compare_slots": values}
                if self.comparison_report and self.comparison_report["label"] in values:
                    args["report"] = self.comparison_report
            elif self.action.command == "pob load":
                args = {"inspect_slot": values[1].strip(), "source": values[0].strip()}
            elif self.action.command == "pob stats":
                args = {"inspect_slot": values[0].strip()}
            elif self.action.command == "pob audit":
                source = values[0].strip()
                path = source_path(source)
                if path and (path.is_dir() or path.suffix.lower() == ".exe"):
                    self.pick_character_dir(path)
                    return
                args = {"character_source": source}
                self.submitted_audit_source = source
                if path and path.is_file():
                    snapshot = read_character_save(path)
                    args["snapshot"] = snapshot
        except (ValueError, OSError) as exc:
            self.status.config(text=str(exc))
            return
        python = Path(sys.executable).with_name("python.exe") if os.name == "nt" else sys.executable
        try:
            proc = subprocess.Popen(
                [str(python), "-m", "poe2brain.desktop", "--worker"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**os.environ, "PYTHONUTF8": "1"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            if self.action.command == "pob audit" and self.last_complete_audit is not None:
                self.status.config(text=f"無法開始更新：{exc}")
            else:
                self.write([("error", str(exc))])
            return
        self.process = proc
        self.slot_tabs.pack_forget()
        self.close_drawer()
        self.clear_panels()
        if self.craft_form:
            self.craft_form.lock(True)
        self.example_btn.config(state="disabled")
        self.sync_craft_btn.config(state="disabled")
        self.go.config(state="disabled")
        self.selector.config(state="disabled")
        for control in self.character_controls:
            control.config(state="disabled")
        for group, btn in self.nav.items():
            can_switch = group in ("資料工具", self.group) or self.action.command == "pob audit"
            btn.config(state="normal" if can_switch else "disabled")
        self.cancel_btn.pack(side="right")
        self.cancel_requested = False
        self.status.config(
            text="正在匯入角色…"
            if import_for_edit
            else "正在更新製作資料…"
            if refresh
            else "模擬計算中..."
            if self.initial_upgrade_active
            else "正在更新…"
            if self.action.command == "pob audit"
            else "執行中…"
        )
        if self.action.command == "pob audit":
            self.set_priority_report(None)
            self.follow_btn.pack_forget()
            if self.last_complete_audit is None:
                self.last_data = None
                self.write([])
        else:
            self.last_data = None
            self.write([])

        def collect():
            try:
                timeout = 600 if refresh or "character_source" in args else 180
                out, err = proc.communicate(json.dumps(args), timeout=timeout)
                try:
                    data = json.loads(out)
                except ValueError:
                    data = {"error": (err or out).strip() or "作業已停止。"}
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                data = {"error": "作業逾時，請檢查網路連線或輸入內容後再試一次。"}
            except OSError as exc:
                data = {"error": str(exc)}
            self.jobs.put(data)

        threading.Thread(target=collect, daemon=True).start()
        self.after(75, self.finish)

    def finish(self):
        try:
            result = self.jobs.get_nowait()
        except queue.Empty:
            self.after(75, self.finish)
            return
        self.process = None
        was_cancelled = self.cancel_requested
        self.cancel_requested = False
        if self.craft_form:
            self.craft_form.lock(False)
        self.example_btn.config(state="normal")
        self.sync_craft_btn.config(state="normal")
        self.cancel_btn.pack_forget()
        self.go.config(state="normal")
        self.selector.config(state="readonly")
        for control in self.character_controls:
            control.config(state="normal")
        for btn in self.nav.values():
            btn.config(state="normal")
        if self.pending_group:
            group, self.pending_group = self.pending_group, None
            self.select_group(group)
            return
        open_import = self.open_after_analysis
        self.open_after_analysis = False
        if "editable_xml" in result:
            try:
                imported = save_import_for_editing(result.pop("editable_xml"))
            except (OSError, ValueError, ET.ParseError) as exc:
                result = {"error": str(exc)}
            else:
                self.select_action([str(imported)])
                self.open_pob()
                return
        if self.initial_upgrade_active and self.craft_form:
            if "error" in result:
                self.craft_form.set_upgrade_state("failed", result.get("error", "未知原因"))
            elif self.last_audit_code:
                self.craft_form.set_upgrade_state("ready", self.last_audit_name)
            else:
                self.craft_form.set_upgrade_state("missing", "請先載入 PoB 角色")
        self.initial_upgrade_active = False

        if "craft_sync" in result:
            self.last_data = result
            from poe2brain.crafting.workshop import translations

            report = self.last_data["craft_sync"]
            from poe2brain.knowledge.tw_affixes import invalidate_affix_cache

            translations.cache_clear()
            invalidate_affix_cache()
            self.select_action()
            self.status.config(text="製作資料已更新")
            self.write(
                [
                    ("heading", "製作資料已更新"),
                    (
                        "body",
                        f"編年史詞綴分類 {report['mod_groups']} 組，"
                        f"通貨效果 {report['effects']} 項。"
                        f"其中 {report['card_endpoints']} 項來自卡片資料。",
                    ),
                    ("body", "互斥组版本  " + (report["version"] or "本机版本库")),
                    (
                        "body",
                        f"{len(report['unavailable'])} 个条目本次未匹配。可继续使用已有资料。",
                    ),
                ]
            )
            return

        if self.action.command == "pob audit":
            if was_cancelled:
                result = {"error": "已取消更新"}
            problem = result.get("error") or result.get("calculation_error")
            if problem and self.last_complete_audit is not None:
                self.last_data = self.last_complete_audit
                message = "已取消更新" if was_cancelled else f"更新未完成：{problem}"
                self.status.config(text=f"{message} · 顯示上次報告")
                self._refresh_audit_title()
                self.show_data()
                return

            self.last_data = result
            self.set_priority_report(result)
            if not problem:
                self.last_complete_audit = result
                self.last_audit_code = result.get("equipment_build_code", "")
                self.last_audit_name = result.get("name", "")
                self.status.config(text="已更新")
                if self.last_data.get("file"):
                    path = Path(self.last_data["file"])
                    audit = self.last_data.get("audit") or {}
                    current = audit.get("sustainable_pinnacle_stats")
                    if current:
                        self.compare_save(path, current)
                    root = Path(self.character_directory) if self.character_directory else None
                    if not root or not path.is_relative_to(root):
                        self.character_directory = str(path.parent)
                    self.character_prefs = {
                        "directory": self.character_directory,
                        "file": str(path),
                    }
                    try:
                        remember_character(self.character_directory, path)
                    except OSError as exc:
                        self.status.config(text=f"無法儲存這次的選擇：{exc}")
                try:
                    self.audit_snapshot = save_character_report(
                        self.last_data,
                        self.submitted_audit_source or self.last_data.get("file") or "",
                    )
                except (OSError, ValueError) as exc:
                    self.status.config(text=f"已完成（未能寫入本機快照：{exc}）")
                    self.audit_snapshot = {
                        "version": 1,
                        "updated_at": "",
                        "source": self.submitted_audit_source or self.last_data.get("file") or "",
                        "report": self.last_data,
                    }
                self._refresh_audit_title()
            else:
                self.status.config(text="已取消更新" if was_cancelled else "更新未完成")
                self._refresh_audit_title()
        else:
            self.last_data = result
            self.status.config(text="執行失敗" if "error" in self.last_data else "已完成")

        if self.action.command in ("pob load", "pob stats") and "snapshot_path" in result:
            slot = Path(result["snapshot_path"]).stem
            if self.action.command == "pob load":
                self.last_imported_slot = slot
                self.drafts["pob stats"] = [slot]
                self.drafts["pob compare"] = comparison_pair(
                    saved_slots(),
                    self.character_prefs.get("file", ""),
                    slot,
                    self.drafts.get("pob compare", ()),
                )
            self.report_view.set("總覽")
            self.slot_tabs.pack(fill="x", before=self.report_divider)
        self.show_data()
        if self.action.command == "pob audit" and self.last_data.get("skill_analysis"):
            self.set_settings(False)
        if open_import and "error" not in self.last_data:
            self.open_pob()

    def compare_save(self, path, current):
        revision = self.last_data["revision"]
        last = self.analysis_history.get(path)
        previous = None
        if last:
            previous = last[2] if last[0] == revision else last[1]
        if previous:
            self.last_data["previous_stats"] = previous
        self.analysis_history[path] = revision, current, previous

    def cancel(self):
        if self.process and self.process.poll() is None:
            self.cancel_requested = True
            self.process.terminate()

    def _craft_window_size(self):
        width, height = self.normal_size
        return {"width": width, "height": height, "zoomed": self.state() == "zoomed"}

    def remember_craft_layout(self, _event=None):
        self.craft_layout["window"] = self._craft_window_size()
        try:
            save_craft_layout(self.craft_layout)
        except OSError as exc:
            self.layout_needs_save = True
            self.status.config(text=f"無法儲存版面設定：{exc}")
        else:
            self.layout_needs_save = False

    def close(self):
        if self.layout_needs_save:
            self.remember_craft_layout()
        elif self.craft_form and self.state() in ("normal", "zoomed"):
            previous = self.craft_layout.get("window")
            if previous and previous != self._craft_window_size():
                latest = load_craft_layout()
                if latest.get("window") == previous:
                    self.craft_layout = latest
                    self.remember_craft_layout()
        if self.toolbox is not None:
            self.toolbox.flush()
        self.cancel()
        self.destroy()

    def _open_startup_guide_if_needed(self):
        if load_skip_workshop_guide():
            return
        self.guide()

    def _dismiss_guide_once(self):
        self.guide_status_var.set("")
        self.close_drawer()

    def _skip_guide_on_startup(self):
        try:
            save_skip_workshop_guide()
        except OSError:
            self.guide_status_var.set("無法儲存設定，請確認本機資料夾可寫入。")
            return
        self.guide_status_var.set("")
        self.close_drawer()

    def _guide_return(self, event=None):
        self._dismiss_guide_once()
        return "break"

    def guide(self):
        if self.toolbox is not None and self.toolbox.winfo_manager():
            self.select_group(self.group)
        guide = self.open_drawer("工坊指南", welcome=True)
        footer = tk.Frame(guide, bg=WHITE)
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        body = tk.Frame(guide, bg=WHITE)
        body.pack(fill="both", expand=True)
        area = tk.Text(
            body, wrap="char", font=(FONT, 11), bg=WHITE, fg=INK, padx=16, pady=12,
            spacing2=3, spacing3=5, bd=0, highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(body, command=area.yview)
        scrollbar.pack(side="right", fill="y")
        area.config(yscrollcommand=scrollbar.set)
        area.pack(side="left", fill="both", expand=True)
        path = REPO_ROOT / "docs" / "zh" / "WORKSHOP_GUIDE.txt"
        try:
            content = path.read_text(encoding="utf-8")
            area.insert("1.0", content)
            area.tag_configure("heading", font=(FONT, 12, "bold"), foreground=GOLD)
            for line, content_line in enumerate(content.splitlines(), 1):
                if "、" in content_line[:3] or content_line == "常見問題":
                    area.tag_add("heading", f"{line}.0", f"{line}.end")
        except OSError:
            area.insert("1.0", ATTRIBUTION)
        area.config(state="disabled")
        status = tk.Label(
            footer,
            textvariable=self.guide_status_var,
            fg="#b24c4c",
            bg=WHITE,
            anchor="w",
            font=(FONT, 9),
        )
        status.pack(side="left", fill="x", expand=True)
        button(footer, "下次開啟時跳過說明", self._skip_guide_on_startup).pack(side="right")
        button(footer, "進入工坊", self._dismiss_guide_once, primary=True).pack(
            side="right", padx=(0, 8)
        )
        guide.bind("<Return>", self._guide_return)
        guide.bind("<KP_Enter>", self._guide_return)
        area.bind("<Return>", self._guide_return)
        area.bind("<KP_Enter>", self._guide_return)
        area.focus_set()


def main():
    activate_desktop_rules()
    if sys.argv[1:] == ["--worker"]:
        args = json.load(sys.stdin)
        if isinstance(args, dict) and "web_task" in args:
            from poe2brain.desktop_web_data import run_task

            try:
                result = run_task(args["web_task"], args["params"])
                print(json.dumps(result, allow_nan=False))
            except Exception as exc:
                print(json.dumps({"error": str(exc)}))
            return
        if isinstance(args, dict) and ("compare_slots" in args or "inspect_slot" in args):
            from poe2brain.desktop_slots import compare_builds, inspect_slot

            try:
                if "compare_slots" in args:
                    result = compare_builds(args["compare_slots"], args.get("report"))
                else:
                    result = inspect_slot(args["inspect_slot"], args.get("source"))
            except Exception as exc:
                result = {"error": str(exc)}
            print(json.dumps(result))
            return
        if isinstance(args, dict) and args.get("refresh_craft"):
            from poe2brain.knowledge.crafting_sources import sync

            try:
                print(json.dumps({"craft_sync": sync()}))
            except Exception as exc:
                print(json.dumps({"error": str(exc)}))
            return
        if isinstance(args, dict) and "craft" in args:
            from poe2brain.crafting.workshop import calculate

            try:
                result = calculate(args["craft"])
            except Exception as exc:
                result = {"error": str(exc)}
            print(json.dumps(result))
            return
        if isinstance(args, dict) and "import_character_source" in args:
            from poe2brain.desktop_character import import_character_xml

            try:
                report = {"editable_xml": import_character_xml(args["import_character_source"])}
            except Exception as exc:
                report = {"error": str(exc), "hint": "請檢查 PoB2 分享碼或角色連結是否完整。"}
            print(json.dumps(report))
            return
        if isinstance(args, dict) and "character_source" in args:
            from poe2brain.desktop_character import analyse_character

            try:
                report = analyse_character(args["character_source"], snapshot=args.get("snapshot"))
            except Exception as exc:
                report = {"error": str(exc), "hint": "請選擇有效的 PoB2 角色存檔或分享碼。"}
            print(json.dumps(report))
            return
        from poe2brain.cli import main as cli_main

        sys.argv = ["poe2", *args]
        cli_main()
        return
    if os.name == "nt" and "--tk" not in sys.argv:
        try:
            from poe2brain.desktop_web import run_desktop

            run_desktop("craft" if "--craft" in sys.argv else "dashboard")
            return
        except (ImportError, RuntimeError, OSError) as exc:
            messagebox.showinfo("流放工坊", f"將使用傳統介面。\n{exc}")
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    try:
        Workshop(
            open_character="--character" in sys.argv,
            open_crafting="--craft" in sys.argv,
        ).mainloop()
    except tk.TclError as exc:
        messagebox.showerror("流放工坊", str(exc))


if __name__ == "__main__":
    main()
