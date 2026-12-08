# SPDX-License-Identifier: GPL-3.0-only
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from concurrent.futures import CancelledError
from queue import Empty, Queue
from tkinter import ttk

from poe2brain.desktop_skill_data import skill_detail


class SkillAnalysisPage(tk.Frame):
    BG = "#11161c"
    BG_PANEL = "#151d26"
    BG_PANEL_ALT = "#1a2430"
    FG = "#d8dee9"
    FG_SUB = "#9fb0c0"
    ACCENT = "#d79b3b"
    DIV = "#2a3544"
    ERR = "#e06c75"
    OK = "#7ec699"

    def __init__(self, parent, analysis, close_page):
        super().__init__(parent, bg=self.BG)
        self.analysis = analysis or {}
        self.close_page = close_page

        self.code = self.analysis.get("code", "")
        self.identity = self.analysis.get("identity", "")
        self.groups = list(self.analysis.get("groups", []))
        self.main_group_id = self.analysis.get("main")

        self._group_by_id = {g.get("id"): g for g in self.groups}
        self._cache = {}
        self._active_group_id = None
        self._active_token = 0
        self._last_rendered_group_id = None

        self._worker_cond = threading.Condition()
        self._worker_stop = False
        self._worker_requested = None
        self._result_queue = Queue()
        self._poll_after_id = None
        self._layout_after_id = None

        self._is_narrow = False
        self._group_option_to_id = {}

        self._source_rows = []
        self._type_var = tk.StringVar(value="全部")
        self._source_var = tk.StringVar(value="全部")
        self._selected_source_original = tk.StringVar(value="未返回獨立輸出")

        self._build_fonts()
        self._init_ttk_style()
        self._build_ui()
        self._bind_events()

        self._worker_thread = threading.Thread(
            target=self._worker_loop, name="SkillDetailWorker", daemon=True
        )
        self._worker_thread.start()
        self._start_polling()

        default_group_id = self._pick_default_group_id()
        if default_group_id is not None:
            self.select_group_by_id(default_group_id)
        elif self.groups:
            self.select_group_by_id(self.groups[0].get("id"))
        else:
            self._set_status("沒有可用的技能群組", self.ERR)

    def _build_fonts(self):
        self.font_title = tkfont.Font(family="Microsoft JhengHei UI", size=14, weight="bold")
        self.font_heading = tkfont.Font(family="Microsoft JhengHei UI", size=11, weight="bold")
        self.font_body = tkfont.Font(family="Microsoft JhengHei UI", size=10)
        self.font_small = tkfont.Font(family="Microsoft JhengHei UI", size=9)
        self.font_mono = tkfont.Font(family="Consolas", size=10)
        self.font_dps = tkfont.Font(family="Consolas", size=20, weight="bold")

    def _init_ttk_style(self):
        style = ttk.Style(self)
        style.configure(
            "Dark.Treeview",
            background=self.BG_PANEL,
            fieldbackground=self.BG_PANEL,
            foreground=self.FG,
            bordercolor=self.DIV,
            borderwidth=1,
            rowheight=max(25, self.font_body.metrics("linespace") + 3),
            font=self.font_body,
        )
        for orientation in ("Horizontal", "Vertical"):
            style.configure(
                f"Dark.{orientation}.TScrollbar",
                background=self.DIV,
                troughcolor=self.BG_PANEL,
                arrowcolor=self.FG_SUB,
                bordercolor=self.BG_PANEL,
                lightcolor=self.DIV,
                darkcolor=self.DIV,
            )
        style.map(
            "Dark.Treeview",
            background=[("selected", "#2e4158")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "Dark.Treeview.Heading",
            background=self.BG_PANEL_ALT,
            foreground=self.FG_SUB,
            bordercolor=self.DIV,
            relief="flat",
            font=self.font_small,
        )
        style.configure(
            "Dark.TCombobox",
            fieldbackground=self.BG_PANEL,
            background=self.BG_PANEL_ALT,
            foreground=self.FG,
            arrowcolor=self.FG_SUB,
            bordercolor=self.DIV,
            lightcolor=self.DIV,
            darkcolor=self.DIV,
        )

    def _build_ui(self):
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        body = tk.Frame(self, bg=self.BG)
        body.grid(row=0, column=0, sticky="nsew", padx=14, pady=(10, 12))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)

        self.left_frame = tk.Frame(
            body,
            bg=self.BG_PANEL,
            width=max(292, self.font_body.measure("恐喙鳥坐騎 · 12 組  99,999,999") + 56),
        )
        self.left_frame.grid(row=0, column=0, sticky="nsw", padx=(0, 10))
        self.left_frame.grid_propagate(False)
        self.left_frame.rowconfigure(1, weight=1)
        self.left_frame.columnconfigure(0, weight=1)

        left_title = tk.Label(
            self.left_frame, text="技能群組", bg=self.BG_PANEL, fg=self.FG_SUB, font=self.font_small
        )
        left_title.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 6))

        self.group_tree = ttk.Treeview(
            self.left_frame,
            columns=("name", "dps"),
            show="headings",
            style="Dark.Treeview",
            selectmode="browse",
        )
        self.group_tree.heading("name", text="名稱")
        self.group_tree.heading("dps", text="每秒傷害")
        self.group_tree.column("name", width=145, minwidth=75, anchor="w", stretch=False)
        self.group_tree.column(
            "dps",
            width=max(90, self.font_body.measure("99,999,999") + 12),
            anchor="e",
            stretch=False,
        )

        grp_scroll = ttk.Scrollbar(
            self.left_frame,
            orient="vertical",
            style="Dark.Vertical.TScrollbar",
            command=self.group_tree.yview,
        )
        self.group_tree.configure(yscrollcommand=grp_scroll.set)
        self.group_tree.grid(row=1, column=0, sticky="nsew", padx=(8, 0), pady=(0, 8))
        grp_scroll.grid(row=1, column=1, sticky="ns", padx=(0, 8), pady=(0, 8))

        self.right_frame = tk.Frame(body, bg=self.BG)
        self.right_frame.grid(row=0, column=1, sticky="nsew")
        self.right_frame.rowconfigure(4, weight=1)
        self.right_frame.columnconfigure(0, weight=1)

        self.top_selector_frame = tk.Frame(self.right_frame, bg=self.BG)
        self.top_selector_frame.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.top_selector_frame.columnconfigure(1, weight=1)

        sel_label = tk.Label(
            self.top_selector_frame,
            text="技能群組：",
            bg=self.BG,
            fg=self.FG_SUB,
            font=self.font_small,
        )
        sel_label.grid(row=0, column=0, sticky="w")
        self.group_combo = ttk.Combobox(
            self.top_selector_frame,
            textvariable=tk.StringVar(value=""),
            state="readonly",
            style="Dark.TCombobox",
            font=self.font_body,
        )
        self.group_combo.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        self.status_label = tk.Label(
            self.top_selector_frame, text="", bg=self.BG, fg=self.FG_SUB, font=self.font_small
        )
        self.status_label.grid(row=0, column=2, sticky="e", padx=(8, 0))

        info = tk.Frame(
            self.right_frame,
            bg=self.BG_PANEL_ALT,
            bd=0,
            highlightthickness=1,
            highlightbackground=self.DIV,
        )
        info.grid(row=1, column=0, sticky="ew")
        info.columnconfigure(1, weight=1)

        self.identity_label = tk.Label(
            info, text="", bg=self.BG_PANEL_ALT, fg=self.FG_SUB, font=self.font_small
        )
        self.identity_label.grid(row=0, column=0, sticky="w", padx=10, pady=(8, 2))

        self.group_name_label = tk.Label(
            info, text="", bg=self.BG_PANEL_ALT, fg=self.FG, font=self.font_heading
        )
        self.group_name_label.grid(row=1, column=0, sticky="w", padx=10, pady=(0, 4))

        self.dps_label = tk.Label(
            info, text="—", bg=self.BG_PANEL_ALT, fg=self.ACCENT, font=self.font_dps
        )
        self.dps_label.grid(row=0, column=1, rowspan=2, sticky="e", padx=12, pady=8)

        self.gems_label = tk.Label(
            info,
            text="",
            bg=self.BG_PANEL_ALT,
            fg=self.FG_SUB,
            font=self.font_small,
            justify="left",
            wraplength=560,
        )
        self.gems_label.grid(row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 8))

        self.metrics_frame = tk.Frame(self.right_frame, bg=self.BG)
        self.metrics_frame.grid(row=2, column=0, sticky="ew", pady=(8, 6))
        self.metrics_frame.columnconfigure(0, weight=1)

        tabbar = tk.Frame(self.right_frame, bg=self.BG)
        tabbar.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        for i in range(3):
            tabbar.columnconfigure(i, weight=1)

        self.tab_buttons = {}
        for i, (key, text) in enumerate(
            (
                ("calc", "傷害計算"),
                ("source", "詞綴來源"),
                ("compare", "提升對比"),
            )
        ):
            btn = tk.Button(
                tabbar,
                text=text,
                bd=0,
                relief="flat",
                bg=self.BG_PANEL,
                fg=self.FG_SUB,
                activebackground="#2a3544",
                activeforeground="#ffffff",
                font=self.font_body,
                padx=8,
                pady=7,
                command=lambda k=key: self._switch_tab(k),
                cursor="hand2",
            )
            btn.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))
            self.tab_buttons[key] = btn

        self.tab_container = tk.Frame(self.right_frame, bg=self.BG)
        self.tab_container.grid(row=4, column=0, sticky="nsew")
        self.tab_container.rowconfigure(0, weight=1)
        self.tab_container.columnconfigure(0, weight=1)

        self.calc_tab = self._build_calc_tab(self.tab_container)
        self.source_tab = self._build_source_tab(self.tab_container)
        self.compare_tab = self._build_compare_tab(self.tab_container)

        self.notes_label = tk.Label(
            self.right_frame,
            text="",
            bg=self.BG,
            fg=self.FG_SUB,
            font=self.font_small,
            justify="left",
            wraplength=620,
        )
        self.notes_label.grid(row=5, column=0, sticky="ew", pady=(6, 0))

        self._populate_group_list()
        self._switch_tab("source")
        self._update_layout_mode(force=True)

    def _build_calc_tab(self, parent):
        f = tk.Frame(parent, bg=self.BG)
        f.rowconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)
        f.columnconfigure(0, weight=1)
        f.columnconfigure(1, weight=1)

        self.eq_tree = self._create_pair_table(f, "命中與持續傷害", row=0, col=0)
        self.factor_tree = self._create_pair_table(f, "傷害乘區", row=1, col=0, colspan=2)
        self.element_tree = self._create_pair_table(f, "各類型平均命中", row=0, col=1)
        return f

    def _build_source_tab(self, parent):
        f = tk.Frame(parent, bg=self.BG)
        f.rowconfigure(1, weight=1)
        f.columnconfigure(0, weight=1)

        filters = tk.Frame(f, bg=self.BG)
        filters.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        filters.columnconfigure(0, weight=1)

        tk.Label(
            filters,
            text="詞綴類型",
            bg=self.BG,
            fg=self.FG_SUB,
            font=self.font_small,
        ).grid(row=0, column=0, sticky="w")

        self.type_filter_frame = tk.Frame(filters, bg=self.BG)
        self.type_filter_frame.grid(row=1, column=0, sticky="ew", pady=(2, 4))

        tk.Label(
            filters,
            text="加成來源",
            bg=self.BG,
            fg=self.FG_SUB,
            font=self.font_small,
        ).grid(row=2, column=0, sticky="w")

        self.category_filter_frame = tk.Frame(filters, bg=self.BG)
        self.category_filter_frame.grid(row=3, column=0, sticky="ew", pady=(2, 2))

        self.source_status_label = tk.Label(
            filters,
            text="",
            bg=self.BG,
            fg=self.FG_SUB,
            font=self.font_small,
        )
        self.source_status_label.grid(row=4, column=0, sticky="w", pady=(2, 0))

        table_wrap = tk.Frame(
            f,
            bg=self.BG_PANEL,
            highlightthickness=1,
            highlightbackground=self.DIV,
        )
        table_wrap.grid(row=1, column=0, sticky="nsew")
        table_wrap.rowconfigure(0, weight=1)
        table_wrap.columnconfigure(0, weight=1)

        self.source_tree = ttk.Treeview(
            table_wrap,
            columns=("attr", "value"),
            show="tree headings",
            style="Dark.Treeview",
            selectmode="browse",
        )
        self.source_tree.heading("#0", text="來源")
        self.source_tree.heading("attr", text="適用屬性")
        self.source_tree.heading("value", text="數值")
        self.source_tree.column("#0", width=250, minwidth=170, anchor="w", stretch=True)
        self.source_tree.column("attr", width=260, minwidth=180, anchor="w", stretch=True)
        self.source_tree.column("value", width=130, minwidth=90, anchor="e", stretch=False)

        ysb = ttk.Scrollbar(
            table_wrap,
            orient="vertical",
            style="Dark.Vertical.TScrollbar",
            command=self.source_tree.yview,
        )
        xsb = ttk.Scrollbar(
            table_wrap,
            orient="horizontal",
            style="Dark.Horizontal.TScrollbar",
            command=self.source_tree.xview,
        )
        self.source_tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self.source_tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")

        original_wrap = tk.Frame(f, bg=self.BG)
        original_wrap.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        original_wrap.columnconfigure(1, weight=1)

        tk.Label(
            original_wrap,
            text="來源原文",
            bg=self.BG,
            fg=self.FG_SUB,
            font=self.font_small,
        ).grid(row=0, column=0, sticky="w")

        self._selected_source_original.set("")
        self.original_entry = tk.Entry(
            original_wrap,
            textvariable=self._selected_source_original,
            bg=self.BG_PANEL,
            fg=self.FG,
            insertbackground=self.FG,
            relief="flat",
            readonlybackground=self.BG_PANEL,
            font=self.font_body,
        )
        self.original_entry.configure(state="readonly")
        self.original_entry.grid(row=0, column=1, sticky="ew", padx=(6, 0), ipady=4)

        self._source_iid_to_raw = {}
        self._normalized_source_rows = []
        return f

    def _build_compare_tab(self, parent):
        f = tk.Frame(parent, bg=self.BG)
        f.rowconfigure(1, weight=1)
        f.rowconfigure(3, weight=1)
        f.columnconfigure(0, weight=1)

        tk.Label(
            f,
            text="可執行替換 · 各自與目前構築比較",
            bg=self.BG,
            fg=self.FG_SUB,
            font=self.font_small,
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))
        self.up_tree = self._create_upgrade_table(f, row=1)

        tk.Label(f, text="移除項目", bg=self.BG, fg=self.FG_SUB, font=self.font_small).grid(
            row=2, column=0, sticky="w", pady=(8, 4)
        )
        self.rm_tree = self._create_upgrade_table(f, row=3)
        self.change_detail = tk.Label(
            f, bg=self.BG, fg=self.FG, font=self.font_small, anchor="w", justify="left"
        )
        self.change_detail.grid(row=4, column=0, sticky="ew")
        self.route_order = tk.Label(
            f, bg=self.BG, fg=self.FG_SUB, font=self.font_small, anchor="w", justify="left"
        )
        self.route_order.grid(row=5, column=0, sticky="ew", pady=(4, 0))
        self.up_tree.bind("<<TreeviewSelect>>", self._show_change_detail)
        self.rm_tree.bind("<<TreeviewSelect>>", self._show_change_detail)
        return f

    def _show_change_detail(self, event):
        tree = event.widget
        if tree.selection():
            self.change_detail.config(
                text=tree.item(tree.selection()[0], "values")[0],
                wraplength=max(240, self.compare_tab.winfo_width() - 18),
            )

    def _create_pair_table(self, parent, title, row, col, colspan=1):
        wrap = tk.Frame(
            parent, bg=self.BG_PANEL, highlightthickness=1, highlightbackground=self.DIV
        )
        wrap.grid(
            row=row,
            column=col,
            columnspan=colspan,
            sticky="nsew",
            padx=(0 if col == 0 else 6, 0),
            pady=(0, 6),
        )
        wrap.rowconfigure(1, weight=1)
        wrap.columnconfigure(0, weight=1)

        tk.Label(wrap, text=title, bg=self.BG_PANEL_ALT, fg=self.FG_SUB, font=self.font_small).grid(
            row=0, column=0, sticky="ew"
        )
        tree = ttk.Treeview(
            wrap, columns=("label", "value"), show="headings", style="Dark.Treeview"
        )
        tree.heading("label", text="項目")
        tree.heading("value", text="值")
        tree.column("label", width=128, minwidth=76, anchor="w", stretch=False)
        tree.column(
            "value", width=340 if colspan == 2 else 170, minwidth=130, anchor="w", stretch=True
        )
        ysb = ttk.Scrollbar(
            wrap, orient="vertical", style="Dark.Vertical.TScrollbar", command=tree.yview
        )
        xsb = ttk.Scrollbar(
            wrap, orient="horizontal", style="Dark.Horizontal.TScrollbar", command=tree.xview
        )
        tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        tree.grid(row=1, column=0, sticky="nsew")
        ysb.grid(row=1, column=1, sticky="ns")
        xsb.grid(row=2, column=0, sticky="ew")
        return tree

    def _create_upgrade_table(self, parent, row):
        wrap = tk.Frame(
            parent, bg=self.BG_PANEL, highlightthickness=1, highlightbackground=self.DIV
        )
        wrap.grid(row=row, column=0, sticky="nsew")
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)

        tree = ttk.Treeview(
            wrap,
            columns=("title", "before", "after", "delta", "pct"),
            show="headings",
            style="Dark.Treeview",
        )
        tree.heading("title", text="項目")
        tree.heading("before", text="變更前")
        tree.heading("after", text="變更後")
        tree.heading("delta", text="差異")
        tree.heading("pct", text="變動")
        tree.column("pct", width=84, anchor="e", stretch=False)
        tree.column("title", width=230, anchor="w", stretch=True)
        tree.column("before", width=110, anchor="e", stretch=False)
        tree.column("after", width=110, anchor="e", stretch=False)
        tree.column("delta", width=110, anchor="e", stretch=False)

        ysb = ttk.Scrollbar(
            wrap, orient="vertical", style="Dark.Vertical.TScrollbar", command=tree.yview
        )
        xsb = ttk.Scrollbar(
            wrap, orient="horizontal", style="Dark.Horizontal.TScrollbar", command=tree.xview
        )
        tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)

        tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")
        return tree

    def _bind_events(self):
        self.group_tree.bind("<Configure>", self._fit_skill_columns)
        self.group_tree.bind("<<TreeviewSelect>>", self._on_group_tree_select)
        self.group_combo.bind("<<ComboboxSelected>>", self._on_group_combo_select)
        self.source_tree.bind("<<TreeviewSelect>>", self._on_source_select)
        self.bind("<Configure>", self._on_configure)
        self.bind("<Destroy>", self._on_destroy)

    def _fit_skill_columns(self, event):
        damage_width = self.group_tree.column("dps", "width")
        self.group_tree.column("name", width=max(75, event.width - damage_width - 8))

    def _populate_group_list(self):
        for item in self.group_tree.get_children():
            self.group_tree.delete(item)

        options = []
        self._group_option_to_id.clear()

        for g in self.groups:
            gid = g.get("id")
            name = g.get("name") or f"群組 {gid}"
            dps = g.get("dps")
            enabled = g.get("enabled", True)

            dps_text = "—" if dps is None else self._format_number(dps)
            display = name
            if sum(other["name"] == name for other in self.groups) > 1:
                display += f" · {gid} 組"
            if not enabled:
                display += "（停用）"

            iid = self._group_iid(gid)
            self.group_tree.insert("", "end", iid=iid, values=(display, dps_text))
            options_text = f"{display}　每秒傷害 {dps_text}"
            options.append(options_text)
            self._group_option_to_id[options_text] = gid

        self.group_combo["values"] = options

    def _pick_default_group_id(self):
        if self.main_group_id in self._group_by_id:
            return self.main_group_id

        for g in self.groups:
            if g.get("primary"):
                return g.get("id")

        for g in self.groups:
            if g.get("enabled", True):
                return g.get("id")

        if self.groups:
            return self.groups[0].get("id")
        return None

    def select_group_by_id(self, group_id):
        if group_id not in self._group_by_id:
            return False

        iid = self._group_iid(group_id)
        if self.group_tree.exists(iid):
            self.group_tree.selection_set(iid)
            self.group_tree.focus(iid)
            self.group_tree.see(iid)

        for text, gid in self._group_option_to_id.items():
            if gid == group_id:
                self.group_combo.set(text)
                break

        self._activate_group(group_id)
        return True

    def _activate_group(self, group_id):
        if group_id is None or group_id not in self._group_by_id:
            return

        self._active_group_id = group_id
        g = self._group_by_id.get(group_id, {})

        self.identity_label.configure(text=f"角色：{self.identity or '—'}")
        self.group_name_label.configure(text=f"{g.get('name') or '—'} · 第 {group_id} 組")
        dps = g.get("dps")
        self.dps_label.configure(
            text=f"{self._format_number(dps)} / 秒" if dps is not None else "無獨立輸出"
        )

        gems = g.get("gems") or []
        gems_text = "、".join(gems) if gems else "—"
        self.gems_label.configure(text=f"技能寶石：{gems_text}")

        self._request_detail(group_id)

    def _request_detail(self, group_id):
        self._active_token += 1
        token = self._active_token
        self._set_status("載入中…", self.FG_SUB)
        self._clear_detail_views()

        if group_id in self._cache:
            self._render_detail(group_id, self._cache[group_id], token)
            return

        with self._worker_cond:
            self._worker_requested = (group_id, token)
            self._worker_cond.notify()

    def _worker_loop(self):
        while True:
            with self._worker_cond:
                while not self._worker_stop and self._worker_requested is None:
                    self._worker_cond.wait()
                if self._worker_stop:
                    return
                group_id, token = self._worker_requested
                self._worker_requested = None

            data = None
            error_text = None
            for attempt in range(2):
                try:
                    data = skill_detail(
                        self.code,
                        group_id,
                        cancelled=lambda token=token: (
                            self._worker_stop or token != self._active_token
                        ),
                    )
                    error_text = None
                    break
                except CancelledError:
                    break
                except Exception as exc:
                    error_text = str(exc) or "未知錯誤"
                    if attempt == 0:
                        time.sleep(0.12)

            self._result_queue.put(("result", group_id, token, data, error_text))

    def _start_polling(self):
        self._poll_after_id = self.after(80, self._poll_results)

    def _poll_results(self):
        try:
            while True:
                msg = self._result_queue.get_nowait()
                kind = msg[0]
                if kind != "result":
                    continue
                _, group_id, token, data, error_text = msg
                if data is not None:
                    self._cache[group_id] = data
                if token != self._active_token or group_id != self._active_group_id:
                    continue
                if data is None:
                    self._set_status(f"載入失敗，已重試：{error_text}", self.ERR)
                    self._clear_detail_views(show_error=True)
                else:
                    self._render_detail(group_id, data, token)
        except Empty:
            pass
        finally:
            if self.winfo_exists():
                self._poll_after_id = self.after(80, self._poll_results)

    def _render_detail(self, group_id, detail, token):
        if token != self._active_token or group_id != self._active_group_id:
            return
        self._last_rendered_group_id = group_id
        self._set_status("已更新", self.OK)

        metrics = detail.get("metrics") or []
        self._render_metrics(metrics)

        self._fill_pair_tree(self.eq_tree, detail.get("equation") or [])
        self._fill_pair_tree(self.factor_tree, detail.get("factors") or [])
        self._fill_pair_tree(self.element_tree, detail.get("elements") or [])

        self._source_rows = detail.get("sources") or []
        self._build_type_filter(default_prefer="暴擊")
        self._apply_source_filters()

        self._fill_upgrade_tree(self.up_tree, detail.get("upgrades") or [])
        summary = [f"{n}. {title}" for n, title in enumerate(detail.get("order") or [], 1)]
        summary = ["按改動難度建議的順序", *summary] if summary else []
        if detail.get("reference"):
            summary.append(detail["reference"])
        self.route_order.configure(
            text="\n".join(summary), wraplength=max(350, self.winfo_width() - 160)
        )
        self._fill_upgrade_tree(self.rm_tree, detail.get("removals") or [])

        notes = detail.get("notes") or "未返回獨立輸出"
        self.notes_label.configure(text=notes)

    def _render_metrics(self, metrics):
        for c in self.metrics_frame.winfo_children():
            c.destroy()

        if not metrics:
            tk.Label(
                self.metrics_frame,
                text="關鍵數值：—",
                bg=self.BG,
                fg=self.FG_SUB,
                font=self.font_small,
            ).pack(anchor="w")
            return

        wrap = tk.Frame(self.metrics_frame, bg=self.BG)
        wrap.pack(fill="x")
        col = 0
        max_cols = 3 if self._is_narrow else 6
        for label, value in metrics[:12]:
            card = tk.Frame(
                wrap, bg=self.BG_PANEL, highlightthickness=1, highlightbackground=self.DIV
            )
            r = col // max_cols
            c = col % max_cols
            card.grid(row=r, column=c, sticky="ew", padx=(0, 6), pady=(0, 6))
            wrap.columnconfigure(c, weight=1, uniform="metrics")

            tk.Label(
                card, text=str(label), bg=self.BG_PANEL, fg=self.FG_SUB, font=self.font_small
            ).pack(anchor="w", padx=8, pady=(5, 0))
            tk.Label(card, text=str(value), bg=self.BG_PANEL, fg=self.FG, font=self.font_mono).pack(
                anchor="w", padx=8, pady=(0, 5)
            )
            col += 1

    def _build_type_filter(self, default_prefer=None):
        self._normalized_source_rows = self._normalize_source_rows(self._source_rows)

        type_order = ["暴擊", "增加／減少", "更多／更少", "基礎", "覆寫", "條件", "輔助實測"]
        counts = {"全部": len(self._normalized_source_rows)}
        for t in type_order:
            counts[t] = 0

        for row in self._normalized_source_rows:
            row_types = set(row.get("types") or [])
            for t in type_order:
                if t in row_types:
                    counts[t] += 1

        selected = self._type_var.get() or "全部"
        if default_prefer and counts.get(default_prefer, 0) > 0:
            selected = default_prefer
        elif selected != "全部" and counts.get(selected, 0) <= 0:
            selected = "全部"

        if selected not in ["全部"] + type_order:
            selected = "全部"

        self._type_var.set(selected)
        options = ["全部"] + [t for t in type_order if counts[t]]
        self._render_filter_buttons(
            self.type_filter_frame,
            options=options,
            counts=counts,
            selected=selected,
            command=self._on_type_filter_click,
        )

    def _apply_source_filters(self, reset_category=False):
        rows = list(self._normalized_source_rows or self._normalize_source_rows(self._source_rows))
        self._normalized_source_rows = rows

        selected_type = self._type_var.get() or "全部"
        if selected_type == "全部":
            type_filtered = rows
        else:
            type_filtered = [r for r in rows if selected_type in (r.get("types") or [])]

        category_counts = {"全部": len(type_filtered)}
        for r in type_filtered:
            cat = r.get("category") or "其他"
            category_counts[cat] = category_counts.get(cat, 0) + 1

        category_options = ["全部"] + self._sort_source_categories(
            [k for k in category_counts.keys() if k != "全部"]
        )

        selected_cat = self._source_var.get() or "全部"
        if reset_category or selected_cat not in category_counts:
            selected_cat = "全部"
        self._source_var.set(selected_cat)

        self._render_filter_buttons(
            self.category_filter_frame,
            options=category_options,
            counts=category_counts,
            selected=selected_cat,
            command=self._on_category_filter_click,
        )

        if selected_cat == "全部":
            final_rows = type_filtered
        else:
            final_rows = [r for r in type_filtered if r.get("category") == selected_cat]

        self._render_source_tree(final_rows)

        if not rows:
            self.source_status_label.configure(text="目前沒有詞綴來源資料", fg=self.FG_SUB)
        elif not final_rows:
            self.source_status_label.configure(text="目前篩選條件沒有結果", fg=self.FG_SUB)
        else:
            text = f"顯示 {len(final_rows)} / {len(rows)} 筆"
            self.source_status_label.configure(text=text, fg=self.FG_SUB)

    def _render_source_tree(self, rows):
        self.source_tree.delete(*self.source_tree.get_children())
        self._source_iid_to_raw = {}
        self._selected_source_original.set("")

        if not rows:
            self.source_tree.insert("", "end", text="無符合結果", values=("", ""))
            return

        grouped = {}
        for row in rows:
            cat = row.get("category") or "其他"
            grouped.setdefault(cat, []).append(row)

        parent_idx = 0
        for category in self._sort_source_categories(list(grouped.keys())):
            items = grouped.get(category, [])
            if not items:
                continue

            parent_text = f"{category} ({len(items)})"
            parent_iid = self.source_tree.insert("", "end", text=parent_text, values=("", ""))

            for child_idx, row in enumerate(items):
                child_iid = f"src:{parent_idx}:{child_idx}"
                self.source_tree.insert(
                    parent_iid,
                    "end",
                    iid=child_iid,
                    text=row.get("source") or "未命名",
                    values=(row.get("attr") or "—", row.get("value") or "—"),
                )
                self._source_iid_to_raw[child_iid] = row

            self.source_tree.item(parent_iid, open=True)
            parent_idx += 1

    def _fill_pair_tree(self, tree, rows):
        tree.delete(*tree.get_children())
        for row in rows:
            label = str(row[0]) if len(row) > 0 else ""
            value = str(row[1]) if len(row) > 1 else ""
            tree.insert("", "end", values=(label, value))
        if not rows:
            tree.insert("", "end", values=("—", "—"))

    def _fill_upgrade_tree(self, tree, rows):
        tree.delete(*tree.get_children())
        for row in rows:
            title = str(row[0]) if len(row) > 0 else ""
            before = str(row[1]) if len(row) > 1 else ""
            after = str(row[2]) if len(row) > 2 else ""
            delta = str(row[3]) if len(row) > 3 else ""
            tree.insert("", "end", values=(title, before, after, delta, row[4]))
        if not rows:
            tree.insert("", "end", values=("—", "—", "—", "—"))

    def _clear_detail_views(self, show_error=False):
        self.change_detail.config(text="")
        self.route_order.config(text="")
        self._render_metrics([])
        self._fill_pair_tree(self.eq_tree, [])
        self._fill_pair_tree(self.factor_tree, [])
        self._fill_pair_tree(self.element_tree, [])
        self._source_rows = []
        self._build_type_filter(default_prefer=None)
        self._apply_source_filters()
        self._fill_upgrade_tree(self.up_tree, [])
        self._fill_upgrade_tree(self.rm_tree, [])
        if show_error:
            self.notes_label.configure(text="備註：資料載入失敗，請切換技能群組重試。")
        else:
            self.notes_label.configure(text="")

    def _switch_tab(self, key):
        for k, btn in self.tab_buttons.items():
            if k == key:
                btn.configure(bg="#2a3544", fg="#ffffff")
            else:
                btn.configure(bg=self.BG_PANEL, fg=self.FG_SUB)

        for w in (self.calc_tab, self.source_tab, self.compare_tab):
            w.grid_forget()

        if key == "calc":
            self.calc_tab.grid(row=0, column=0, sticky="nsew")
        elif key == "compare":
            self.compare_tab.grid(row=0, column=0, sticky="nsew")
        else:
            self.source_tab.grid(row=0, column=0, sticky="nsew")

    def _set_status(self, text, color):
        self.status_label.configure(text=text, fg=color)

    def _on_group_tree_select(self, _event=None):
        sel = self.group_tree.selection()
        if not sel:
            return
        gid = self._iid_to_group_id(sel[0])
        if gid is None:
            return
        if gid != self._active_group_id:
            self.select_group_by_id(gid)

    def _on_group_combo_select(self, _event=None):
        text = self.group_combo.get()
        gid = self._group_option_to_id.get(text)
        if gid is not None and gid != self._active_group_id:
            self.select_group_by_id(gid)

    def _on_source_select(self, _event=None):
        sel = self.source_tree.selection()
        if not sel:
            self._selected_source_original.set("")
            return

        iid = sel[0]
        row = self._source_iid_to_raw.get(iid)
        if not row:
            self._selected_source_original.set("")
            return

        name = row.get("source") or "—"
        original = row.get("original") or "未返回獨立輸出"
        self._selected_source_original.set(f"{name}｜{original}")

    def _on_configure(self, _event=None):
        if self._layout_after_id:
            self.after_cancel(self._layout_after_id)
        self._layout_after_id = self.after(80, self._update_layout_mode)

    def _update_layout_mode(self, force=False):
        self._layout_after_id = None
        width = self.winfo_width() if self.winfo_exists() else 1000
        narrow = width < 1000
        if not force and narrow == self._is_narrow:
            return

        self._is_narrow = narrow
        if narrow:
            self.left_frame.grid_remove()
            self.top_selector_frame.grid()
            self.right_frame.columnconfigure(0, weight=1)
            self.gems_label.configure(wraplength=max(360, width - 180))
        else:
            self.left_frame.grid()
            self.top_selector_frame.grid_remove()
            self.gems_label.configure(wraplength=max(480, width - 360))

        self.notes_label.configure(wraplength=max(360, width - (80 if narrow else 330)))
        if self._source_rows:
            self._build_type_filter()
            self._apply_source_filters()
        self._render_metrics(
            (self._cache.get(self._active_group_id) or {}).get("metrics", [])
            if self._active_group_id
            else []
        )

    def _group_iid(self, group_id):
        return f"group:{group_id}"

    def _iid_to_group_id(self, iid):
        if not iid.startswith("group:"):
            return None
        try:
            return int(iid.split(":", 1)[1])
        except Exception:
            return None

    def _format_number(self, num):
        try:
            n = float(num)
        except Exception:
            return str(num) if num is not None else "—"
        if abs(n) >= 1000:
            return f"{n:,.0f}"
        if abs(n) >= 10:
            return f"{n:,.2f}"
        return f"{n:,.3f}"

    def _on_close(self):
        if callable(self.close_page):
            self.close_page()

    def _on_destroy(self, event):
        if event.widget is not self:
            return
        if self._poll_after_id:
            try:
                self.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = None
        if self._layout_after_id:
            try:
                self.after_cancel(self._layout_after_id)
            except Exception:
                pass
            self._layout_after_id = None

        with self._worker_cond:
            self._worker_stop = True
            self._worker_cond.notify_all()

    def _normalize_source_rows(self, rows):
        normalized = []
        for row in rows or []:
            category = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
            source = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
            attr = str(row[2]).strip() if len(row) > 2 and row[2] is not None else ""
            value = str(row[3]).strip() if len(row) > 3 and row[3] is not None else ""

            raw_types = row[4] if len(row) > 4 and isinstance(row[4], (list, tuple)) else []
            types = []
            for t in raw_types:
                if t is None:
                    continue
                text = str(t).strip()
                if text and text not in types:
                    types.append(text)

            original = ""
            if len(row) > 5 and row[5] is not None:
                original = str(row[5]).strip()

            normalized.append(
                {
                    "category": category or "其他",
                    "source": source or "未命名",
                    "attr": attr or "—",
                    "value": value or "—",
                    "types": types,
                    "original": original,
                }
            )
        return normalized

    def _render_filter_buttons(
        self,
        frame,
        options,
        counts,
        selected,
        command,
        selected_bg="#2a3544",
        normal_bg="#1d2733",
    ):
        for child in frame.winfo_children():
            child.destroy()

        max_cols = 5 if self._is_narrow else 8
        for idx, option in enumerate(options):
            cnt = counts.get(option, 0)
            label = f"{option} ({cnt})"
            is_selected = option == selected
            enabled = option == "全部" or cnt > 0

            btn = tk.Button(
                frame,
                text=label,
                bg=selected_bg if is_selected else normal_bg,
                fg="#ffffff" if is_selected else self.FG,
                activebackground=selected_bg,
                activeforeground="#ffffff",
                disabledforeground="#7e8b99",
                relief="flat",
                bd=0,
                padx=8,
                pady=3,
                font=self.font_small,
                cursor="hand2" if enabled else "arrow",
                command=(lambda v=option: command(v)),
                state="normal" if enabled else "disabled",
            )
            r = idx // max_cols
            c = idx % max_cols
            btn.grid(row=r, column=c, sticky="w", padx=(0, 6), pady=(0, 4))

        for c in range(max_cols):
            frame.columnconfigure(c, weight=0)

    def _sort_source_categories(self, categories):
        preferred = ["裝備", "珠寶", "天賦", "輔助寶石"]
        seen = set()
        ordered = []

        for p in preferred:
            if p in categories:
                ordered.append(p)
                seen.add(p)

        rest = [c for c in categories if c not in seen]
        rest.sort()
        ordered.extend(rest)
        return ordered

    def _on_type_filter_click(self, value):
        if self._type_var.get() == value:
            return
        self._type_var.set(value)
        self._source_var.set("全部")
        self._build_type_filter()
        self._apply_source_filters(reset_category=True)

    def _on_category_filter_click(self, value):
        if self._source_var.get() == value:
            return
        self._source_var.set(value)
        self._apply_source_filters()
