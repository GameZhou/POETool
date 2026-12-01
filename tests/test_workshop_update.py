import hashlib
import io
import json
import runpy
import zipfile
from pathlib import Path

import pytest


@pytest.fixture
def updater():
    path = Path(__file__).resolve().parents[1] / "scripts/workshop_portable/workshop_update.py"
    return runpy.run_path(str(path))


def test_failed_component_keeps_previous_version(tmp_path, monkeypatch, updater):
    baseline = {
        name: {"path": path, "sha256": "0" * 64}
        for name, path in {
            "app": ".",
            "data": "data",
            "python": "runtime/python",
            "pob": "runtime/pob2",
        }.items()
    }
    state = {"version": 1, "components": baseline}
    url = "https://example.org/manifest.json"
    (tmp_path / "workshop-channel.json").write_text(json.dumps({"url": url, "baseline": state}))
    contents = io.BytesIO()
    with zipfile.ZipFile(contents, "w") as archive:
        archive.writestr("src/poe2brain/desktop.py", "# replacement")
    payload = contents.getvalue()
    assets = {
        name: {"sha256": item["sha256"], "size": len(payload), "url": url}
        for name, item in baseline.items()
    }
    manifest = {"schema": 1, "version": 2, "notes": "", "components": assets}
    assets["app"]["sha256"] = "1" * 64

    def response(*args, **kwargs):
        stream = io.BytesIO(payload)
        stream.headers = {"Content-Length": str(len(payload))}
        return stream

    monkeypatch.setitem(updater["install"].__globals__, "_open_url", response)
    with pytest.raises(updater["UpdateError"], match="SHA256"):
        updater["install"](tmp_path, manifest, lambda *_: None)
    assert updater["read_state"](tmp_path) == state
    assets["app"]["sha256"] = hashlib.sha256(payload).hexdigest()
    updated = updater["install"](tmp_path, manifest, lambda *_: None)
    assert updated["version"] == 2
    assert updated["components"]["python"] == baseline["python"]
    assert (tmp_path / updated["components"]["app"]["path"] / "src/poe2brain/desktop.py").is_file()


def test_https_channel_requires_https_assets(updater):
    with pytest.raises(updater["UpdateError"]):
        updater["_validate_url"](
            "http://127.0.0.1/app.zip", allow_loopback_http=True, require_https=True
        )
