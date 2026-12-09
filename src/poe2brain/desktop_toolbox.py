# SPDX-License-Identifier: GPL-3.0-only
"""Native data tools hosted in the main Workshop window."""

import json
import tkinter as tk
import webbrowser
from pathlib import Path
from tempfile import NamedTemporaryFile
from tkinter import font as tkfont
from tkinter import ttk

from poe2brain.config import get_cache_dir
from poe2brain.desktop_crafting import search_text as normalize_search
from poe2brain.toolbox_data import LANGS, SIDES, TAGS, Catalogue, base_rule, label, link, priorities

FONT = "Microsoft YaHei UI"
BG, CARD, TEXT, GOLD = "#0f1317", "#171d23", "#e7edf3", "#e7b86a"


def search_text(text):
    return normalize_search(text.replace("_", " "))


def option(parent, choices, value=None, width=12):
    var = tk.StringVar(parent, value if value is not None else choices[0])
    box = ttk.Combobox(parent, textvariable=var, values=choices, state="readonly", width=width)
    box.pack(side="left", padx=(0, 6))
    return var, box


def tree(parent, columns=(), *, outline=False):
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    view = ttk.Treeview(
        frame,
        columns=[c[0] for c in columns],
        show="tree headings" if outline else "headings",
        selectmode="browse",
        height=6,
    )
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    view.grid(row=0, column=0, sticky="nsew")
    for key, caption, width in columns:
        view.heading(key, text=caption)
        sample = "999,999" if key == "weight" else caption
        width = max(width, tkfont.Font(root=parent, font=(FONT, 10)).measure(sample) + 16)
        view.column(key, width=width, minwidth=min(44, width), stretch=width > 100)
    for direction in ("vertical", "horizontal"):
        vert = direction == "vertical"
        scroll = ttk.Scrollbar(frame, orient=direction, command=view.yview if vert else view.xview)
        scroll.grid(row=int(not vert), column=int(vert), sticky="ns" if vert else "ew")
        view.configure(**{("yscrollcommand" if vert else "xscrollcommand"): scroll.set})
    return view


def textbox(parent, **kw):
    return tk.Text(
        parent,
        wrap="word",
        undo=True,
        relief="flat",
        background=CARD,
        foreground=TEXT,
        insertbackground=TEXT,
        padx=9,
        pady=7,
        font=(FONT, 10),
        **kw,
    )


def replace_text(widget, text, *, readonly=True):
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", text)
    if readonly:
        widget.configure(state="disabled")


def toolbar(parent):
    row = ttk.Frame(parent)
    row.pack(fill="x", pady=(3, 7))
    return row


def setting_path():
    return get_cache_dir() / "desktop-toolbox.json"


