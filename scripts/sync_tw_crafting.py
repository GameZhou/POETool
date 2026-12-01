# SPDX-License-Identifier: GPL-3.0-only
"""Refresh the desktop client's PoE2DB Taiwan and patch-matched RePoE data."""

import json

from poe2brain.knowledge.crafting_sources import sync

if __name__ == "__main__":
    print(json.dumps(sync(), ensure_ascii=False, indent=2))
