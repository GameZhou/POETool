# SPDX-License-Identifier: GPL-3.0-only
"""Prepare a private portable PoB2 for the user's Chinese PoeCharm launcher."""

import hashlib
import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from poe2brain.config import get_cache_dir


def is_poecharm(path):
    return bool(path and path.name.casefold() == "poecharm3.exe")


def prepare_poecharm(launcher, exe, src, manifest):
    # A single PoE2 entry keeps PoE1 and older trees out of the launcher's version list.
    key = hashlib.sha256()
    for asset in (launcher, exe, manifest, src / "Launch.lua"):
        key.update(f"{asset}|{asset.stat().st_mtime_ns}|{asset.stat().st_size}\n".encode())
    shim = Path(__file__).parent / "pob" / "lua" / "poecharm_open.lua"
    key.update(shim.read_bytes())
    cache = get_cache_dir() / "desktop-poecharm"
    profile = cache / key.hexdigest()[:20]
    program = profile / launcher.name
    if program.is_file():
        return program
    cache.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=cache) as tmp:
        stage = Path(tmp) / "portable"
        stage.mkdir()
        for dll in launcher.parent.glob("*.dll"):
            shutil.copy2(dll, stage)
        shutil.copy2(launcher, stage)
        for name in ("Bin", "Data"):
            folder = launcher.parent / name
            if folder.is_dir():
                shutil.copytree(folder, stage / name)
        settings = stage / "Data" / "Settings.conf"
        settings.parent.mkdir(exist_ok=True)
        settings.write_text("[PathOfBuilding]\nTranslateTL=zh-rCN\n", encoding="utf-8")
        pob = stage / "PathOfBuildingCommunity-PoE2"
        pob.mkdir()
        # Copy only program assets. Portable builds and account settings are user data.
        for folder in dict.fromkeys((exe.parent, src)):
            for item in folder.iterdir():
                if item.is_file() and item.suffix.lower() in (".dll", ".lua"):
                    shutil.copy2(item, pob)
                elif item.is_dir() and item.name in (
                    "Assets", "Classes", "Data", "Modules", "SimpleGraphic", "TreeData", "lua",
                ):
                    shutil.copytree(item, pob / item.name, dirs_exist_ok=True)
        shutil.copy2(exe, pob / "Path of Building-PoE2.exe")
        release = ET.parse(manifest)
        version = release.find("Version")
        if version is not None:
            version.attrib.setdefault("platform", "win32")
            version.attrib.setdefault("branch", "master")
        release.write(pob / "manifest.xml", encoding="utf-8", xml_declaration=True)
        # Preserve the upstream startup sequence, then open the exact file selected in the workshop.
        with (pob / "Launch.lua").open("ab") as entry:
            entry.write(b"\n" + shim.read_bytes())
        try:
            stage.rename(profile)
        except OSError:
            if not program.is_file():
                raise
    return program


def poecharm_environment(path, receipt=None):
    # The Win32 Lua runtime reads ANSI environment variables. Hex preserves UTF-8 paths.
    env = {**os.environ, "WORKSHOP_POB2_FILE_HEX": path.resolve().as_posix().encode().hex()}
    if receipt:
        env["WORKSHOP_POB2_RECEIPT_HEX"] = receipt.as_posix().encode().hex()
    return env


def invoke_poecharm_start(pid):
    """Invoke the private profile's single PoE2 launch button."""
    script = Path(__file__).with_name("poecharm_start.ps1")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.Popen(
        [
            str(powershell),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "& ([scriptblock]::Create([IO.File]::ReadAllText($env:WORKSHOP_POECHARM_SCRIPT)))",
        ],
        env={
            **os.environ,
            "WORKSHOP_POECHARM_PID": str(pid),
            "WORKSHOP_POECHARM_SCRIPT": str(script),
        },
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
