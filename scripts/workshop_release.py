# SPDX-License-Identifier: GPL-3.0-only
#!/usr/bin/env python3
"""
workshop_release.py

Build (and optionally publish) ExileWorkshop Windows release artifacts.

Usage:
  python scripts/workshop_release.py [--base ZIP] [--repo OWNER/REPO]
      [--channel-url URL] [--output DIR] [--notes TEXT]
      [--version YYYYMMDDHHMMSS] [--publish]

Notes:
- Build-only is default; no live publish unless --publish is provided.
- If --repo is omitted, resolve from WORKSHOP_RELEASE_REPO or .workshop-release.json.
- If no repo is available, --channel-url is required.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import glob
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass

FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)
DEFAULT_BASE_GLOB = "dist/*0.5.5*20261202.zip"
DEFAULT_OUTPUT = "dist/workshop-release"
DEFAULT_RUNTIME_BASE_ZIP = pathlib.Path("ExileWorkshop/build/runtime-base.zip")
DEFAULT_NOTES = "工坊程式更新"
SCHEMA_VERSION = 1

EXCLUDE_GLOBS = [
    "__pycache__/*",
    "*/__pycache__/*",
    "*.pyc",
    "*.pyo",
    ".env",
    ".env.*",
    "*/.env",
    "*/.env.*",
    "Settings.xml",
    "*/Settings.xml",
    "*.pem",
    "*.key",
    "*.pfx",
    "*.secret",
    "*.secrets",
]
EXCLUDE_PARTS = {
    ".git",
    ".github",
    ".idea",
    ".vscode",
    ".workshop-release.json",
}

DISALLOWED_REPO = "lifan-builds/poe2brain"


@dataclass
class Component:
    name: str
    zip_bytes: bytes
    sha256: str
    size: int
    url: str
    local_path: pathlib.Path


def log(msg: str) -> None:
    print(msg, flush=True)


def fail(msg: str, code: int = 2) -> None:
    print(f"ERROR: {msg}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def normalize_path(p: str) -> str:
    p = p.replace("\\", "/")
    if p.startswith("/") or any(i in (".", "..", "") for i in p.split("/")):
        raise ValueError(f"Invalid package member {p!r}")
    return p


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_bytes(path: pathlib.Path) -> bytes:
    with path.open("rb") as f:
        return f.read()


def write_bytes(path: pathlib.Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(data)


def is_excluded(rel: str) -> bool:
    rel = normalize_path(rel)
    if not rel:
        return True
    parts = rel.split("/")
    if any(part in EXCLUDE_PARTS for part in parts):
        return True
    for g in EXCLUDE_GLOBS:
        if fnmatch.fnmatch(rel, g):
            return True
    return False


def deterministic_zip_bytes(file_map: dict[str, bytes]) -> bytes:
    import io

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in sorted(file_map.keys()):
            n = normalize_path(rel)
            if not n or n.endswith("/"):
                continue
            zi = zipfile.ZipInfo(filename=n, date_time=FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (0o644 & 0xFFFF) << 16
            zf.writestr(zi, file_map[rel])
    return bio.getvalue()


def choose_default_base() -> pathlib.Path:
    localappdata = os.environ.get("LOCALAPPDATA")
    if localappdata:
        seed = pathlib.Path(localappdata) / DEFAULT_RUNTIME_BASE_ZIP
        if seed.is_file():
            return seed

    matches = sorted(glob.glob(DEFAULT_BASE_GLOB))
    if not matches:
        fail(
            f"找不到預設 base ZIP: {DEFAULT_BASE_GLOB}，"
            f"或 %LOCALAPPDATA%/{DEFAULT_RUNTIME_BASE_ZIP.as_posix()}"
        )
    return pathlib.Path(matches[-1])


def read_repo_from_local_config() -> str | None:
    p = pathlib.Path(".workshop-release.json")
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    repo = data.get("repo")
    if isinstance(repo, str) and repo.strip():
        return repo.strip()
    return None


def parse_repo(args_repo: str | None) -> str | None:
    repo = args_repo or os.environ.get("WORKSHOP_RELEASE_REPO") or read_repo_from_local_config()
    if repo:
        repo = repo.strip()
    return repo or None


def parse_version(v: str | None) -> int:
    if v:
        if not re.fullmatch(r"\d{14}", v):
            fail("--version 必須為 14 位數 UTC 時間格式 YYYYMMDDHHMMSS")
        return int(v)
    now = _dt.datetime.now(_dt.UTC)
    return int(now.strftime("%Y%m%d%H%M%S"))


def run(
    cmd: list[str],
    *,
    check: bool = True,
    retries: int = 0,
    cwd: pathlib.Path | None = None,
    capture_output: bool = True,
) -> subprocess.CompletedProcess:
    attempt = 0
    while True:
        attempt += 1
        try:
            cp = subprocess.run(
                cmd,
                cwd=str(cwd) if cwd else None,
                text=True,
                capture_output=capture_output,
                check=False,
            )
        except FileNotFoundError:
            fail(f"找不到命令: {cmd[0]}")
        if cp.returncode == 0:
            return cp
        if attempt > retries:
            if check:
                stderr = (cp.stderr or "").strip()
                stdout = (cp.stdout or "").strip()
                msg = f"命令失敗({cp.returncode}): {' '.join(cmd)}"
                if stderr:
                    msg += f"\nSTDERR: {stderr}"
                if stdout:
                    msg += f"\nSTDOUT: {stdout}"
                fail(msg)
            return cp
        time.sleep(1.2 * attempt)


def gh_exists() -> bool:
    return shutil.which("gh") is not None


def verify_repo_for_publish(repo: str) -> None:
    if repo.lower() == DISALLOWED_REPO:
        fail(f"拒絕發佈到上游倉庫: {DISALLOWED_REPO}")
    if not gh_exists():
        fail("需要先安裝 GitHub CLI (gh)")
    cp = run(
        ["gh", "repo", "view", repo, "--json", "nameWithOwner,isPrivate,viewerPermission"],
        retries=1,
    )
    try:
        j = json.loads(cp.stdout)
    except Exception:
        fail("無法解析 gh repo view 回應")
    if bool(j.get("isPrivate")):
        fail("不支援 private repo 發佈（更新器為匿名公用讀取）")
    perm = str(j.get("viewerPermission") or "").upper()
    if perm not in {"ADMIN", "MAINTAIN", "WRITE"}:
        fail(f"目前帳號對 {repo} 無寫入權限: {perm or 'UNKNOWN'}")


def read_json_file(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_file(path: pathlib.Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def get_previous_manifest(repo: str) -> tuple[dict | None, str]:
    """
    Returns: (manifest_or_none, status)
      status in {"ok", "empty", "error"}
    """
    if not gh_exists():
        return None, "error"
    cp = run(
        [
            "gh",
            "release",
            "list",
            "--repo",
            repo,
            "--limit",
            "20",
            "--json",
            "tagName,isDraft,publishedAt",
        ],
        check=False,
        retries=1,
    )
    if cp.returncode != 0:
        return None, "error"
    try:
        arr = json.loads(cp.stdout or "[]")
    except Exception:
        return None, "error"
    published = [x for x in arr if not x.get("isDraft")]
    if not published:
        return None, "empty"
    published.sort(key=lambda x: x.get("publishedAt") or "", reverse=True)
    tag = published[0].get("tagName")
    if not tag:
        return None, "error"
    with tempfile.TemporaryDirectory(prefix="workshop-prev-manifest-") as td:
        tdp = pathlib.Path(td)
        cp2 = run(
            [
                "gh",
                "release",
                "download",
                tag,
                "--repo",
                repo,
                "--pattern",
                "manifest.json",
                "--dir",
                str(tdp),
            ],
            check=False,
            retries=1,
        )
        if cp2.returncode != 0:
            return None, "error"
        mf = tdp / "manifest.json"
        if not mf.exists():
            return None, "error"
        try:
            return read_json_file(mf), "ok"
        except Exception:
            return None, "error"


def list_git_tracked_under(path_prefix: str) -> list[str] | None:
    cp = run(["git", "ls-files", path_prefix], check=False)
    if cp.returncode != 0:
        return None
    files = [normalize_path(x) for x in (cp.stdout or "").splitlines() if x.strip()]
    return files


def collect_files_from_fs(paths: Iterable[pathlib.Path], root: pathlib.Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for p in paths:
        if p.is_dir():
            for fp in p.rglob("*"):
                if not fp.is_file():
                    continue
                rel = normalize_path(fp.relative_to(root).as_posix())
                if is_excluded(rel):
                    continue
                out[rel] = load_bytes(fp)
        elif p.is_file():
            rel = normalize_path(p.relative_to(root).as_posix())
            if not is_excluded(rel):
                out[rel] = load_bytes(p)
    return out


def webview_runtime_files() -> dict[str, bytes]:
    """Bundle the locked Windows desktop dependencies alongside the versioned app."""
    from importlib.metadata import distribution

    from packaging.requirements import Requirement

    packages = ["pywebview"]
    visited = set()
    files = {}
    while packages:
        name = packages.pop()
        if name in visited:
            continue
        visited.add(name)
        dist = distribution(name)
        for entry in dist.files or ():
            rel = entry.as_posix()
            if ".." in entry.parts or is_excluded(rel):
                continue
            files[rel] = entry.locate().read_bytes()
        for dependency in dist.requires or ():
            req = Requirement(dependency)
            if req.marker is None or req.marker.evaluate({"extra": ""}):
                packages.append(req.name)
    if not any(k.endswith("-win_amd64.pyd") for k in files):
        fail("請使用工坊的 Windows x64 開發環境打包 WebView2。")
    # The original updater extracts into a long, versioned temporary directory.
    # Keep native-library paths out of that directory until the desktop starts.
    return {"desktop_lib.zip": deterministic_zip_bytes(files)}


def collect_app_files(repo_root: pathlib.Path) -> dict[str, bytes]:
    paths = [repo_root / "src", repo_root / "docs" / "zh" / "WORKSHOP_GUIDE.txt"]
    paths.extend(
        repo_root / name for name in ("ATTRIBUTION.md", "LICENSE", "README.md", "README_ZH.md")
    )
    paths.extend(
        repo_root / "scripts" / name
        for name in (
            "sync_gamedata.py",
            "sync_build_index.py",
            "sync_tw_crafting.py",
            "sync_tw_names.py",
        )
    )
    paths.append(repo_root / "benchmarks/fixtures/amazon_ice_shot_0_5_5.xml")
    return {**collect_files_from_fs(paths, repo_root), **webview_runtime_files()}


def split_base_zip(
    base_zip: pathlib.Path,
) -> tuple[dict[str, bytes], dict[str, bytes], dict[str, bytes], list[str], zipfile.ZipFile]:
    zf = zipfile.ZipFile(base_zip, "r")
    data_map: dict[str, bytes] = {}
    py_map: dict[str, bytes] = {}
    pob_map: dict[str, bytes] = {}
    rel_names: list[str] = []
    for info in zf.infolist():
        if info.is_dir():
            continue
        n = normalize_path(info.filename)
        if not n.startswith("ExileWorkshop/"):
            continue
        rel = n[len("ExileWorkshop/") :]
        rel_names.append(rel)
        if rel.startswith("data/"):
            key = rel[len("data/") :]
            if key:
                data_map[key] = zf.read(info)
        elif rel.startswith("runtime/python/"):
            key = rel[len("runtime/python/") :]
            if key:
                py_map[key] = zf.read(info)
        elif rel.startswith("runtime/pob2/"):
            key = rel[len("runtime/pob2/") :]
            if key:
                pob_map[key] = zf.read(info)
    return data_map, py_map, pob_map, rel_names, zf


def collect_local_data_overlay(repo_root: pathlib.Path) -> dict[str, bytes]:
    data_root = repo_root / "data"
    if not data_root.exists():
        return {}
    tracked = list_git_tracked_under("data")
    out: dict[str, bytes] = {}
    if tracked is not None and len(tracked) > 0:
        for rel in tracked:
            p = repo_root / rel
            if p.is_file():
                n = normalize_path(rel)
                if is_excluded(n):
                    continue
                key = normalize_path(pathlib.Path(n).relative_to("data").as_posix())
                out[key] = load_bytes(p)
        return out
    # fallback non-git
    for p in data_root.rglob("*"):
        if not p.is_file():
            continue
        rel = normalize_path(p.relative_to(repo_root).as_posix())
        if is_excluded(rel):
            continue
        key = normalize_path(p.relative_to(data_root).as_posix())
        out[key] = load_bytes(p)
    return out


def overlay_data(base_data: dict[str, bytes], local_data: dict[str, bytes]) -> dict[str, bytes]:
    merged = dict(base_data)
    if not local_data:
        return merged

    top_levels = set(k.split("/")[0] for k in local_data.keys() if k)
    if top_levels:
        for k in list(merged.keys()):
            t = k.split("/")[0] if k else ""
            if t in top_levels and k not in local_data:
                merged.pop(k, None)
    merged.update(local_data)
    return merged


def make_component(
    name: str,
    file_map: dict[str, bytes],
    output_dir: pathlib.Path,
    url: str,
) -> Component:
    z = deterministic_zip_bytes(file_map)
    d = sha256_bytes(z)
    fn = f"{name}-{d}.zip"
    path = output_dir / fn
    write_bytes(path, z)
    return Component(name=name, zip_bytes=z, sha256=d, size=len(z), url=url, local_path=path)


def make_bootstrap_files(repo_root: pathlib.Path) -> dict[str, bytes]:
    src = repo_root / "scripts" / "workshop_portable"
    out: dict[str, bytes] = {}
    start_pyw = src / "start.pyw"
    updater = src / "workshop_update.py"
    if not start_pyw.exists() or not updater.exists():
        fail("缺少 bootstrap 檔案: scripts/workshop_portable/start.pyw 或 workshop_update.py")
    out["runtime/start.pyw"] = load_bytes(start_pyw)
    out["runtime/workshop_update.py"] = load_bytes(updater)
    return out


def component_url(
    repo: str | None,
    version: int,
    channel_url: str,
    name: str,
    sha: str,
) -> str:
    if repo:
        return f"https://github.com/{repo}/releases/download/workshop-{version}/{name}-{sha}.zip"
    base = channel_url.rsplit("/", 1)[0]
    return f"{base}/components/{name}-{sha}.zip"


def create_migration_zip(
    output_path: pathlib.Path,
    migration_files: dict[str, bytes],
) -> bytes:
    z = deterministic_zip_bytes(migration_files)
    write_bytes(output_path, z)
    return z


def create_full_zip_from_base_and_overlay(
    base_zip_path: pathlib.Path,
    overlay_files: dict[str, bytes],
    out_zip_path: pathlib.Path,
) -> None:
    def skip_legacy_app_file(rel: str) -> bool:
        rel = normalize_path(rel)
        lower = rel.lower()
        if "/" not in rel and (lower.endswith(".html") or lower.endswith(".htm")):
            return True
        if rel.startswith("src/"):
            return True
        if rel.startswith("docs/"):
            return True
        if rel.startswith("scripts/"):
            return True
        return False

    with (
        zipfile.ZipFile(base_zip_path, "r") as inzip,
        zipfile.ZipFile(
            out_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
        ) as outzip,
    ):
        overlay_rel = {normalize_path(k): v for k, v in overlay_files.items()}

        base_files: list[str] = []
        for info in inzip.infolist():
            if info.is_dir():
                continue
            n = normalize_path(info.filename)
            if n.startswith("ExileWorkshop/"):
                rel = n[len("ExileWorkshop/") :]
                base_files.append(rel)
        base_files = [rel for rel in base_files if not skip_legacy_app_file(rel)]

        for rel in sorted(base_files):
            if rel in overlay_rel:
                continue
            src_name = f"ExileWorkshop/{rel}"
            data = inzip.read(src_name)
            zi = zipfile.ZipInfo(filename=src_name, date_time=FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (0o644 & 0xFFFF) << 16
            outzip.writestr(zi, data)

        for rel in sorted(overlay_rel.keys()):
            data = overlay_rel[rel]
            dst = f"ExileWorkshop/{normalize_path(rel)}"
            zi = zipfile.ZipInfo(filename=dst, date_time=FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (0o644 & 0xFFFF) << 16
            outzip.writestr(zi, data)


def build_release(args: argparse.Namespace) -> dict:
    repo_root = pathlib.Path(".").resolve()
    base_zip = pathlib.Path(args.base).resolve()
    if not base_zip.exists():
        fail(f"找不到 --base 檔案: {base_zip}")

    output_dir = pathlib.Path(args.output).resolve()
    comp_dir = output_dir / "components"
    output_dir.mkdir(parents=True, exist_ok=True)
    comp_dir.mkdir(parents=True, exist_ok=True)

    version = parse_version(args.version)
    repo = parse_repo(args.repo)
    channel_url = args.channel_url

    if not repo and not channel_url:
        fail("未提供 repo 時必須給 --channel-url")
    if repo and not channel_url:
        channel_url = f"https://github.com/{repo}/releases/latest/download/manifest.json"

    previous_manifest = None
    previous_status = "empty"
    if repo:
        previous_manifest, previous_status = get_previous_manifest(repo)
        if previous_status == "error" and args.publish:
            fail("無法讀取前次 manifest（網路/權限問題），已停止發佈")
        if previous_status == "error":
            log("警告：讀取前次 manifest 失敗，將視為首次本地建置")

    if previous_manifest and version <= previous_manifest["version"]:
        fail("版本必須高於目前已發佈版本")
    base_data, base_python, base_pob, _, legacy = split_base_zip(base_zip)
    legacy.close()

    local_data = collect_local_data_overlay(repo_root)
    merged_data = overlay_data(base_data, local_data)
    app_files = collect_app_files(repo_root)

    # legacy component hashes (from original base)
    legacy_data_digest = (
        sha256_bytes(deterministic_zip_bytes(base_data)) if base_data != merged_data else None
    )

    selected = {"app": app_files, "data": merged_data, "python": base_python, "pob": base_pob}
    replaced = set()
    for name, location in (("python", args.python_dir), ("pob", args.pob_dir)):
        if location:
            directory = pathlib.Path(location).resolve()
            marker = "pythonw.exe" if name == "python" else "PathOfBuilding-PoE2/src/Launch.lua"
            if not (directory / marker).is_file():
                fail(f"指定的 {name} 元件缺少 {marker}")
            current = collect_files_from_fs([directory], directory)
            if current != selected[name]:
                selected[name] = current
                replaced.add(name)

    temp_components: dict[str, Component] = {}
    for name, fmap in selected.items():
        tmp_url = component_url(repo, version, channel_url, name, "TEMP")
        c = make_component(name, fmap, comp_dir, tmp_url)
        c.url = component_url(repo, version, channel_url, name, c.sha256)
        temp_components[name] = c

    # URL reuse for unchanged components from previous manifest
    prev_components = (previous_manifest or {}).get("components", {}) if previous_manifest else {}
    changed_components: dict[str, Component] = {}
    components_manifest: dict[str, dict] = {}
    for name in ("app", "data", "python", "pob"):
        c = temp_components[name]
        prev = prev_components.get(name) if isinstance(prev_components, dict) else None
        if (
            isinstance(prev, dict)
            and prev.get("sha256") == c.sha256
            and isinstance(prev.get("url"), str)
        ):
            c.url = prev["url"]
        else:
            changed_components[name] = c
        components_manifest[name] = {
            "sha256": c.sha256,
            "size": c.size,
            "url": c.url,
        }

    # baseline + objects
    baseline_components: dict[str, dict] = {}
    migration_files: dict[str, bytes] = {}
    for name, comp in temp_components.items():
        location = {"data": "data", "python": "runtime/python", "pob": "runtime/pob2"}.get(name)
        if (
            not location
            or name in replaced
            or (name == "data" and legacy_data_digest not in (None, comp.sha256))
        ):
            location = f".workshop/objects/{name}-{comp.sha256}"
            for path, contents in selected[name].items():
                migration_files[f"{location}/{path}"] = contents
        baseline_components[name] = {"sha256": comp.sha256, "path": location}

    migration_files.update(make_bootstrap_files(repo_root))

    channel = {
        "url": channel_url,
        "baseline": {
            "version": version,
            "components": baseline_components,
        },
    }
    migration_files["workshop-channel.json"] = (
        json.dumps(channel, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")

    upgrade_zip_path = output_dir / "workshop-upgrade.zip"
    create_migration_zip(upgrade_zip_path, migration_files)

    full_zip_path = output_dir / "workshop-windows.zip"
    if args.refresh_installers or not args.publish or not (previous_manifest or {}).get("full_url"):
        create_full_zip_from_base_and_overlay(base_zip, migration_files, full_zip_path)

    # full/upgrade URL strategy (only first release uploads large files)
    release_tag = f"workshop-{version}"
    curr_full_url = (
        f"https://github.com/{repo}/releases/download/{release_tag}/workshop-windows.zip"
        if repo
        else ""
    )
    curr_upgrade_url = (
        f"https://github.com/{repo}/releases/download/{release_tag}/workshop-upgrade.zip"
        if repo
        else ""
    )

    prev_full_url = (previous_manifest or {}).get("full_url") if previous_manifest else None
    prev_upgrade_url = (previous_manifest or {}).get("upgrade_url") if previous_manifest else None

    upload_full = False
    upload_upgrade = False
    if repo:
        if args.refresh_installers:
            full_url = curr_full_url
            upgrade_url = curr_upgrade_url
            upload_full = True
            upload_upgrade = True
        else:
            if isinstance(prev_full_url, str) and prev_full_url.strip():
                full_url = prev_full_url
            else:
                full_url = curr_full_url
                upload_full = True
            if isinstance(prev_upgrade_url, str) and prev_upgrade_url.strip():
                upgrade_url = prev_upgrade_url
            else:
                upgrade_url = curr_upgrade_url
                upload_upgrade = True
    else:
        base = channel_url.rsplit("/", 1)[0]
        full_url = f"{base}/workshop-windows.zip"
        upgrade_url = f"{base}/workshop-upgrade.zip"

    manifest = {
        "schema": SCHEMA_VERSION,
        "version": version,
        "notes": args.notes,
        "components": components_manifest,
        "full_url": full_url,
        "upgrade_url": upgrade_url,
    }
    manifest_path = output_dir / "manifest.json"
    write_json_file(manifest_path, manifest)

    # Print troubleshooting
    log(f"[OK] base: {base_zip}")
    log(f"[OK] output: {output_dir}")
    log(f"[OK] manifest: {manifest_path}")
    log(f"[OK] full zip: {full_zip_path}")
    log(f"[OK] upgrade zip: {upgrade_zip_path}")
    for name in ("app", "data", "python", "pob"):
        c = temp_components[name]
        mark = "CHANGED" if name in changed_components else "REUSED"
        log(f"[{mark}] {name}: {c.local_path.name} size={c.size} sha256={c.sha256[:12]}...")

    return {
        "repo": repo,
        "version": version,
        "release_tag": release_tag,
        "manifest_path": manifest_path,
        "full_zip_path": full_zip_path,
        "upgrade_zip_path": upgrade_zip_path,
        "changed_components": changed_components,
        "upload_full": upload_full,
        "upload_upgrade": upload_upgrade,
    }


def publish_release(build_info: dict, notes: str) -> None:
    repo = build_info["repo"]
    if not repo:
        fail("沒有 repo，無法 --publish")
    verify_repo_for_publish(repo)

    tag = build_info["release_tag"]
    manifest_path: pathlib.Path = build_info["manifest_path"]
    full_zip_path: pathlib.Path = build_info["full_zip_path"]
    upgrade_zip_path: pathlib.Path = build_info["upgrade_zip_path"]
    changed_components: dict[str, Component] = build_info["changed_components"]
    upload_full = bool(build_info["upload_full"])
    upload_upgrade = bool(build_info["upload_upgrade"])

    # create draft first
    run(
        [
            "gh",
            "release",
            "create",
            tag,
            "--repo",
            repo,
            "--title",
            tag,
            "--notes",
            notes,
            "--draft",
        ],
        retries=1,
    )

    uploaded_any = False
    try:
        # changed components only
        for name in ("app", "data", "python", "pob"):
            c = changed_components.get(name)
            if not c:
                continue
            run(
                [
                    "gh",
                    "release",
                    "upload",
                    tag,
                    str(c.local_path),
                    "--repo",
                    repo,
                ],
                retries=2,
            )
            uploaded_any = True

        # fixed-name assets: only first release (or missing previous links)
        if upload_upgrade:
            run(
                [
                    "gh",
                    "release",
                    "upload",
                    tag,
                    f"{upgrade_zip_path}#workshop-upgrade.zip",
                    "--repo",
                    repo,
                ],
                retries=2,
            )
            uploaded_any = True
        if upload_full:
            run(
                [
                    "gh",
                    "release",
                    "upload",
                    tag,
                    f"{full_zip_path}#workshop-windows.zip",
                    "--repo",
                    repo,
                ],
                retries=2,
            )
            uploaded_any = True

        # manifest always
        run(
            [
                "gh",
                "release",
                "upload",
                tag,
                f"{manifest_path}#manifest.json",
                "--repo",
                repo,
                "--clobber",
            ],
            retries=2,
        )
        uploaded_any = True

        # publish and mark latest
        run(
            [
                "gh",
                "release",
                "edit",
                tag,
                "--repo",
                repo,
                "--draft=false",
                "--latest",
            ],
            retries=1,
        )
        log(f"[PUBLISHED] {repo} {tag}")
    except Exception:
        log("上傳未完成。請至 Releases 檢查草稿；已發佈版本仍可使用。")
        raise
    finally:
        if not uploaded_any:
            log("警告：未上傳任何資產。")


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Build/publish ExileWorkshop Windows release artifacts")
    p.add_argument(
        "--base",
        type=str,
        default=None,
        help=f"legacy original ZIP (default glob: {DEFAULT_BASE_GLOB})",
    )
    p.add_argument("--python-dir", help="更新時指定乾淨的可攜 Python 資料夾")
    p.add_argument("--pob-dir", help="更新時指定乾淨的 PoB 元件資料夾")
    p.add_argument("--repo", type=str, default=None, help="OWNER/REPO")
    p.add_argument(
        "--channel-url", type=str, default=None, help="channel manifest URL (required when no repo)"
    )
    p.add_argument(
        "--output",
        type=str,
        default=DEFAULT_OUTPUT,
        help=f"output directory (default: {DEFAULT_OUTPUT})",
    )
    p.add_argument("--notes", type=str, default=DEFAULT_NOTES, help="release notes / local notes")
    p.add_argument("--publish", action="store_true", help="actually publish via gh")
    p.add_argument(
        "--refresh-installers",
        action="store_true",
        help="always build/publish full+upgrade installers at current tag",
    )
    p.add_argument("--version", type=str, default=None, help="UTC version YYYYMMDDHHMMSS")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    if os.name == "nt" and not gh_exists() and os.environ.get("LOCALAPPDATA"):
        tools_dir = pathlib.Path(os.environ["LOCALAPPDATA"]) / "ExileWorkshop" / "tools"
        if (tools_dir / "gh.exe").is_file():
            os.environ["PATH"] = str(tools_dir) + os.pathsep + os.environ.get("PATH", "")
    args = parse_args(argv)

    if args.base is None:
        args.base = str(choose_default_base())

    if args.publish and not parse_repo(args.repo):
        fail("--publish 需要可用的 repo（--repo 或環境/設定）")

    if args.publish:
        verify_repo_for_publish(parse_repo(args.repo))
    build_info = build_release(args)

    if args.publish:
        publish_release(build_info, args.notes)
    else:
        log("已完成本地建置（未發佈）。如需發佈請加入 --publish。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