def read_settings():
    try:
        data = json.loads(setting_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(key, value):
    path = setting_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = read_settings()
    data[key] = value
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        json.dump(data, f, ensure_ascii=False)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Toolbox(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=BG, padx=12, pady=10)
        self.catalogue = Catalogue()
        preferences = read_settings()
        self.light = preferences.get("light", False)
        self.scale = preferences.get("font_size", 10)
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", pady=(0, 9))
        tk.Label(header, text="資料工具", bg=BG, fg=TEXT, font=(FONT, 16, "bold")).pack(side="left")
        self.status = tk.StringVar(self, "")
        tk.Label(header, textvariable=self.status, bg=BG, fg=GOLD).pack(side="right")
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True)
        self.pages = {}
        self.factories = {
            "詞綴列表": AffixPage,
            "基底推薦": BasePage,
            "技能寶石": GemPage,
            "裝備翻譯": TranslatePage,
            "正則工坊": self.regex_page,
        }
        for title in self.factories:
            page = ttk.Frame(self.tabs, padding=7)
            self.tabs.add(page, text=title)
        self.tabs.bind("<<NotebookTabChanged>>", self.show_tab)
        footer = ttk.Frame(self)
        footer.pack(side="bottom", before=self.tabs, fill="x", pady=(5, 0))
        for caption, action in [
            ("明暗", "theme"),
            ("A−", "smaller"),
            ("A+", "bigger"),
            ("重設", "default"),
        ]:
            ttk.Button(
                footer, text=caption, width=4, command=lambda a=action: self.appearance(a)
            ).pack(side="right", padx=1)
        ttk.Label(footer, text=f"編年史 · {self.catalogue.date} · 1.0 預覽").pack(side="left")
        self.show_tab()
        self.appearance()

    @staticmethod
    def regex_page(parent, owner):
        from poe2brain.desktop_toolbox_regex import RegexPage

        return RegexPage(parent, owner)

    def show_tab(self, _event=None):
        tab = self.tabs.select()
        title = self.tabs.tab(tab, "text")
        self.status.set("")
        if title not in self.pages:
            self.pages[title] = self.factories[title](self.tabs.nametowidget(tab), self)
            self.style_widgets(self.tabs.nametowidget(tab))

    def appearance(self, action=None):
        if action == "theme":
            self.light = not self.light
            self.save("light", self.light)
        elif action:
            self.scale = (
                10
                if action == "default"
                else max(8, min(16, self.scale + (1 if action == "bigger" else -1)))
            )
            self.save("font_size", self.scale)
        self.style_widgets(self)

    def style_widgets(self, root):
        paper, field, ink, accent = (
            ("#e8edf0", "#ffffff", "#16202a", "#bed5e7")
            if self.light
            else (BG, CARD, TEXT, "#354a5a")
        )
        style = ttk.Style(self)
        font = (FONT, self.scale)
        edge = "#b7c2cc" if self.light else "#36414b"
        for suffix in (
            "TFrame",
            "TLabel",
            "TButton",
            "TMenubutton",
            "TCheckbutton",
            "TNotebook",
            "TNotebook.Tab",
            "TEntry",
            "TCombobox",
            "Treeview",
            "Treeview.Heading",
            "TPanedwindow",
        ):
            name = "Toolbox." + suffix
            style.configure(
                name,
                font=font,
                foreground=ink,
                background=field,
                fieldbackground=field,
                bordercolor=edge,
                lightcolor=edge,
                darkcolor=edge,
                arrowcolor=ink,
            )
            if suffix == "Treeview":
                height = tkfont.Font(root=self, font=font).metrics("linespace")
                style.configure(name, rowheight=height + 5)
            if suffix in ("Treeview", "TNotebook.Tab", "TButton", "TCombobox", "TCheckbutton"):
                style.map(
                    name,
                    foreground=[("!disabled", ink)],
                    background=[("selected", accent), ("active", accent), ("!disabled", field)],
                    fieldbackground=[("readonly", field)],
                )

        def apply(widget):
            cls = widget.winfo_class()
            if cls in (
                "TFrame",
                "TLabel",
                "TButton",
                "TMenubutton",
                "TCheckbutton",
                "TNotebook",
                "TEntry",
                "TCombobox",
                "Treeview",
                "TPanedwindow",
            ):
                widget.configure(style="Toolbox." + cls)
            elif isinstance(widget, (tk.Frame, tk.Canvas, tk.Toplevel)):
                widget.configure(bg=paper)
            elif isinstance(widget, tk.Label):
                widget.configure(bg=paper, fg=ink)
            elif isinstance(widget, (tk.Text, tk.Listbox)):
                widget.configure(bg=field, fg=ink, font=font)
                if isinstance(widget, tk.Text):
                    widget.configure(insertbackground=ink)
            for child in widget.winfo_children():
                apply(child)

        apply(root)

    def copy(self, text):
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.status.set("已複製")

    def save(self, key, value):
        try:
            save_setting(key, value)
        except OSError as exc:
            self.status.set(f"儲存失敗 · {exc}")

    def flush(self):
        if "正則工坊" in self.pages:
            self.pages["正則工坊"].flush()


class GroupPicker:
    def __init__(self, parent, catalogue, changed, default="Bows", groups=None, all_label=None):
        self.catalogue = catalogue
        self.changed = changed
        self.mapping = {self.catalogue.name(s): s for s in sorted(groups or catalogue.groups)}
        choices = sorted(self.mapping)
        if all_label:
            self.mapping[all_label] = ""
            choices.insert(0, all_label)
        self.var, self.box = option(
            parent, choices, all_label or self.catalogue.name(default), width=15
        )
        self.var.trace_add("write", lambda *_: self.changed())

    @property
    def slug(self):
        return self.mapping[self.var.get()]


