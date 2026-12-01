# SPDX-License-Identifier: GPL-3.0-only
"""File selection within the workshop's current result panel."""

import fnmatch
import tkinter as tk
from pathlib import Path
from tkinter import ttk


def ask_path(
    parent,
    *,
    initialdir=None,
    title="",
    filetypes=(),
    mode="open",
    initialfile="",
    defaultextension="",
):
    root = parent.winfo_toplevel()
    host = getattr(root, "result_body", parent)
    current = Path(initialdir or Path.home()).expanduser()
    if not current.is_dir():
        current = Path.home()
    patterns = [
        p for _, group in filetypes for p in (group.split() if isinstance(group, str) else group)
    ]
    card = ttk.Frame(host, padding=12)
    card.place(x=0, y=0, relwidth=1, relheight=1)
    card.lift()
    root.path_picker = card
    card.columnconfigure(1, weight=1)
    card.rowconfigure(2, weight=1)
    chosen = ""
    overwrite = None
    paths = []
    path_text = tk.StringVar(card)
    status = tk.StringVar(card)
    ttk.Label(
        card, text=title or {"open": "選擇檔案", "directory": "選擇目錄", "save": "儲存檔案"}[mode]
    ).grid(row=0, column=0, columnspan=3, sticky="w")
    entry = ttk.Entry(card, textvariable=path_text)
    entry.grid(row=1, column=1, sticky="ew", padx=6, pady=6)
    tree = tk.Listbox(
        card,
        exportselection=False,
        activestyle="none",
        bg="#18212b",
        fg="#e4eaf0",
        selectbackground="#344b60",
        relief="flat",
        height=4,
    )
    tree.grid(row=2, column=0, columnspan=2, sticky="nsew")
    bar = ttk.Scrollbar(card, command=tree.yview)
    bar.grid(row=2, column=2, sticky="ns")
    tree.config(yscrollcommand=bar.set)

    def navigate(folder):
        nonlocal current, paths, overwrite
        try:
            entries = sorted(
                (
                    p
                    for p in folder.iterdir()
                    if p.is_dir()
                    or (
                        mode != "directory"
                        and (not patterns or any(fnmatch.fnmatch(p.name, g) for g in patterns))
                    )
                ),
                key=lambda p: (not p.is_dir(), p.name.casefold()),
            )
        except OSError as exc:
            status.set(str(exc))
            return
        current, paths, overwrite = folder, entries, None
        tree.delete(0, "end")
        for path in entries:
            tree.insert("end", path.name + ("/" if path.is_dir() else ""))
        path_text.set(str(folder))
        status.set("")

    def pick(*_, enter=False):
        nonlocal chosen, overwrite
        p = Path(path_text.get().strip().strip('"')).expanduser()
        if not p.is_absolute():
            p = current / p
        try:
            if p.is_dir():
                if enter or mode != "directory":
                    navigate(p)
                    return
            elif mode == "directory" or (mode == "open" and not p.is_file()):
                status.set("找不到指定的目錄或檔案。")
                return
            elif mode == "save":
                if not p.suffix and defaultextension:
                    p = p.with_suffix(defaultextension)
                if not p.parent.is_dir():
                    status.set("請選擇存在的目錄。")
                    return
                if p.exists() and overwrite != p:
                    overwrite = p
                    status.set("檔案已存在。再次選取即可確認此路徑。")
                    return
            chosen = str(p.resolve())
            card.destroy()
        except (OSError, ValueError) as exc:
            status.set(str(exc))

    def select(*_):
        if tree.curselection():
            path_text.set(str(paths[tree.curselection()[0]]))

    ttk.Button(card, text="上一層", command=lambda: navigate(current.parent)).grid(row=1, column=0)
    ttk.Label(card, textvariable=status).grid(row=3, column=0, columnspan=3, sticky="w")
    actions = ttk.Frame(card)
    actions.grid(row=4, column=0, columnspan=3, sticky="e")
    ttk.Button(actions, text="取消", command=card.destroy).pack(side="left", padx=4)
    ttk.Button(actions, text="選取", command=pick).pack(side="left")
    tree.bind("<<ListboxSelect>>", select)
    tree.bind("<Double-Button-1>", lambda _: (select(), pick(enter=True)))
    entry.bind("<Return>", lambda _: pick())
    tree.bind("<Return>", lambda _: pick(enter=True))
    card.bind("<Escape>", lambda _: card.destroy())
    navigate(current)
    if initialfile:
        path_text.set(str(current / initialfile))
    entry.focus_set()
    card.wait_window()
    if getattr(root, "path_picker", None) is card:
        root.path_picker = None
    return chosen
