# SPDX-License-Identifier: GPL-3.0-only
"""Select the installed local calculation profile for desktop workers."""

import hashlib
import os

from poe2brain.config import POE2_PATCH, REPO_ROOT, get_cache_dir

PATCH_FILE = REPO_ROOT / "scripts" / "pob2-1.0-preview.patch"
PROFILE = "1.0-preview"


def preview_runtime():
    revision = hashlib.sha256(PATCH_FILE.read_bytes()).hexdigest()[:16]
    return REPO_ROOT / ".workshop-dev" / f"pob2-{PROFILE}-{revision}"


def activate_desktop_rules():
    if os.environ.get("POE2BRAIN_DESKTOP_RULES") == "legacy":
        return
    if POE2_PATCH == "0.5.5" and PATCH_FILE.is_file():
        runtime = preview_runtime()
        if (runtime / ".ready").is_file():
            os.environ["POE2BRAIN_POB2_DIR"] = str(runtime)
            os.environ.pop("POE2BRAIN_POB_SOCKET", None)
            os.environ["POE2BRAIN_DESKTOP_RULES"] = PROFILE
            return
    if preview_enabled():
        raise RuntimeError("本機 1.0 預覽需要 0.5.5 資料及 prepare_desktop_preview.py 建立的引擎。")


def preview_enabled():
    return os.environ.get("POE2BRAIN_DESKTOP_RULES") == PROFILE


def rules_label():
    return f"1.0 預覽（基礎資料 {POE2_PATCH}）" if preview_enabled() else POE2_PATCH


def character_report_path():
    name = (
        f"desktop-character-report-{PROFILE}.json"
        if preview_enabled()
        else "desktop-character-report.json"
    )
    return get_cache_dir() / name
