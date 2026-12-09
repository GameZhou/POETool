# SPDX-License-Identifier: GPL-3.0-only
"""Build the 1.0 desktop preview from the installed 0.23.1 PoB seed.

The local PoB copy retains its MIT license. The Withered and Critical Weakness
changes are adapted from PathOfBuildingCommunity/PathOfBuilding-PoE2 PRs 2658
and 2659; bow skill changes follow PoE2DB's Version_1.0.0 notes.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.etree import ElementTree

from poe2brain.config import REPO_ROOT
from poe2brain.desktop_rules import PATCH_FILE, preview_runtime


def prepare():
    root = REPO_ROOT / ".workshop-dev"
    seed = root / "ExileWorkshop/runtime/pob2"
    target = preview_runtime()
    if (target / ".ready").is_file():
        return target
    manifest = seed / "PathOfBuilding-PoE2/manifest.xml"
    version = ElementTree.parse(manifest).find("Version")
    if version is None or version.get("number") != "0.23.1":
        raise ValueError("This preview requires the workshop's PoB 0.23.1 seed")
    with tempfile.TemporaryDirectory(dir=root) as temporary:
        stage = Path(temporary) / "pob2"
        shutil.copytree(seed, stage)
        repo = stage / "PathOfBuilding-PoE2"
        env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(stage)}
        subprocess.run(["git", "apply", "--check", str(PATCH_FILE)], cwd=repo, env=env, check=True)
        subprocess.run(["git", "apply", str(PATCH_FILE)], cwd=repo, env=env, check=True)
        (stage / ".ready").write_text(target.name, encoding="ascii")
        try:
            stage.rename(target)
        except OSError:
            if not (target / ".ready").is_file():
                raise
    return target


if __name__ == "__main__":
    print(prepare())
