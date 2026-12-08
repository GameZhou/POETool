# SPDX-License-Identifier: GPL-3.0-only
import pytest

from poe2brain.desktop_results import sections, slot_dps_metric
from poe2brain.desktop_slots import comparison_files, comparison_pair, new_slot, saved_slots


def test_imported_reference_and_reopened_comparison(tmp_path, monkeypatch):
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    directory = tmp_path / "pob_slots"
    directory.mkdir()
    (directory / "demo.xml").touch()
    (directory / ".tmp_slot_partial.xml").touch()
    slots = saved_slots()
    assert list(slots) == ["demo"]
    assert comparison_pair(slots, imported="demo") == ["", "demo"]
    assert comparison_pair(slots, previous=["", "demo"]) == ["", "demo"]
    with pytest.raises(ValueError, match="左側"):
        comparison_files(["", "demo"])
    char = tmp_path / "目前 冰霜射擊.xml"
    char.touch()
    assert comparison_pair(slots, str(char), "demo") == [str(char), "demo"]
    (directory / "main.xml").touch()
    assert comparison_pair({"main": directory / "main.xml"}, str(char), "main") == [
        str(char),
        "main",
    ]
    assert comparison_pair(saved_slots()) == ["main", "demo"]
    assert comparison_files(["main", "demo"]) == [directory / "main.xml", directory / "demo.xml"]
    assert comparison_files([str(char), "demo"]) == [char, directory / "demo.xml"]
    with pytest.raises(ValueError, match="同一份"):
        comparison_files(["demo", str(directory / "demo.xml")])
    assert new_slot(saved_slots()) == "ref"
    (directory / "ref.xml").touch()
    assert new_slot(saved_slots()) == "ref-2"
    assert comparison_pair(saved_slots(), imported="demo", previous=["main", "ref"]) == [
        "main",
        "demo",
    ]


def test_import_summary_distinguishes_main_skill_from_full_dps():
    group = dict(
        index=1,
        enabled=True,
        includeInFullDPS=False,
        mainActiveSkillName="Ice Shot",
        gems=[dict(name="Ice Shot", isSupport=False, enabled=True, level=20, quality=21)],
    )
    data = dict(
        slot="demo",
        level=97,
        ascendancy_name="Amazon",
        main_skill="Ice Shot",
        combined_dps=237993.11,
        total_dps=237983.05,
        full_dps=0,
        items=[],
        tree={"allocatedNodeIds": [17548], "treeVersion": "0_5"},
        skills={"socketGroups": [group], "mainSocketGroup": 1},
    )
    assert slot_dps_metric(data) == ("主技能綜合 DPS", "combined_dps")
    summary = "\n".join(text for _, text in sections("pob load", data, "總覽"))
    assert "237,993.11" in summary and "1 組技能" in summary and "1 個天賦節點" in summary
    skills = "\n".join(text for _, text in sections("pob stats", data, "技能"))
    assert "主技能" in skills and "品質 21%" in skills
    group["includeInFullDPS"] = True
    assert slot_dps_metric(data) == ("完整 DPS", "full_dps")
