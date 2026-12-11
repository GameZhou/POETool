# SPDX-License-Identifier: GPL-3.0-only
import json
import threading
import zipfile
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from poe2brain import desktop_web
from poe2brain.desktop_compare_data import provenance_comparison
from poe2brain.desktop_progress import PROGRESS_ENV, report_stage
from poe2brain.desktop_web import Handler, Workshop
from poe2brain.desktop_web_data import craft_pool, present_snapshot, tool_data


def test_portable_native_libraries_follow_the_active_app_version(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    monkeypatch.setattr(desktop_web, "REPO_ROOT", app)
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path / "cache"))
    assert desktop_web._desktop_libraries() == app / "desktop_lib"
    dll = "webview/lib/runtimes/win-x64/native/WebView2Loader.dll"
    with zipfile.ZipFile(app / "desktop_lib.zip", "w") as package:
        package.writestr(dll, b"first")
    first = desktop_web._desktop_libraries()
    assert (first / dll).read_bytes() == b"first"
    assert desktop_web._desktop_libraries() == first
    with zipfile.ZipFile(app / "desktop_lib.zip", "w") as package:
        package.writestr(dll, b"second")
    second = desktop_web._desktop_libraries()
    assert second != first and (second / dll).read_bytes() == b"second"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(Workshop, "saves", lambda _: [])
    app = Workshop()
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, app))
    runner = threading.Thread(target=server.serve_forever, daemon=True)
    runner.start()

    def request(path, payload=None, auth=True):
        connection = HTTPConnection(*server.server_address, timeout=8)
        headers = {"X-Workshop-Token": app.token} if auth else {}
        connection.request(
            "GET" if payload is None else "POST",
            path,
            json.dumps(payload) if payload is not None else None,
            headers,
        )
        reply = connection.getresponse()
        body = reply.read()
        connection.close()
        return reply.status, json.loads(body) if reply.headers["Content-Type"].startswith(
            "application/json"
        ) else body

    yield request
    server.shutdown()
    server.server_close()
    runner.join()


def test_local_shell_and_token(client):
    for url in ("/api/bootstrap", "/api/report", "/api/tree/geometry/0_5"):
        assert client(url, auth=False)[0] == 401
    assert client("/api/prefs", {"font": 20}, auth=False)[0] == 401
    assert b'lang="zh-Hant"' in client("/index.html")[1]
    assert client("/../desktop.py")[0] == 404
    status, data = client("/api/bootstrap")
    assert status == 200 and data["snapshot"] is None and data["guide"]
    assert data["sample"].endswith(".xml") and data["reportSlot"]


def test_preferences_regex_and_reference_data(client):
    status, prefs = client("/api/prefs", {"theme": "parchment", "font": 46, "skipGuide": True})
    assert status == 200 and prefs == {"theme": "parchment", "font": 20}
    assert client("/api/bootstrap")[1]["guide"] is False
    assert client("/api/tools/regex", {"terms": ["冰冷傷害"], "exclude": True}) == (
        200,
        '!"冰冷傷害"',
    )
    groups = client("/api/tools/catalogue?tab=groups")[1]
    assert any(key == "Bows" for key, _ in groups)
    gem = tool_data({"tab": "gems"})[0]
    assert len(gem) == 5 and gem[1]


def test_provenance_keeps_scopes_and_compounds_more():
    def mod(n, scope="Attack"):
        return dict(
            statName="Damage",
            modType="MORE",
            sourceType="Skill",
            sourceLabel="Test",
            flags=scope,
            value=n,
        )

    def side(mods):
        return {"sources": {"dps": {"modifiers": mods, "modifierCountTotal": len(mods)}}}

    result = provenance_comparison(side([mod(10), mod(20), mod(5, "Spell")]), side([mod(25)]))
    attack, spell = result["dps"]["rows"]
    assert (attack["left"], attack["right"]) == ("32%", "25%")
    assert attack["difference"].startswith("-7") and spell["right"] == "0%"
    assert result["dps"]["counts"] == [[3, 3], [1, 1]]


def test_old_snapshot_and_empty_slots():
    snapshot = present_snapshot(
        {"source": "saved.xml", "updated_at": "2026-01-01", "report": {"name": "舊角色"}}
    )
    assert snapshot["name"] == "舊角色" and not snapshot["gear"] and not snapshot["groups"]
    assert craft_pool({})


def test_craft_affix_types_keep_tier_ids_and_item_level_limits():
    base = next(row[0] for row in craft_pool({}) if row[2] == "Amber Amulet")
    lowest = "IncreasedMana1"
    pool = craft_pool({"base": base, "ilvl": 100})
    family = next(t for t in pool["types"] if [13, lowest] in t["tiers"])
    assert family["side"] == "prefix"
    assert [tier for tier, _ in family["tiers"]] == list(range(1, 14))
    assert "#" in family["name"] and "T1" not in family["name"]
    flat = [key for t in pool["types"] for _, key in t["tiers"]]
    assert len(flat) == len(set(flat)) == len(pool["options"])
    assert set(flat) == {row[0] for row in pool["options"]}

    low = craft_pool({"base": base, "ilvl": 1})
    available = next(t for t in low["types"] if [13, lowest] in t["tiers"])
    assert available["tiers"] == [[13, lowest]]
    eligible = craft_pool({"base": base, "ilvl": 100, "selected": lowest, "ids_only": "1"})
    assert not set(eligible).intersection(key for _, key in family["tiers"])


def test_worker_progress_is_optional_and_scoped_to_the_running_job(monkeypatch):
    jobs = desktop_web.Jobs()
    jobs.jobs = {"first": {"status": "running"}, "second": {"status": "running"}}
    progress_file = Path(jobs.progress_dir.name) / "first"
    monkeypatch.setenv(PROGRESS_ENV, str(progress_file))
    assert jobs.snapshot("first") == {"status": "running"}
    progress_file.write_text("{", encoding="utf-8")
    assert jobs.snapshot("first") == {"status": "running"}
    report_stage(1, 4, "比較輔助寶石")
    assert jobs.snapshot("first")["progress"] == {
        "completed": 1,
        "total": 4,
        "label": "比較輔助寶石",
    }
    assert "progress" not in jobs.snapshot("second")
    jobs.jobs["first"]["status"] = "cancelled"
    assert jobs.snapshot("first") == {"status": "cancelled"}


def test_failed_worker_retains_report(client):
    from time import monotonic, sleep

    _, job = client("/api/character/analyse", {"source": "missing-workshop-test.xml"})
    deadline = monotonic() + 15
    while monotonic() < deadline:
        _, progress = client("/api/jobs/" + job["job_id"])
        if progress["status"] != "running":
            break
        sleep(0.05)
    assert progress["status"] == "error"
    assert client("/api/report") == (200, None)
