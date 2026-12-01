# SPDX-License-Identifier: GPL-3.0-only
import json
from pathlib import Path

import pytest

from poe2brain.desktop_character import (
    _scenario,
    analyse_character,
    available_saves,
    builds_directory,
    character_settings,
    find_launcher,
    import_character_xml,
    remember_character,
    remember_launcher,
    save_import_for_editing,
)
from poe2brain.desktop_results import sections
from poe2brain.pob.service import BuildService


def test_portable_builds_folder_and_remembered_character(tmp_path, monkeypatch):
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr("poe2brain.desktop_character.candidate_local_pob2_build_dirs", lambda: [])
    install = tmp_path / "PoeCharm3[version]" / "PoE2"
    builds = install / "Builds"
    nested = builds / "League"
    nested.mkdir(parents=True)
    launcher = install / "Path of Building-PoE2.exe"
    launcher.touch()
    path = nested / "Current.xml"
    path.write_text("<PathOfBuilding2/>")
    (builds / "Settings.xml").write_text("<PathOfBuilding2Settings/>")
    (builds / "PoE1.xml").write_text("<PathOfBuilding/>")
    (builds / "broken.xml").touch()
    assert builds_directory(launcher) == builds_directory(install.parent) == builds
    assert available_saves(str(install)) == [path]
    remember_character(builds, path)
    assert character_settings() == {"directory": str(builds), "file": str(path)}
    assert find_launcher(str(nested)) == launcher
    remember_launcher(launcher)
    remember_character(builds, path)
    assert character_settings()["launcher"] == str(launcher)
    assert available_saves(str(tmp_path / "other"), launcher) == [path]


def test_poecharm_opens_original_unicode_save_with_compatible_portable(tmp_path, monkeypatch):
    from poe2brain.config import get_pob2_paths
    from poe2brain.desktop_character import editor_command
    from poe2brain.desktop_poecharm import poecharm_environment

    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("POE2BRAIN_POB2_DIR", raising=False)
    charm = tmp_path / "PoeCharm3.exe"
    charm.touch()
    old = tmp_path / "PathOfBuildingCommunity-PoE2"
    (old / "TreeData/0_4").mkdir(parents=True)
    (old / "Launch.lua").touch()
    (old / "Path of Building-PoE2.exe").touch()
    settings = tmp_path / "Data/Settings.conf"
    settings.parent.mkdir()
    settings.write_text("original language choice")
    assert find_launcher(str(old)) == charm
    cached = get_pob2_paths()
    (cached.src_dir / "TreeData/0_5").mkdir(parents=True)
    cached.runtime_dir.mkdir()
    (cached.runtime_dir / "Path{space}of{space}Building-PoE2.exe").touch()
    (cached.src_dir / "Launch.lua").write_text("-- original")
    (cached.src_dir / "Settings.xml").write_text("private")
    manifest = "<PoBVersion><Version number='0.23.1'/></PoBVersion>"
    (cached.repo_dir / "manifest.xml").write_text(manifest)
    save = tmp_path / "冰霜 射擊.xml"
    save.write_text("<PathOfBuilding2><Tree><Spec treeVersion='0_5'/></Tree></PathOfBuilding2>")
    cmd = editor_command(charm, save)
    profile = Path(cmd[0]).parent
    pob = profile / old.name
    assert len(cmd) == 1 and (profile / charm.name).is_file()
    assert (pob / "TreeData/0_5").is_dir()
    assert (pob / "Path of Building-PoE2.exe").is_file()
    assert not (pob / "Settings.xml").exists()
    assert "zh-rCN" in (profile / "Data/Settings.conf").read_text()
    assert settings.read_text() == "original language choice"
    encoded = poecharm_environment(save)["WORKSHOP_POB2_FILE_HEX"]
    assert bytes.fromhex(encoded).decode() == save.as_posix()
    assert editor_command(charm, save) == cmd
    assert (cached.src_dir / "Launch.lua").read_text() == "-- original"


def test_cached_report_survives_restart_with_missing_source_and_failed_writes(
    tmp_path, monkeypatch
):
    import tkinter as tk

    from poe2brain import desktop
    from poe2brain.config import POE2_PATCH
    from poe2brain.desktop_character import load_character_report, save_character_report

    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    source = str(tmp_path / "已移走.xml")
    report = {
        "name": "測試角色",
        "saved": {},
        "file": source,
        "engine_patch": POE2_PATCH,
        "revision": "example",
        "equipment_build_code": "cached-build",
        "audit": {
            "raw_stats": {},
            "sustainable_pinnacle_stats": {},
            "stripped_flags": [],
            "hc_rip_risks": [],
        },
    }
    saved = save_character_report(report, source)
    with pytest.raises(ValueError):
        save_character_report({**report, "calculation_error": "失敗"}, source)
    with pytest.raises(TypeError):
        save_character_report({**report, "items": {object()}}, source)
    assert load_character_report() == saved
    assert set(tmp_path.iterdir()) == {tmp_path / "desktop-character-report.json"}
    monkeypatch.setattr(desktop, "read_character_save", lambda *_: pytest.fail("read live save"))
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda *a, **kw: pytest.fail("started worker"))
    try:
        app = desktop.Workshop()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    try:
        app.withdraw()
        app.update()
        assert app.last_data == report and app.last_audit_code == "cached-build"
        app.select_group("装备制作模拟")
        app.select_group("BD 分析与优化")
        app.select_action(["different.xml"])
        app.update()
        assert app.last_data == report and app.go.cget("text") == "更新"
    finally:
        app.close()
    (tmp_path / "desktop-character-report.json").write_text("{", encoding="utf-8")
    assert load_character_report() is None


