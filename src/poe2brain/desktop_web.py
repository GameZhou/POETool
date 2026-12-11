# SPDX-License-Identifier: GPL-3.0-only
"""Private WebView2 desktop host with authenticated loopback transport."""

import hashlib
import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import zipfile
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from poe2brain.config import POE2_PATCH, REPO_ROOT, get_cache_dir, get_pob2_paths
from poe2brain.desktop_character import (
    available_saves,
    character_settings,
    find_launcher,
    load_character_report,
    remember_character,
    remember_launcher,
    save_character_report,
)
from poe2brain.desktop_first_run import load_skip_workshop_guide, save_skip_workshop_guide
from poe2brain.desktop_progress import PROGRESS_ENV
from poe2brain.desktop_rules import rules_label
from poe2brain.desktop_simulation import Simulation
from poe2brain.desktop_slots import saved_slots
from poe2brain.desktop_web_data import (
    GUIDE,
    REPORT_SLOT,
    SAMPLE,
    TASKS,
    craft_pool,
    present_snapshot,
    tool_data,
    traditional,
    tree_geometry,
)

STATIC = Path(__file__).with_name("web_ui")


def terminate(proc):
    if proc.poll() is None:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        if proc.poll() is None:
            proc.kill()


class Jobs:
    def __init__(self):
        self.lock = threading.RLock()
        self.jobs = {}
        self.proc = None
        self.progress_dir = TemporaryDirectory(prefix="workshop-jobs-")

    def snapshot(self, job_id):
        with self.lock:
            job = self.jobs[job_id].copy()
            if job["status"] == "running":
                try:
                    job["progress"] = json.loads(
                        (Path(self.progress_dir.name) / job_id).read_bytes()
                    )
                except (OSError, ValueError):
                    # The worker may be starting or writing its next stage.
                    pass
            return job

    def start(self, task, params):
        with self.lock:
            if self.proc is not None:
                raise ValueError("已有作業正在執行，可先取消或等待完成。")
            python = Path(sys.executable)
            if python.name.lower() == "pythonw.exe":
                python = python.with_name("python.exe")
            env = {**os.environ, "PYTHONUTF8": "1", "POE2BRAIN_LOCAL_TERMS_ONLY": "1"}
            job_id = secrets.token_hex(12)
            env[PROGRESS_ENV] = str(Path(self.progress_dir.name) / job_id)
            if root := env.get("WORKSHOP_ROOT"):
                env["PYTHONPATH"] = os.pathsep.join(
                    [str(Path(root) / "runtime"), env.get("PYTHONPATH", "")]
                )
            proc = subprocess.Popen(
                [str(python), "-m", "poe2brain.desktop", "--worker"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.proc = proc
            self.jobs = {job_id: {"status": "running"}, **dict(list(self.jobs.items())[:1])}
            threading.Thread(
                target=self.collect, args=(job_id, proc, task, params), daemon=True
            ).start()
            return {"job_id": job_id}

    def collect(self, job_id, proc, task, params):
        try:
            out, err = proc.communicate(
                json.dumps({"web_task": task, "params": params}),
                timeout=4 if task == "tools/test" else 1200,
            )
            if proc.returncode:
                raise ValueError(err.strip()[-800:] or "背景作業已結束。")
            result = json.loads(out)
            if isinstance(result, dict) and result.get("error"):
                raise ValueError(result["error"])
            with self.lock:
                if self.jobs[job_id]["status"] != "running":
                    return
                if task == "character/analyse":
                    snapshot = save_character_report(result, params["source"])
                    if result.get("file"):
                        path = Path(result["file"])
                        directory = character_settings().get("directory")
                        remember_character(
                            directory
                            if directory and path.is_relative_to(directory)
                            else path.parent,
                            path,
                        )
                    result = present_snapshot(snapshot)
                self.jobs[job_id] = {"status": "done", "result": result}
        except Exception as exc:
            terminate(proc)
            proc.communicate()
            with self.lock:
                if self.jobs[job_id]["status"] == "running":
                    msg = "作業逾時。" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
                    self.jobs[job_id] = {"status": "error", "error": traditional(msg)}
        finally:
            with self.lock:
                if self.proc is proc:
                    self.proc = None
                (Path(self.progress_dir.name) / job_id).unlink(missing_ok=True)

    def cancel(self, job_id=None):
        with self.lock:
            for key, job in self.jobs.items():
                if job["status"] == "running" and job_id in (None, key):
                    job["status"] = "cancelled"
                    terminate(self.proc)
            return {"cancelled": True}


class Workshop:
    def __init__(self, page="dashboard"):
        self.token = secrets.token_urlsafe(32)
        self.page = page
        self.window = None
        self.jobs = Jobs()
        self.simulation = Simulation()
        self.lock = threading.Lock()
        self.prefs_file = get_cache_dir() / "desktop-web-prefs.json"
        try:
            self.prefs = json.loads(self.prefs_file.read_bytes())
            if not isinstance(self.prefs, dict):
                self.prefs = {}
        except (ValueError, OSError):
            self.prefs = {}

    def preferences(self, changes):
        with self.lock:
            prefs = {**self.prefs, **changes}
            self.prefs_file.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self.prefs_file.parent, delete=False) as f:
                f.write(json.dumps(prefs, ensure_ascii=False).encode())
            try:
                Path(f.name).replace(self.prefs_file)
            finally:
                Path(f.name).unlink(missing_ok=True)
            self.prefs = prefs
            return prefs

    def saves(self):
        settings = character_settings()
        directory = settings.get("directory", "")
        launcher = find_launcher(directory, settings.get("launcher", ""))
        return [str(p) for p in available_saves(directory, launcher)]

    def get(self, path, params):
        if path == "simulation":
            with self.lock:
                return self.simulation.snapshot()
        if path == "bootstrap":
            return dict(
                patch=POE2_PATCH,
                rules=rules_label(),
                prefs=self.prefs,
                page=self.page,
                engine=(get_pob2_paths().src_dir / "Launch.lua").is_file(),
                snapshot=present_snapshot(load_character_report()),
                sample=str(SAMPLE) if SAMPLE.is_file() else "",
                saves=self.saves(),
                slots=list(saved_slots()),
                reportSlot=REPORT_SLOT,
                guide=not load_skip_workshop_guide(),
                update=bool(os.getenv("WORKSHOP_ROOT")),
            )
        if path == "guide":
            return traditional(GUIDE.read_text(encoding="utf-8"))
        if path == "report":
            return load_character_report()
        if path.startswith("tree/geometry/"):
            return tree_geometry(path.removeprefix("tree/geometry/"))
        if path == "craft/pool":
            return craft_pool(params)
        if path == "craft/templates":
            from poe2brain.desktop_craft_templates import craft_templates

            return craft_templates(params)
        if path == "tools/catalogue":
            return tool_data(params)
        if path.startswith("jobs/"):
            return self.jobs.snapshot(path.removeprefix("jobs/"))
        raise KeyError(path)

    def pick(self, kind):
        import webview

        dialogs = getattr(webview, "FileDialog", None)
        if kind == "dir":
            choice = self.window.create_file_dialog(
                dialogs.FOLDER if dialogs else webview.FOLDER_DIALOG
            )
            if choice:
                remember_character(choice[0])
            return {"saves": self.saves()}
        filters = ("PoB2 (*.xml;*.build;*.txt)",)
        if kind == "launcher":
            filters = ("PoB2 (*.exe)",)
        mode = dialogs.OPEN if dialogs else webview.OPEN_DIALOG
        if kind == "save":
            mode = dialogs.SAVE if dialogs else webview.SAVE_DIALOG
        choice = self.window.create_file_dialog(mode, file_types=filters)
        path = Path(choice if isinstance(choice, str) else choice[0]) if choice else None
        if path and kind == "launcher":
            remember_launcher(path)
        if path and kind == "file" and path.suffix.lower() == ".txt":
            return {"source": path.read_text(encoding="utf-8-sig").strip()}
        return {"source": str(path) if path else ""}

    def post(self, path, p):
        if path in (
            "simulation/import",
            "simulation/use",
            "simulation/reveal",
            "simulation/reset",
            "simulation/base",
            "simulation/cancel_emotions",
        ):
            with self.lock:
                return self.simulation.update(path.split("/")[1], p)
        if path.startswith("market/"):
            from poe2brain.desktop_market import market_leagues, market_options, open_market

            if path == "market/options":
                return market_options(p["item"])
            if path == "market/leagues":
                return market_leagues()
            if path == "market/open":
                return open_market(p)
        if path in TASKS:
            return self.jobs.start(path, p)
        if path.startswith("jobs/") and path.endswith("/cancel"):
            return self.jobs.cancel(path.split("/")[1])
        if path == "prefs":
            if p.get("skipGuide"):
                save_skip_workshop_guide()
            changes = {}
            if p.get("theme") in ("obsidian", "parchment"):
                changes["theme"] = p["theme"]
            if "font" in p:
                changes["font"] = min(20, max(12, int(p["font"])))
            if "regexNotebook" in p and isinstance(p["regexNotebook"], dict):
                changes["regexNotebook"] = p["regexNotebook"]
            return self.preferences(changes)
        if path == "dialog/pick":
            return self.pick(p.get("kind"))
        if path == "tools/translate":
            return tool_data({"tab": "translate", **p})
        if path == "tools/regex":
            from poe2brain.toolbox_regex import (
                affix_pattern,
                divine_roll,
                expression,
                field_pattern,
            )

            if "divine" in p:
                return divine_roll(p["divine"])
            terms = [affix_pattern(text) for text in p.get("terms", [])]
            if p.get("field"):
                terms.append(
                    field_pattern(
                        p["field"], p.get("min", ""), p.get("max", ""), int(p.get("lang", 1))
                    )
                )
            return expression(terms, p.get("logic", "或"), p.get("exclude", False))
        raise KeyError(path)


class Handler(BaseHTTPRequestHandler):
    def __init__(self, app, *args):
        self.app = app
        super().__init__(*args)

    def log_message(self, *_):
        pass

    def reply(self, status, data, kind="application/json"):
        if kind == "application/json":
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header(
            "Content-Type", kind + ("; charset=utf-8" if kind.startswith("text/") else "")
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        url = urlsplit(self.path)
        try:
            if url.path.startswith("/api/"):
                if not secrets.compare_digest(
                    self.headers.get("X-Workshop-Token", ""), self.app.token
                ):
                    return self.reply(
                        HTTPStatus.UNAUTHORIZED, {"error": "授權已失效，請重新開啟工坊。"}
                    )
                path = url.path[5:]
                if self.command == "POST":
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 <= size <= 16 * 1024 * 1024:
                        return self.reply(413, {"error": "資料過大。"})
                    result = self.app.post(path, json.loads(self.rfile.read(size) or b"{}"))
                else:
                    result = self.app.get(path, {k: v[0] for k, v in parse_qs(url.query).items()})
                return self.reply(200, result)
            file = (STATIC / (url.path.lstrip("/") or "index.html")).resolve()
            if self.command != "GET" or not file.is_relative_to(STATIC) or not file.is_file():
                raise KeyError(url.path)
            kind = "text/javascript" if file.suffix == ".js" else mimetypes.guess_type(file)[0]
            self.reply(200, file.read_bytes(), kind or "application/octet-stream")
        except (ConnectionError, BrokenPipeError):
            pass
        except KeyError:
            self.reply(404, {"error": "找不到此資料。"})
        except Exception as exc:
            self.reply(400, {"error": traditional(str(exc))})

    do_GET = do_POST = dispatch


def _desktop_libraries():
    archive = REPO_ROOT / "desktop_lib.zip"
    if not archive.is_file():
        return REPO_ROOT / "desktop_lib"
    with archive.open("rb") as stream:
        revision = hashlib.file_digest(stream, "sha256").hexdigest()[:24]
    cache = get_cache_dir() / "webview"
    vendor = cache / revision
    if not vendor.is_dir():
        cache.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=cache) as temporary:
            staging = Path(temporary) / "lib"
            with zipfile.ZipFile(archive) as package:
                package.extractall(staging)
            try:
                staging.rename(vendor)
            except OSError:
                if not vendor.is_dir():  # A concurrent launch may have finished first.
                    raise
    return vendor


def run_desktop(page):
    vendor = _desktop_libraries()
    if vendor.is_dir() and str(vendor) not in sys.path:
        sys.path.append(str(vendor))
    try:
        import webview
        from webview.platforms import winforms
    except Exception as exc:
        raise RuntimeError(f"無法載入 WebView2 桌面元件。{exc}") from exc

    if winforms.renderer != "edgechromium":
        raise RuntimeError("缺少 Microsoft Edge WebView2 Runtime。")
    app = Workshop(page)
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, app)) as server:
        port = server.server_address[1]
        prefs = app.prefs
        window = app.window = webview.create_window(
            "流放工坊",
            f"http://127.0.0.1:{port}/index.html#{app.token}",
            width=prefs.get("width", 1440),
            height=prefs.get("height", 900),
            min_size=(720, 480),
            maximized=prefs.get("maximized", False),
            background_color="#0b0e12",
            text_select=True,
        )
        geometry = {}

        def resized(width, height):
            if not geometry.get("maximized", prefs.get("maximized", False)):
                geometry.update(width=width, height=height)

        window.events.resized += resized
        window.events.maximized += lambda: geometry.update(maximized=True)
        window.events.restored += lambda: geometry.update(maximized=False)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            webview.start(gui="edgechromium")
        except webview.WebViewException as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            server.shutdown()
            app.jobs.cancel()
            if geometry:
                app.preferences(geometry)
