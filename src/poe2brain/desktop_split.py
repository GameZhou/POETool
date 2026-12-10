# SPDX-License-Identifier: GPL-3.0-only
"""Resizable pairs of panels and scrollable forms in the workshop."""

import json
import tkinter as tk
from pathlib import Path
from tempfile import NamedTemporaryFile
from tkinter import ttk

from poe2brain.config import get_cache_dir


def load_craft_layout():
    try:
        path = get_cache_dir() / "desktop-crafting-layout.json"
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    layout = {}
    for key in ("workspace", "positions", "heights"):
        values = data.get(key)
        if not isinstance(values, dict):
            continue
        layout[key] = {}
        for direction in ("horizontal", "vertical"):
            value = values.get(direction)
            if key == "heights":
                minimum = 160 if direction == "vertical" else 76
                valid = type(value) is int and minimum <= value <= 32767
            else:
                valid = type(value) in (float, int) and 0 < value < 1
            if valid:
                layout[key][direction] = value
    window = data.get("window")
    if isinstance(window, dict) and all(
        type(window.get(k)) is int and 0 < window[k] <= 32767 for k in ("width", "height")
    ):
        layout["window"] = {
            "width": window["width"],
            "height": window["height"],
            "zoomed": window.get("zoomed") is True,
        }
    return layout


def save_craft_layout(layout):
    path = get_cache_dir() / "desktop-crafting-layout.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    output = NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(output.name)
    try:
        with output:
            json.dump(layout, output, indent=2)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class SplitPane(tk.PanedWindow):
    def __init__(self, parent, positions):
        super().__init__(
            parent,
            bg="#0f1317",
            bd=0,
            sashwidth=8,
            sashrelief="raised",
            showhandle=True,
            handlesize=7,
            opaqueresize=True,
        )
        self.positions = positions
        self.direction = None
        self.dragging = False
        self.default = 0.5
        self.pending_position = None
        self.bind("<Configure>", self._queue_position)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    def show_pair(self, first, second, direction, minimum, default=0.5):
        if self.direction == direction:
            return
        self.clear_pair()
        self.direction = direction
        self.default = default
        horizontal = direction == "horizontal"
        self.configure(
            bg="#34404a",
            orient=direction,
            sashcursor="sb_h_double_arrow" if horizontal else "sb_v_double_arrow",
        )
        for child, limit in zip((first, second), minimum, strict=True):
            self.add(child, minsize=limit, stretch="always", sticky="nsew")
        self._queue_position()

    def clear_pair(self):
        if self.direction:
            self.configure(bg="#0f1317")
        if self.pending_position is not None:
            self.after_cancel(self.pending_position)
            self.pending_position = None
        self.direction = None
        self.dragging = False
        for pane in self.panes():
            self.forget(pane)

    def _length(self):
        return self.winfo_width() if self.direction == "horizontal" else self.winfo_height()

    def _position(self):
        self.pending_position = None
        if self.direction and not self.dragging and self._length() > 1:
            offset = round(self.positions.get(self.direction, self.default) * self._length())
            x, y = (offset, 0) if self.direction == "horizontal" else (0, offset)
            self.sash_place(0, x, y)

    def _queue_position(self, _event=None):
        if self.direction and not self.dragging and self.pending_position is None:
            self.pending_position = self.after_idle(self._position)

    def destroy(self):
        self.clear_pair()
        super().destroy()

    def _press(self, event):
        self.dragging = bool(self.direction and self.identify(event.x, event.y))
        if self.dragging:
            self.drag_start = self.sash_coord(0)
            self.focus_set()

    def _release(self, _event):
        if self.dragging:
            x, y = self.sash_coord(0)
            self.dragging = False
            if (x, y) == self.drag_start:
                return
            self.positions[self.direction] = (
                x if self.direction == "horizontal" else y
            ) / self._length()
            self._queue_position()
            self.event_generate("<<CraftLayoutChanged>>")


class ScrollForm(tk.Frame):
    """Keep form controls reachable when the user gives the panel less height."""

    def __init__(self, parent):
        super().__init__(parent, bg="#0f1317")
        self.canvas = tk.Canvas(self, bg="#0f1317", bd=0, highlightthickness=0, width=1, height=1)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=self.bar.set)

    def display(self, content, *, fill_height=False):
        item = self.canvas.create_window(0, 0, anchor="nw", window=content)

        def fit(_event):
            width = self.canvas.winfo_width()
            height = content.winfo_reqheight()
            options = {"width": width}
            if fill_height:
                options["height"] = max(height, self.canvas.winfo_height())
            self.canvas.itemconfigure(item, **options)
            self.canvas.configure(height=height, scrollregion=(0, 0, width, height))
            if self.canvas.winfo_height() < height:
                self.bar.pack(side="right", fill="y", before=self.canvas)
            else:
                self.bar.pack_forget()

        content.bind("<Configure>", fit, add="+")
        self.canvas.bind("<Configure>", fit)

    @staticmethod
    def scroll_wheel(event):
        widget = event.widget
        if isinstance(widget, (ttk.Combobox, ttk.Spinbox, tk.Listbox)):
            return
        while isinstance(widget, tk.Misc):
            if isinstance(widget, ScrollForm) and widget.bar.winfo_ismapped() and event.delta:
                first, last = widget.canvas.yview()
                if (event.delta > 0 and first > 0) or (event.delta < 0 and last < 1):
                    widget.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
                    return "break"
            widget = widget.master
