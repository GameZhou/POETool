# SPDX-License-Identifier: GPL-3.0-only
"""Portable updater core for Exile Workshop."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path

_STATE_COMPONENTS = ("app", "data", "python", "pob")
_RESERVED_DEVICES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_PATH_RE = re.compile(
    r"^(?:\.|data|runtime/python|runtime/pob2|\.workshop/objects/[A-Za-z0-9_.-]+-[0-9a-f]{64})$"
)


class UpdateError(RuntimeError):
    pass


class _FileLock:
    def __init__(self, path: Path):
        self.path = path
        self.fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = self.path.open("a+b")
        self.fh.seek(0)
        self.fh.write(b"0")
        self.fh.flush()
        if os.name == "nt":
            import msvcrt

            self.fh.seek(0)
            msvcrt.locking(self.fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.fh is None:
            return
        if os.name == "nt":
            import msvcrt

            self.fh.seek(0)
            msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        self.fh.close()


def _is_sha256(v: str) -> bool:
    return isinstance(v, str) and bool(re.fullmatch(r"[0-9a-f]{64}", v))


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    h = host.strip("[]").lower()
    return h in {"localhost", "127.0.0.1", "::1"}


def _validate_url(url: str, *, allow_loopback_http: bool, require_https: bool) -> None:
    if not isinstance(url, str):
        raise UpdateError("URL must be string")
    p = urllib.parse.urlparse(url)
    if not p.scheme or not p.netloc:
        raise UpdateError("URL must be absolute")
    if p.username is not None or p.password is not None:
        raise UpdateError("Credentialed URL is not allowed")
    scheme = p.scheme.lower()
    if scheme == "https":
        return
    if scheme == "http" and not require_https and allow_loopback_http and _is_loopback(p.hostname):
        return
    if require_https:
        raise UpdateError("HTTPS downgrade rejected")
    raise UpdateError("Only HTTPS URL is allowed (except loopback HTTP)")


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        v = json.load(f)
    if not isinstance(v, dict):
        raise UpdateError(f"Invalid JSON object: {path}")
    return v


def _validate_state(state: dict, *, allow_legacy_paths: bool = True) -> dict:
    if not isinstance(state.get("version"), int) or state["version"] <= 0:
        raise UpdateError("State.version must be positive integer")
    comps = state.get("components")
    if not isinstance(comps, dict):
        raise UpdateError("State.components must be object")
    out = {"version": state["version"], "components": {}}
    for name in _STATE_COMPONENTS:
        item = comps.get(name)
        if not isinstance(item, dict):
            raise UpdateError(f"State component missing: {name}")
        sha = item.get("sha256")
        path = item.get("path")
        if not _is_sha256(sha):
            raise UpdateError(f"Invalid state sha256 for {name}")
        if not isinstance(path, str):
            raise UpdateError(f"Invalid state path for {name}")
        if allow_legacy_paths and _PATH_RE.fullmatch(path):
            pass
        elif path.startswith(".workshop/objects/") and _PATH_RE.fullmatch(path):
            pass
        else:
            raise UpdateError(f"Invalid state path for {name}: {path}")
        out["components"][name] = {"sha256": sha, "path": path}
    return out


def _load_channel(root: Path) -> tuple[str, dict]:
    channel = _read_json(root / "workshop-channel.json")
    if "url" not in channel or "baseline" not in channel:
        raise UpdateError("workshop-channel.json missing url/baseline")
    url = channel["url"]
    _validate_url(url, allow_loopback_http=True, require_https=False)
    baseline = _validate_state(channel["baseline"])
    return url, baseline


def read_state(root) -> dict:
    root = Path(root)
    _, baseline = _load_channel(root)
    active_path = root / ".workshop" / "active.json"
    if not active_path.exists():
        return baseline
    active = _validate_state(_read_json(active_path))
    if active["version"] < baseline["version"]:
        return baseline
    return active


def _open_url(url: str, *, require_https: bool):
    req = urllib.request.Request(url, headers={"User-Agent": "ExileWorkshop-Updater/1"})

    class SecureRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            _validate_url(newurl, allow_loopback_http=True, require_https=require_https)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return urllib.request.build_opener(SecureRedirect()).open(req, timeout=30)


def _fetch_manifest(url: str) -> dict:
    p = urllib.parse.urlparse(url)
    require_https = p.scheme.lower() == "https"
    with contextlib.closing(_open_url(url, require_https=require_https)) as resp:
        raw = resp.read(256 * 1024 + 1)
        if len(raw) > 256 * 1024:
            raise UpdateError("版本清單過大")
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise UpdateError(f"Manifest JSON parse failed: {e}") from e
    if not isinstance(data, dict):
        raise UpdateError("Manifest must be JSON object")
    return data


def _validate_manifest(manifest: dict, *, channel_url: str) -> dict:
    if manifest.get("schema") != 1:
        raise UpdateError("Manifest schema must be 1")
    if not isinstance(manifest.get("version"), int) or manifest["version"] <= 0:
        raise UpdateError("Manifest.version must be positive integer")
    if not isinstance(manifest.get("notes"), str):
        raise UpdateError("Manifest.notes must be string")
    comps = manifest.get("components")
    if not isinstance(comps, dict):
        raise UpdateError("Manifest.components must be object")
    if set(comps.keys()) != set(_STATE_COMPONENTS):
        raise UpdateError("Manifest.components must contain app/data/python/pob exactly")

    out = {
        "schema": 1,
        "version": manifest["version"],
        "notes": manifest["notes"],
        "components": {},
    }
    ch_scheme = urllib.parse.urlparse(channel_url).scheme.lower()
    require_https = ch_scheme == "https"
    for name in _STATE_COMPONENTS:
        item = comps[name]
        if not isinstance(item, dict):
            raise UpdateError(f"Manifest component invalid: {name}")
        sha = item.get("sha256")
        size = item.get("size")
        url = item.get("url")
        if not _is_sha256(sha):
            raise UpdateError(f"Manifest sha256 invalid: {name}")
        if not isinstance(size, int) or not 0 < size <= 2 * 1024**3:
            raise UpdateError(f"Manifest size invalid: {name}")
        _validate_url(url, allow_loopback_http=True, require_https=require_https)
        out["components"][name] = {"sha256": sha, "size": size, "url": url}
    return out


def check(root) -> dict:
    root = Path(root)
    channel_url, _ = _load_channel(root)
    manifest = _fetch_manifest(channel_url)
    return _validate_manifest(manifest, channel_url=channel_url)


def changed(root, manifest) -> list[str]:
    root = Path(root)
    channel_url, _ = _load_channel(root)
    manifest = _validate_manifest(manifest, channel_url=channel_url)
    state = read_state(root)
    out = []
    for name in _STATE_COMPONENTS:
        if state["components"][name]["sha256"] != manifest["components"][name]["sha256"]:
            out.append(name)
    return out


def _safe_member_path(name: str) -> list[str]:
    if "\x00" in name:
        raise UpdateError("Zip member contains NUL")
    n = name.replace("\\", "/")
    if n.startswith("/") or n.startswith("\\") or re.match(r"^[A-Za-z]:", n):
        raise UpdateError("Zip member absolute path is forbidden")
    parts = [p for p in n.split("/") if p]
    if not parts:
        return []
    for p in parts:
        if p in {".", ".."}:
            raise UpdateError("Zip path traversal detected")
        if ":" in p:
            raise UpdateError("Zip ADS/drive alias is forbidden")
        if p.endswith(" ") or p.endswith("."):
            raise UpdateError("Zip member trailing dot/space forbidden")
        base = p.split(".", 1)[0].upper()
        if base in _RESERVED_DEVICES:
            raise UpdateError("Zip member uses reserved device name")
    return parts


def _extract_zip_safe(zip_path: Path, dest: Path) -> None:
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > 100_000 or sum(i.file_size for i in infos) > 5 * 1024**3:
            raise UpdateError("元件超過解壓大小限制")
        seen = set()
        for zi in infos:
            parts = _safe_member_path(zi.filename)
            if not parts:
                continue
            mode = (zi.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise UpdateError("Zip symlink is forbidden")
            rel = "/".join(parts)
            key = rel.lower()
            if key in seen:
                raise UpdateError("Zip duplicate path (case-insensitive)")
            seen.add(key)
            out = dest.joinpath(*parts)
            resolved = out.resolve(strict=False)
            if dest not in resolved.parents and resolved != dest:
                raise UpdateError("Zip path escapes destination")

        for zi in infos:
            parts = _safe_member_path(zi.filename)
            if not parts:
                continue
            mode = (zi.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise UpdateError("Zip symlink is forbidden")
            out = dest.joinpath(*parts)
            if zi.is_dir():
                out.mkdir(parents=True, exist_ok=True)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(zi, "r") as src, out.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)


def _verify_component_dir(name: str, d: Path) -> None:
    if name == "app":
        ok = (d / "src" / "poe2brain" / "desktop.py").is_file()
    elif name == "data":
        ok = any(d.glob("poe2_*.sqlite"))
    elif name == "python":
        ok = (d / "pythonw.exe").is_file()
    elif name == "pob":
        ok = (d / "PathOfBuilding-PoE2" / "src" / "Launch.lua").is_file()
    else:
        ok = False
    if not ok:
        raise UpdateError(f"Component sanity check failed: {name}")


def _download_component(
    url: str,
    out_path: Path,
    *,
    expected_size: int,
    expected_sha256: str,
    on_chunk,
    require_https: bool,
) -> None:
    h = hashlib.sha256()
    received = 0
    with (
        contextlib.closing(_open_url(url, require_https=require_https)) as resp,
        out_path.open("wb") as f,
    ):
        cl = resp.headers.get("Content-Length")
        if cl is not None:
            try:
                clv = int(cl)
            except ValueError as e:
                raise UpdateError("Invalid Content-Length") from e
            if clv != expected_size:
                raise UpdateError("Content-Length mismatch")
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            received += len(chunk)
            if received > expected_size:
                raise UpdateError("Downloaded content exceeds declared size")
            h.update(chunk)
            f.write(chunk)
            on_chunk(len(chunk))
    if received != expected_size:
        raise UpdateError("Downloaded size mismatch")
    if h.hexdigest() != expected_sha256:
        raise UpdateError("Downloaded file SHA256 mismatch")


def _atomic_write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=path.parent) as tf:
        json.dump(obj, tf, ensure_ascii=False, separators=(",", ":"))
        tf.flush()
        os.fsync(tf.fileno())
        tmp = Path(tf.name)
    os.replace(tmp, path)


def install(root, manifest, progress):
    root = Path(root)
    channel_url, _ = _load_channel(root)
    manifest = _validate_manifest(manifest, channel_url=channel_url)
    require_https = urllib.parse.urlparse(channel_url).scheme.lower() == "https"

    lock_path = root / ".workshop" / "update.lock"
    with _FileLock(lock_path):
        current = read_state(root)
        delta = [
            n
            for n in _STATE_COMPONENTS
            if current["components"][n]["sha256"] != manifest["components"][n]["sha256"]
        ]

        if manifest["version"] < current["version"]:
            raise UpdateError("Downgrade is not allowed")
        if manifest["version"] == current["version"] and delta:
            raise UpdateError("Same version with different assets is not allowed")
        if manifest["version"] == current["version"] and not delta:
            progress(0, 0)
            return current

        total = sum(manifest["components"][n]["size"] for n in delta)
        received_total = 0
        progress(0, total)

        workshop_dir = root / ".workshop"
        objects_dir = workshop_dir / "objects"
        objects_dir.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory(dir=workshop_dir) as td:
            td_path = Path(td)
            zips: dict[str, Path] = {}
            for name in delta:
                info = manifest["components"][name]
                out_zip = td_path / f"{name}.zip"

                def _on_chunk(n: int):
                    nonlocal received_total
                    received_total += n
                    progress(received_total, total)

                _download_component(
                    info["url"],
                    out_zip,
                    expected_size=info["size"],
                    expected_sha256=info["sha256"],
                    on_chunk=_on_chunk,
                    require_https=require_https,
                )
                zips[name] = out_zip

            for name in delta:
                sha = manifest["components"][name]["sha256"]
                target = objects_dir / f"{name}-{sha}"
                if target.exists():
                    if not target.is_dir():
                        raise UpdateError(f"Existing object is not directory: {target}")
                    _verify_component_dir(name, target)
                    continue

                staging = objects_dir / f"{name}-{sha}.tmp-{uuid.uuid4().hex}"
                staging.mkdir(parents=False, exist_ok=False)
                try:
                    _extract_zip_safe(zips[name], staging)
                    _verify_component_dir(name, staging)
                    staging.rename(target)
                except Exception:
                    shutil.rmtree(staging, ignore_errors=True)
                    raise

        new_state = {"version": manifest["version"], "components": {}}
        for name in _STATE_COMPONENTS:
            sha = manifest["components"][name]["sha256"]
            if name in delta:
                rel = f".workshop/objects/{name}-{sha}"
            else:
                rel = current["components"][name]["path"]
            new_state["components"][name] = {"sha256": sha, "path": rel}

        _atomic_write_json(root / ".workshop" / "active.json", new_state)
        return new_state
