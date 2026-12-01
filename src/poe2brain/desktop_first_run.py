# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

from poe2brain.config import get_cache_dir

_SKIP_MARKER = "desktop-skip-startup-guide"


def load_skip_workshop_guide() -> bool:
    try:
        return (get_cache_dir() / _SKIP_MARKER).is_file()
    except OSError:
        return False


def save_skip_workshop_guide() -> None:
    path = get_cache_dir() / _SKIP_MARKER
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
