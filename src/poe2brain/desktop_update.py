# SPDX-License-Identifier: GPL-3.0-only
import os
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

NAV = "#14181c"
DRAWER_BG = "#171d23"
FG = "#e7edf3"
HIGHLIGHT = "#e7b86a"
MUTED = "#9aa7b6"
ERROR = "#ff8b8b"
OFFLINE = "#f0c674"


class _UpdateUI:
    def __init__(self, app):
        self.app = app
        self.root_env = os.environ.get("WORKSHOP_ROOT")
        self.root = Path(self.root_env) if self.root_env else Path.cwd()

        # The portable runtime includes public CAs for Windows systems with older root stores.
        if self.root_env and "SSL_CERT_FILE" not in os.environ:
            import certifi

            os.environ["SSL_CERT_FILE"] = certifi.where()

        self.mod = None
        self.mod_error = None
        try:
            import workshop_update as workshop_update_mod

            self.mod = workshop_update_mod
        except ImportError as e:
            self.mod_error = str(e)

        self.q = queue.Queue(maxsize=32)
        self.checking = False
        self.installing = False
        self.offline = False
        self.needs_restart = False
        self.has_update = False

        self.local_version = 0
        self.manifest = None
        self.changed_names = []
        self.total_bytes = 0
        self.received_bytes = 0

        self.status_text = "待命"
        self.error_text = ""
        self.restart_error = ""

        self.drawer = None
        self.refs = {}

        self._build_sidebar()
        self._read_local_state()
        self.app.sidebar.after(80, self._drain_queue)
        self.app.sidebar.after(160, self._auto_check)

    def _build_sidebar(self):
        row = tk.Frame(self.app.sidebar, bg=NAV)
        row.pack(side="bottom", fill="x", padx=8, pady=(6, 10))

        self.sidebar_btn = tk.Button(
            row,
            text="程式更新",
            anchor="w",
            relief="flat",
            bg=NAV,
            fg=FG,
            activebackground=NAV,
            activeforeground=FG,
            highlightthickness=0,
            bd=0,
            command=self.open_drawer,
        )
        self.sidebar_btn.pack(side="left", fill="x", expand=True)

        self.badge = tk.Label(
            row,
            text="●",
            bg=NAV,
            fg="#ff5c5c",
            font=("TkDefaultFont", 9, "bold"),
        )
        self.badge.pack(side="right", padx=(6, 2))
        self.badge.pack_forget()

    def _read_local_state(self):
        if not self.mod:
            return
        try:
            state = self.mod.read_state(self.root) or {}
            self.local_version = int(state.get("version", 0))
        except Exception:
            self.local_version = 0

    def _auto_check(self):
        self.start_check(manual=False)

    def open_drawer(self):
        self.drawer = self.app.open_drawer("程式更新")
        self.drawer.configure(bg=DRAWER_BG)

        top = tk.Frame(self.drawer, bg=DRAWER_BG)
        top.pack(fill="x", padx=12, pady=(10, 6))

        self.refs["version"] = tk.Label(top, text="", bg=DRAWER_BG, fg=FG, anchor="w")
        self.refs["version"].pack(fill="x")

        self.refs["size"] = tk.Label(top, text="", bg=DRAWER_BG, fg=MUTED, anchor="w")
        self.refs["size"].pack(fill="x", pady=(2, 0))

        self.refs["migration"] = tk.Label(
            top, text="一次性升級包（舊版安裝）", bg=DRAWER_BG, fg=HIGHLIGHT, anchor="w"
        )
        self.refs["migration"].pack(fill="x", pady=(3, 0))

        self.refs["notes"] = tk.Message(
            self.drawer,
            text="",
            bg=DRAWER_BG,
            fg=FG,
            width=260,
            anchor="w",
            justify="left",
        )
        self.refs["notes"].pack(fill="x", padx=12, pady=(6, 6))

        self.refs["offline"] = tk.Label(self.drawer, text="", bg=DRAWER_BG, fg=OFFLINE, anchor="w")
        self.refs["offline"].pack(fill="x", padx=12)

        self.refs["status"] = tk.Label(self.drawer, text="", bg=DRAWER_BG, fg=FG, anchor="w")
        self.refs["status"].pack(fill="x", padx=12, pady=(6, 0))

        self.refs["error"] = tk.Label(
            self.drawer, text="", bg=DRAWER_BG, fg=ERROR, anchor="w", justify="left"
        )
        self.refs["error"].pack(fill="x", padx=12, pady=(3, 0))

        self.refs["bar"] = ttk.Progressbar(self.drawer, mode="determinate")
        self.refs["bar"].pack(fill="x", padx=12, pady=(8, 2))

        btns = tk.Frame(self.drawer, bg=DRAWER_BG)
        btns.pack(fill="x", padx=12, pady=(8, 10))

        self.refs["install_btn"] = tk.Button(btns, command=self._on_install_or_restart)
        self.refs["install_btn"].pack(side="left")

        self.refs["later_btn"] = tk.Button(btns, text="稍後再說", command=self.app.close_drawer)
        self.refs["later_btn"].pack(side="left", padx=(8, 0))

        self.refs["recheck_btn"] = tk.Button(
            btns, text="重新檢查", command=lambda: self.start_check(True)
        )
        self.refs["recheck_btn"].pack(side="right")

        if self.root_env:
            self.refs["portable_btn"] = tk.Button(
                btns, text="開啟可攜版目錄", command=self._open_root
            )
            self.refs["portable_btn"].pack(side="right", padx=(0, 8))

        self.drawer.bind("<Configure>", self._on_drawer_resize, add="+")
        self._render()

    def _on_drawer_resize(self, _event=None):
        notes = self.refs.get("notes")
        if not self._alive(notes) or not self._alive(self.drawer):
            return
        width = max(180, self.drawer.winfo_width() - 28)
        notes.configure(width=width)

    def _open_root(self):
        try:
            os.startfile(str(self.root))
        except Exception:
            pass

    def _alive(self, widget):
        if widget is None:
            return False
        try:
            return bool(widget.winfo_exists())
        except Exception:
            return False

    def _safe_set(self, key, **kwargs):
        w = self.refs.get(key)
        if self._alive(w):
            w.configure(**kwargs)

    def _render(self):
        self._set_badge(self.has_update and not self.needs_restart)
        if not self.refs:
            return

        if self.mod is None:
            self._safe_set("version", text="更新功能未初始化")
            self._safe_set("size", text="")
            self._safe_set("notes", text="")
            self._safe_set("offline", text="")
            self._safe_set("status", text="")
            self._safe_set("error", text=self.mod_error or "")
            if self._alive(self.refs.get("install_btn")):
                self.refs["install_btn"].pack_forget()
            if self._alive(self.refs.get("recheck_btn")):
                self.refs["recheck_btn"].pack_forget()
            return

        if self.manifest:
            rv = int(self.manifest.get("version", self.local_version))
            self._safe_set("version", text=f"版本：v{self.local_version} → v{rv}")
            self._safe_set("notes", text=(self.manifest.get("notes") or "").strip())
            self._safe_set("size", text=f"下載大小：{self._fmt_bytes(self.total_bytes)}")
            show_migration = self._has_migration_doc(self.manifest.get("notes", ""))
            self._safe_set("migration", text="一次性升級包（舊版安裝）")
            if self._alive(self.refs.get("migration")):
                if show_migration:
                    self.refs["migration"].pack_configure(fill="x", pady=(3, 0))
                else:
                    self.refs["migration"].pack_forget()
        else:
            self._safe_set("version", text=f"目前版本：v{self.local_version}")
            self._safe_set("notes", text="")
            self._safe_set("size", text="")

        self._safe_set("offline", text="離線模式，無法檢查更新" if self.offline else "")
        self._safe_set("status", text=self.status_text)
        self._safe_set("error", text=self.error_text or self.restart_error)

        if self._alive(self.refs.get("bar")):
            total = max(1, int(self.total_bytes or 1))
            recv = min(int(self.received_bytes), total)
            self.refs["bar"].configure(maximum=total, value=recv)

        install_btn = self.refs.get("install_btn")
        if self._alive(install_btn):
            if self.needs_restart:
                install_btn.configure(text="重新啟動", state="normal")
            elif self.installing:
                install_btn.configure(text="下載中...", state="disabled")
            elif self.has_update:
                install_btn.configure(text="立即更新並重啟", state="normal")
            else:
                install_btn.configure(text="目前已是最新版", state="disabled")

        recheck_btn = self.refs.get("recheck_btn")
        if self._alive(recheck_btn):
            recheck_btn.configure(
                state="disabled" if (self.checking or self.installing) else "normal"
            )

    def _has_migration_doc(self, notes):
        s = (notes or "").lower()
        return ("old-install" in s) or ("舊版安裝" in s)

    def _fmt_bytes(self, n):
        n = int(max(0, n))
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024 or unit == "GB":
                return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
            n /= 1024.0
        return "0 B"

    def _set_badge(self, show):
        if show:
            if not self.badge.winfo_ismapped():
                self.badge.pack(side="right", padx=(6, 2))
        else:
            if self.badge.winfo_ismapped():
                self.badge.pack_forget()

    def start_check(self, manual=False):
        if not self.mod or self.checking or self.installing:
            return
        self.checking = True
        self.offline = False
        self.error_text = ""
        self.status_text = "正在檢查更新..."
        self._render()

        def worker():
            try:
                manifest = self.mod.check(self.root)
                self.q.put(("check_ok", manifest))
            except Exception as e:
                self.q.put(("check_err", e))

        threading.Thread(target=worker, daemon=True).start()

    def _on_install_or_restart(self):
        if self.needs_restart:
            self._restart_app()
            return
        self.start_install()

    def start_install(self):
        if (
            not self.mod
            or self.installing
            or self.checking
            or not self.has_update
            or not self.manifest
        ):
            return
        self.installing = True
        self.offline = False
        self.error_text = ""
        self.status_text = "開始下載更新..."
        self.received_bytes = 0
        self._render()

        def progress(received, total):
            try:
                self.q.put_nowait(("install_progress", int(received), int(total)))
            except queue.Full:
                pass

        def worker():
            try:
                self.mod.install(self.root, self.manifest, progress)
                self.q.put(("install_ok",))
            except Exception as e:
                self.q.put(("install_err", e))

        threading.Thread(target=worker, daemon=True).start()

    def _restart_app(self):
        if self.app.process is not None:
            self.status_text = "偵測到分析執行中，請完成後再按「重新啟動」。"
            self._render()
            return
        pyw = self.root / "runtime" / "python" / "pythonw.exe"
        starter = self.root / "runtime" / "start.pyw"
        try:
            subprocess.Popen([str(pyw), "-E", "-s", str(starter)], cwd=str(self.root))
            self.app.close()
        except Exception as e:
            self.restart_error = f"重新啟動失敗：{e}"
            self.status_text = "重新啟動失敗，請稍後再試。"
            self._render()

    def _drain_queue(self):
        dirty = False
        for _ in range(20):
            try:
                event = self.q.get_nowait()
            except queue.Empty:
                break

            dirty = True
            kind = event[0]
            if kind == "check_ok":
                self.checking = False
                self._read_local_state()
                self.manifest = event[1] or {}
                self.changed_names = self.mod.changed(self.root, self.manifest) or []
                components = self.manifest.get("components", {}) or {}
                self.total_bytes = sum(
                    int((components.get(name) or {}).get("size", 0)) for name in self.changed_names
                )
                remote_v = int(self.manifest.get("version", self.local_version))
                self.has_update = remote_v > self.local_version
                self.status_text = "有可用更新" if self.has_update else "目前已是最新版"
                self.error_text = ""
                self.offline = False

            elif kind == "check_err":
                self.checking = False
                err = event[1]
                self.has_update = False
                self.offline = self._is_offline_error(err)
                self.status_text = "檢查更新失敗"
                self.error_text = "" if self.offline else f"更新錯誤：{err}"

            elif kind == "install_progress":
                self.received_bytes, self.total_bytes = event[1], max(1, event[2])
                received = self._fmt_bytes(self.received_bytes)
                self.status_text = f"下載中：{received} / {self._fmt_bytes(self.total_bytes)}"

            elif kind == "install_ok":
                self.installing = False
                self.needs_restart = True
                self.has_update = False
                if self.app.process is None:
                    self._restart_app()
                    if not self.restart_error:
                        return
                self.status_text = "更新完成，請在分析結束後按「重新啟動」。"
                self.error_text = ""

            elif kind == "install_err":
                self.installing = False
                err = event[1]
                self.offline = self._is_offline_error(err)
                self.status_text = "更新安裝失敗"
                self.error_text = "" if self.offline else f"更新錯誤：{err}"

        if dirty:
            self._render()
        self.app.sidebar.after(120, self._drain_queue)

    def _is_offline_error(self, err):
        if isinstance(err, (ConnectionError, TimeoutError, OSError)):
            return True
        s = str(err).lower()
        keys = ("offline", "network", "timed out", "connection", "name or service")
        return any(k in s for k in keys)


def attach(app):
    app.update_ui = _UpdateUI(app)