class AffixPage:
    def __init__(self, parent, owner):
        self.owner = owner
        self.data = owner.catalogue
        top = toolbar(parent)
        self.group = GroupPicker(top, self.data, self.change_group)
        self.lang, _ = option(top, list(LANGS), width=6)
        self.tag, self.tag_box = option(top, ["全部標籤"], width=12)
        self.query = tk.StringVar()
        ttk.Entry(top, textvariable=self.query, width=15).pack(side="left", fill="x", expand=True)
        ttk.Label(top, text=" 搜尋").pack(side="left")
        self.info = tk.StringVar()
        bar = toolbar(parent)
        ttk.Label(bar, textvariable=self.info).pack(side="left")
        ttk.Button(
            bar,
            text="編年史 ↗",
            command=lambda: webbrowser.open(link(self.group.slug, LANGS[self.lang.get()])),
        ).pack(side="right")
        ttk.Button(bar, text="複製所選", command=self.copy).pack(side="right", padx=3)
        self.view = tree(
            parent,
            [("level", "物等", 45), ("weight", "權重", 70), ("tags", "標籤", 125)],
            outline=True,
        )
        self.view.heading("#0", text="詞綴與階級")
        self.view.column("#0", width=330, minwidth=185)
        self.detail = textbox(parent, height=3)
        self.detail.pack(fill="x", pady=(5, 0))
        self.view.bind("<<TreeviewSelect>>", self.show_detail)
        for var in (self.lang, self.tag, self.query):
            var.trace_add("write", self.render)
        self.change_group()

    def change_group(self):
        tags = {TAGS.get(t, t) for r in self.data.groups[self.group.slug]["rows"] for t in r[4]}
        self.tag_box.configure(values=["全部標籤", *sorted(tags)])
        self.tag.set("全部標籤")

    def render(self, *_):
        slug = self.group.slug
        lang = LANGS[self.lang.get()]
        group = self.data.groups[slug]
        q = search_text(self.query.get().strip())
        self.view.delete(*self.view.get_children())
        self.details = {}
        sections = {}
        count = 0
        for f in self.data.families(slug):
            tags = list(dict.fromkeys(TAGS.get(t, t) for r in f.rows for t in r[4]))
            if self.tag.get() not in ("全部標籤", *tags):
                continue
            if q and q not in search_text(
                " ".join(" ".join(r[6] + r[7]) for r in f.rows) + " ".join(tags)
            ):
                continue
            key = f.pool, f.side
            if key not in sections:
                title = " ".join(
                    filter(None, [label(group["pools"][f.pool], lang), SIDES.get(f.side)])
                )
                sections[key] = (self.view.insert("", "end", text=title, open=True), 0)
            root, total = sections[key]
            weighted = [r[3] for r in f.rows if r[3] is not None]
            weight = sum(weighted)
            sections[key] = root, total + weight
            text = f.text(lang)
            family = self.view.insert(
                root,
                "end",
                text=text,
                values=("", f"{weight:,}" if weight else "—", "、".join(tags)),
            )
            details = []
            for tier, r in f.tiers():
                title = label(r[7], lang)
                stat = label(r[6], lang)
                caption = f"T{tier}　{title}" if f.pool == "normal" else title
                detail = f"{caption}　物等 {r[2]}　{stat}"
                rid = self.view.insert(
                    family,
                    "end",
                    text=f"{caption}　{stat}",
                    values=(r[2], r[3] if r[3] is not None else "—", ""),
                )
                self.details[rid] = detail
                details.append(detail)
            self.details[family] = "\n".join(details)
            count += 1
        for root, total in sections.values():
            self.view.set(root, "weight", f"{total:,}" if total else "—")
        self.info.set(f"{count} 組詞綴　·　展開查看數值")
        self.show_detail()

    def show_detail(self, _event=None):
        selection = self.view.selection()
        replace_text(self.detail, self.details.get(selection[0], "") if selection else "")

    def copy(self):
        self.owner.copy(self.detail.get("1.0", "end-1c"))