def test_open_pob_uses_selected_program_and_working_directory(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from poe2brain.desktop import Workshop

    program = tmp_path / "PoB2 portable.exe"
    program.touch()
    popen = Mock()
    monkeypatch.setattr("poe2brain.desktop.subprocess.Popen", popen)
    form = Mock(launcher=program)
    form.inputs = [lambda: ""]
    Workshop.open_pob(form)
    popen.assert_called_once_with([str(program)], cwd=program.parent)
    save = tmp_path / "冰霜 射擊.xml"
    save.write_text("<PathOfBuilding2><Tree><Spec treeVersion='0_5'/></Tree></PathOfBuilding2>")
    (tmp_path / "Launch.lua").touch()
    (tmp_path / "TreeData" / "0_5").mkdir(parents=True)
    form.inputs = [lambda: str(save)]
    form.process = None
    form.analysis_history = {}
    Workshop.open_pob(form)
    args, kwargs = popen.call_args
    assert args[0][0] == str(program)
    assert args[0][-1] == save.as_posix()
    assert kwargs["cwd"] == tmp_path
    form.run.assert_not_called()
    form.inputs = [lambda: ""]
    program.unlink()
    form.choose_launcher.return_value = False
    Workshop.open_pob(form)
    form.choose_launcher.assert_called_once()
    assert popen.call_count == 2


def test_editable_import_preserves_xml_and_existing_edits(tmp_path, monkeypatch):
    import base64
    import zlib

    monkeypatch.setenv("POE2BRAIN_POB2_BUILDS_DIR", str(tmp_path))
    xml = '<PathOfBuilding2><Build level="80" className="Huntress"/></PathOfBuilding2>'
    code = base64.urlsafe_b64encode(zlib.compress(xml.encode())).decode()
    assert import_character_xml(code) == xml
    from types import SimpleNamespace
    from unittest.mock import Mock

    fetch = Mock(return_value=SimpleNamespace(pob_code=code))
    monkeypatch.setattr("poe2brain.ninja.service.NinjaBuildsService.fetch_character", fetch)
    link = "https://pobb.in/example"
    assert import_character_xml(link) == xml
    fetch.assert_called_once_with(link, load_into_pob=False)
    first = save_import_for_editing(xml)
    first.write_text("previous edits", encoding="utf-8")
    other = save_import_for_editing(xml)
    assert other != first and other.read_text(encoding="utf-8") == xml
    assert first.read_text(encoding="utf-8") == "previous edits"


def test_save_delta_survives_reanalysis_and_separates_builds():
    from types import SimpleNamespace

    from poe2brain.desktop import Workshop
    from poe2brain.desktop_results import _save_changes

    ui = SimpleNamespace(analysis_history={})
    for path, revision, dps in (
        ("one", "a", 100),
        ("two", "a", 99),
        ("one", "b", 125),
        ("one", "b", 125),
    ):
        ui.last_data = {"revision": revision}
        Workshop.compare_save(ui, path, {"combined_dps": dps})
    assert ui.last_data["previous_stats"] == {"combined_dps": 100}
    shown = dict(_save_changes(ui.last_data["previous_stats"], {"combined_dps": 125}))
    assert "+25" in shown["body"] and "+25.00%" in shown["body"]


def test_saved_stats_survive_recalculation_failure_and_refresh(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("engine offline")

    monkeypatch.setattr(BuildService, "load_build", fail)
    path = tmp_path / "role.xml"

    def write_save(life):
        path.write_text(
            f'<PathOfBuilding2><Build level="90" className="Mercenary">'
            f'<PlayerStat stat="Life" value="{life}"/>'
            '<PlayerStat stat="ChaosMaximumHitTaken" value="inf"/>'
            "</Build></PathOfBuilding2>",
            encoding="utf-8",
        )

    write_save(800)
    report = analyse_character(str(path))
    assert report["saved"]["Life"] == 800
    assert report["saved"]["ChaosMaximumHitTaken"] == "inf"
    json.dumps(report, allow_nan=False)
    shown = "\n".join(line for _, line in sections("pob audit", report))
    assert "PoB2 存档面板" in shown and "首领情境计算未完成" in shown
    write_save(900)
    assert analyse_character(str(path))["saved"]["Life"] == 900
    path.unlink()
    with pytest.raises(FileNotFoundError):
        analyse_character(str(path))


def test_damage_mix_weights_normals_and_crits_separately():
    row = _scenario(
        {
            "stats": {
                "CombinedDPS": 150,
                "CritChance": 25,
                "FireHitAverage": 60,
                "FireCritAverage": 180,
                "ColdHitAverage": 20,
                "ColdCritAverage": 40,
            },
            "config": {"input": {"enemyIsBoss": "Pinnacle"}},
        }
    )
    assert row["hit_types"]["Fire"] == 90
    assert row["hit_types"]["Cold"] == 25
    assert row["boss_preset"] == "Pinnacle"
