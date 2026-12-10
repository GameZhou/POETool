# SPDX-License-Identifier: GPL-3.0-only
"""Exile Workshop portable entry point (GPL-3.0-only)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from tkinter import messagebox

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime"
sys.path.insert(0, str(RUNTIME))

import workshop_update  # noqa: E402


def _component_dir(state: dict, name: str, fallback_rel: str) -> Path:
    rel = state.get("components", {}).get(name, {}).get("path", fallback_rel)
    p = (ROOT / rel).resolve()
    if p.exists():
        return p
    return (ROOT / fallback_rel).resolve()


def _samefile(a: Path, b: Path) -> bool:
    try:
        return a.resolve().samefile(b.resolve())
    except Exception:
        return str(a.resolve()).lower() == str(b.resolve()).lower()


def _maybe_reexec(selected_python_dir: Path) -> None:
    if os.name != "nt":
        return
    target = selected_python_dir / "pythonw.exe"
    if not target.exists():
        return
    current = Path(sys.executable)
    if _samefile(current, target):
        return
    env = os.environ.copy()
    cmd = [str(target), "-E", "-s", str(Path(__file__).resolve()), *sys.argv[1:]]
    subprocess.Popen(cmd, cwd=ROOT, env=env)
    raise SystemExit(0)


def _configure_env(app_dir: Path, data_dir: Path, python_dir: Path, pob_dir: Path) -> None:
    os.environ.update(
        PYTHONHOME=str(python_dir),
        PYTHONPATH=str(app_dir / "src"),
        PYTHONNOUSERSITE="1",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        POE2BRAIN_POB2_DIR=str(pob_dir),
        WORKSHOP_ROOT=str(ROOT),
        WORKSHOP_DATA_DIR=str(data_dir),
    )
    sys.dont_write_bytecode = True
    sys.path.append(str(app_dir / "desktop_lib"))
    sys.path.insert(0, str(app_dir / "src"))
    sys.path.insert(0, str(RUNTIME))


def main():
    state = workshop_update.read_state(ROOT)
    app_dir = _component_dir(state, "app", ".")
    data_dir = _component_dir(state, "data", "data")
    python_dir = _component_dir(state, "python", "runtime/python")
    pob_dir = _component_dir(state, "pob", "runtime/pob2")

    _maybe_reexec(python_dir)
    _configure_env(app_dir, data_dir, python_dir, pob_dir)

    from poe2brain.config import get_cache_dir, get_pob2_paths

    paths = get_pob2_paths()
    if "--editor" in sys.argv:
        exe = next(paths.runtime_dir.glob("*Building-PoE2.exe"))
        subprocess.Popen([str(exe), str(paths.src_dir / "Launch.lua")], cwd=paths.runtime_dir)
        return

    locale = get_cache_dir() / "locale"
    locale.mkdir(parents=True, exist_ok=True)
    source_locale_dir = data_dir / "locale"
    if source_locale_dir.exists():
        for src in source_locale_dir.glob("*.json"):
            target = locale / src.name
            if not target.exists():
                with tempfile.NamedTemporaryFile(dir=locale, delete=False) as tmp:
                    with src.open("rb") as inp:
                        shutil.copyfileobj(inp, tmp)
                temp = Path(tmp.name)
                try:
                    temp.rename(target)
                except FileExistsError:
                    pass
                finally:
                    temp.unlink(missing_ok=True)

    from poe2brain.desktop import main as run

    run()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        messagebox.showerror("流放工坊", "启动失败。请先完整解压，再打开工坊。\n\n" + str(exc))