class BasePage:
    def __init__(self, parent, owner):
        self.owner, self.data = owner, owner.catalogue
        row = toolbar(parent)
        self.group = GroupPicker(row, self.data, self.change_base, all_label="全部位")
        self.lang, _ = option(row, list(LANGS), width=6)
        self.goal, _ = option(row, ["依部位", "攻擊與法術", "生存與移動", "掉落與功能"], width=11)
        self.query = tk.StringVar()
        ttk.Entry(row, textvariable=self.query, width=12).pack(side="left", fill="x", expand=True)
        ttk.Label(row, text=" 搜尋基底").pack(side="left")
        row = toolbar(parent)
        self.base, self.box = option(row, ["全部基底"], width=25)
        self.source = ttk.Button(row, text="基底資料 ↗", command=self.open_base)
        self.source.pack(side="left")
        self.info = ttk.Label(row)
        self.info.pack(side="right")
        self.view = tree(
            parent,
            [
                ("mod", "建議保留詞綴", 330),
                ("tier", "階級", 55),
                ("lvl", "所需物等", 80),
                ("side", "位置", 66),
            ],
        )
        self.note = ttk.Label(
            parent,
            text="依部位與用途列出高階詞綴。所需物等為該階詞綴出現的最低物品等級。",
            wraplength=570,
        )
        self.note.pack(fill="x", pady=(6, 0))
        self.lang.trace_add("write", self.change_base)
        self.query.trace_add("write", self.change_base)
        self.goal.trace_add("write", self.render)
        self.base.trace_add("write", self.render)
        self.change_base()

    def change_base(self, *_):
        slug, lang = self.group.slug, LANGS[self.lang.get()]
        q = search_text(self.query.get().strip())
        self.bases = {}
        for group in [slug] if slug else self.data.groups:
            for key, names in self.data.groups[group]["bases"].items():
                if not q or q in search_text(" ".join(names)):
                    self.bases.setdefault(label(names, lang), (group, key))
        choices = sorted(self.bases)
        if not q and slug:
            choices.insert(0, "全部基底")
        self.box.configure(values=choices)
        self.base.set(self.base.get() if self.base.get() in choices else next(iter(choices), ""))

    def render(self, *_):
        self.view.delete(*self.view.get_children())
        self.info.configure(text=f"{len(self.bases)} 個基底")
        if not self.base.get():
            self.source.state(["disabled"])
            return
        self.source.state(["!disabled"])
        lang = LANGS[self.lang.get()]
        slug, key = self.bases.get(self.base.get(), (self.group.slug, ""))
        records = priorities(self.data, slug, self.goal.get(), base_key=key)
        properties = self.data.groups[slug]["properties"].get(key, [[], [], []])
        props = properties[lang] or properties[0]
        description = "　·　".join(props)
        note = base_rule(slug)[2] if self.goal.get() == "依部位" else self.goal.get()
        self.note.configure(text="\n".join(filter(None, [note, description])))
        for f, tiers in records:
            for tier, row in tiers:
                self.view.insert(
                    "",
                    "end",
                    values=(label(row[6], lang), f"T{tier}", row[2], SIDES.get(f.side, "")),
                )
        if not self.view.get_children():
            self.info.configure(text="此部位沒有符合用途的詞綴")

    def open_base(self):
        _, key = self.bases.get(self.base.get(), ("", self.group.slug))
        webbrowser.open(link(key, LANGS[self.lang.get()]))


