# SPDX-License-Identifier: GPL-3.0-only
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from poe2brain import desktop_priorities
from poe2brain.pob.bridge import Pob2Bridge
from poe2brain.pob.service import BuildService

FIXTURE = Path(__file__).resolve().parents[1] / "benchmarks/fixtures/amazon_ice_shot_0_5_5.xml"


def mount_build(*, equipped=True, level=14, duplicate_enabled=True, extra_spirit=0):
    root = ET.parse(FIXTURE).getroot()
    skills = root.find("./Skills/SkillSet")
    group = next(g for g in skills if g.find("Gem[@skillId='RhoaMountPlayer']") is not None)
    group.set("enabled", "true" if duplicate_enabled else "false")
    group.set("includeInFullDPS", "true")
    group.findall("Gem")[1].set("quality", "7")
    group.findall("Gem")[2].set("enabled", "false")
    mount_index = list(skills).index(group) + 1
    root.find("Build").set("mainSocketGroup", str(mount_index))
    items = root.find("Items")
    amulet = ET.SubElement(items, "Item", id="999")
    amulet.text = (
        "Rarity: RARE\nTest Amulet\nAbsent Amulet\nImplicits: 1\n"
        f"Grants Skill: Level {level} Rhoa Mount"
    )
    if extra_spirit:
        amulet.text += f"\n+{extra_spirit} to Spirit"
    if equipped:
        items.find("ItemSet/Slot[@name='Amulet']").set("itemId", "999")
    return ET.tostring(root, encoding="unicode")


def mount_groups(snapshot):
    return [
        group
        for group in snapshot["skills"]["socketGroups"]
        if group["gems"] and group["gems"][0]["skillId"] == "RhoaMountPlayer"
    ]


def test_equipped_mount_keeps_supports_and_main_selection_after_reload():
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        service.load_build(mount_build())
        before = service.bridge.call("get_character_snapshot", {})
        ordinary, granted = mount_groups(before)
        assert granted["slot"] == "Amulet"
        supports = ordinary["gems"][1:]
        assert supports[0]["quality"] == 7 and not supports[1]["enabled"]
        assert service.bridge.call("reconcile_amulet_mount", {})["merged"]
        service.load_build(service.export_build(fmt="code"))
        assert not service.bridge.call("reconcile_amulet_mount", {})["merged"]
        after = service.bridge.call("get_character_snapshot", {})
        ordinary, granted = mount_groups(after)
        assert not ordinary["enabled"] and len(ordinary["gems"]) == 1
        assert granted["enabled"] and granted["includeInFullDPS"]
        assert granted["index"] == after["skills"]["mainSocketGroup"]
        assert granted["gems"][1:] == supports
        assert after["stats"]["SpiritUnreserved"] > before["stats"]["SpiritUnreserved"]


@pytest.mark.parametrize(
    "options", [{"equipped": False}, {"level": 18}, {"duplicate_enabled": False}]
)
def test_distinct_or_inactive_mounts_preserve_original_reservations(options):
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        service.load_build(mount_build(**options))
        before = service.bridge.call("get_character_snapshot", {})
        assert not service.bridge.call("reconcile_amulet_mount", {})["merged"]
        after = service.bridge.call("get_character_snapshot", {})
        assert mount_groups(after) == mount_groups(before)
        assert after["stats"]["SpiritUnreserved"] == before["stats"]["SpiritUnreserved"]


@pytest.mark.parametrize("same_quality", [True, False])
def test_partially_populated_mount_preserves_existing_supports(same_quality):
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        service.load_build(mount_build())
        root = ET.fromstring(service.export_build(fmt="xml"))
        ordinary, granted = [
            group
            for group in root.findall("./Skills/SkillSet/Skill")
            if group.find("Gem[@skillId='RhoaMountPlayer']") is not None
        ]
        support = ET.fromstring(ET.tostring(ordinary.findall("Gem")[1]))
        if not same_quality:
            support.set("quality", "2")
        granted.append(support)
        service.load_build(ET.tostring(root, encoding="unicode"))
        assert service.bridge.call("reconcile_amulet_mount", {})["merged"] == same_quality
        snapshot = service.bridge.call("get_character_snapshot", {})
        original, equipped = mount_groups(snapshot)
        assert original["enabled"] != same_quality
        assert len(equipped["gems"]) == (3 if same_quality else 2)
        assert equipped["gems"][1]["quality"] == (7 if same_quality else 2)


def test_old_report_ranks_candidates_from_reconciled_spirit(monkeypatch):
    report = {"equipment_build_code": mount_build(extra_spirit=69), "items": []}

    def check_baseline(service, snapshot, mapping, rows):
        assert snapshot["stats"]["SpiritUnreserved"] == 9
        live = service.bridge.call("get_character_snapshot", {})
        assert live["stats"]["SpiritUnreserved"] == 9
        assert mount_groups(live)[1]["enabled"]
        rows.append(desktop_priorities.Upgrade("candidate", "", 1, 0, "test"))

    monkeypatch.setattr(desktop_priorities, "_supports", check_baseline)
    ranked = desktop_priorities.priorities(report, "打首领", structured=True)
    assert [option["title"] for option in ranked["options"]] == ["candidate"]
    assert ranked["baseline"].endswith("+9。")
    assert not ranked["prerequisite"] and not ranked["notes"]