class GemPage:
    def __init__(self, parent, owner):
        self.owner = owner
        self.data = owner.catalogue
        row = toolbar(parent)
        self.kind, _ = option(row, ["全部寶石", "主動技能", "輔助技能"])
        self.query = tk.StringVar()
        ttk.Entry(row, textvariable=self.query).pack(side="left", fill="x", expand=True)
        ttk.Label(row, text=" 搜尋簡體、繁體或英文").pack(side="left")
        self.view = tree(
            parent,
            [
                ("tw", "繁體", 150),
                ("cn", "简体", 150),
                ("en", "English", 220),
                ("kind", "類別", 72),
            ],
        )
        bar = toolbar(parent)
        self.count = ttk.Label(bar)
        self.count.pack(side="left")
        copy = ttk.Menubutton(bar, text="複製名稱")
        copy.pack(side="right", padx=3)
        menu = tk.Menu(copy, tearoff=False)
        copy.configure(menu=menu)
        for lang, title in ((2, "简体"), (1, "繁體"), (0, "English")):
            menu.add_command(label=title, command=lambda n=lang: self.copy(n))
        ttk.Button(bar, text="編年史 ↗", command=self.open).pack(side="right")
        self.view.bind("<Double-1>", self.open)
        self.view.bind("<Return>", self.open)
        self.query.trace_add("write", self.render)
        self.kind.trace_add("write", self.render)
        self.index = [
            (kind, slug, names, search_text(" ".join(names)))
            for source, rows in self.data.gems.items()
            for kind in ["主動技能" if source == "Skill_Gems" else "輔助技能"]
            for slug, names in rows.items()
        ]
        self.render()

    def render(self, *_):
        self.view.delete(*self.view.get_children())
        q = search_text(self.query.get().strip())
        self.matches = [
            (slug, n)
            for k, slug, n, text in self.index
            if (self.kind.get() in ("全部寶石", k)) and q in text
        ]
        for i, (slug, n) in enumerate(self.matches):
            self.view.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    n[1],
                    n[2],
                    n[0],
                    "主動" if slug in self.data.gems["Skill_Gems"] else "輔助",
                ),
            )
        if self.matches:
            self.view.selection_set("0")
        self.count.configure(text=f"{len(self.matches)} 顆寶石")

    def selected(self):
        selected = self.view.selection()
        return self.matches[int(selected[0])] if selected else None

    def copy(self, lang):
        if picked := self.selected():
            self.owner.copy(label(picked[1], lang))

    def open(self, _event=None):
        if picked := self.selected():
            webbrowser.open(link(picked[0]))


class TranslatePage:
    def __init__(self, parent, owner):
        self.owner = owner
        row = toolbar(parent)
        ttk.Button(row, text="貼上裝備", command=self.paste).pack(side="left")
        ttk.Button(row, text="清空", command=self.clear).pack(side="left", padx=4)
        ttk.Button(row, text="複製 PoB 文字", command=self.copy).pack(side="right")
        self.info = ttk.Label(parent, wraplength=560)
        self.info.pack(side="bottom", fill="x", pady=4)
        split = ttk.Panedwindow(parent, orient="horizontal")
        split.pack(fill="both", expand=True)
        self.input, self.output = [
            self.panel(split, t) for t in ("遊戲裝備文字（Ctrl+C）", "PoB 英文裝備")
        ]
        self.input.bind("<<Modified>>", self.edited)
        self.pending = None
        self.refresh()

    @staticmethod
    def panel(split, title):
        frame = ttk.Frame(split, width=220)
        split.add(frame, weight=1)
        ttk.Label(frame, text=title).pack(anchor="w")
        edit = textbox(frame, width=18, height=8)
        edit.pack(fill="both", expand=True, padx=2)
        return edit

    def edited(self, _event=None):
        if self.input.edit_modified():
            self.input.edit_modified(False)
            if self.pending is not None:
                self.input.after_cancel(self.pending)
            self.pending = self.input.after(140, self.refresh)

    def refresh(self):
        self.pending = None
        raw = self.input.get("1.0", "end-1c")
        out, unknown = self.owner.catalogue.translate(raw) if raw.strip() else ("", [])
        replace_text(self.output, out)
        self.info.configure(
            text=("請核對未辨識的原文行　" + "、".join(map(str, unknown)))
            if unknown
            else ("已轉換，可複製至 PoB 新增自訂物品。" if out else "貼上簡體或繁體裝備文字。")
        )

    def paste(self):
        try:
            replace_text(self.input, self.input.clipboard_get(), readonly=False)
            self.refresh()
        except tk.TclError:
            self.info.configure(text="剪貼簿沒有文字")

    def clear(self):
        replace_text(self.input, "", readonly=False)
        self.refresh()

    def copy(self):
        self.refresh()
        self.owner.copy(self.output.get("1.0", "end-1c"))
