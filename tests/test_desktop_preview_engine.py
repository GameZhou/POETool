# SPDX-License-Identifier: GPL-3.0-only
"""Exercise the installed desktop preview through its normal PoB bridge."""

import xml.etree.ElementTree as ET

import pytest

from poe2brain.config import REPO_ROOT
from poe2brain.desktop_rules import activate_desktop_rules, preview_runtime
from poe2brain.pob.bridge import Pob2Bridge
from poe2brain.pob.service import BuildService


def test_preview_bows_and_debuffs(monkeypatch):
    if not (preview_runtime() / ".ready").is_file():
        pytest.skip("Local desktop preview runtime is not installed")
    monkeypatch.delenv("POE2BRAIN_DESKTOP_RULES", raising=False)
    monkeypatch.setenv("POE2BRAIN_POB2_DIR", "")
    monkeypatch.delenv("POE2BRAIN_POB_SOCKET", raising=False)
    activate_desktop_rules()
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:

        def load_gem(name, part=1):
            root = ET.parse(REPO_ROOT / "benchmarks/fixtures/amazon_ice_shot_0_5_5.xml")
            group = next(
                g for g in root.findall(".//SkillSet/Skill") if g[0].get("nameSpec") == "Ice Shot"
            )
            gem = group[0]
            key = name.replace(" ", "")
            gem.set("skillId", key + "Player")
            gem.set("gemId", "Metadata/Items/Gems/SkillGem" + key)
            gem.set("nameSpec", name)
            for tag in ("StatSetIndex", "StatSetCalcsIndex"):
                ET.SubElement(gem, tag, grantedEffect=gem.get("skillId"), index=str(part))
            service.load_build(ET.tostring(root.getroot(), encoding="unicode"))

        def stats(*fields):
            return service.bridge.call("get_stats", {"fields": list(fields)})["stats"]

        load_gem("Ice Shot")
        arrow = stats("ProjectileCount", "Speed")
        assert arrow["ProjectileCount"] == 3
        load_gem("Ice Shot", 2)
        assert stats("ProjectileCount")["ProjectileCount"] == 7
        load_gem("Lightning Arrow")
        assert stats("Speed")["Speed"] == pytest.approx(arrow["Speed"] / 0.90)

        def debuff_stacks(count, *, critical):
            values = {
                "customMods": (
                    "100% increased Critical Hit Chance\n"
                    "Enemies in your Presence gain Critical Weakness every second\n"
                    "100% chance to inflict Withered for 4 seconds on Hit"
                ),
                "conditionEnemyCriticalWeakness": critical,
                "enemyCriticalWeaknessStacks": count,
                "multiplierWitheredStackCount": count,
            }
            service.bridge.call("set_config", {"slot": "main", "values": values})
            return stats("CritChance", "FireDot", "TotalDPS", "ChaosHitAverage")

        load_gem("Ice Shot")
        base_crit = debuff_stacks(0, critical=True)["CritChance"]
        for count in (5, 10, 14):
            assert debuff_stacks(count, critical=True)["CritChance"] == base_crit + min(count, 10)
        load_gem("Flame Wall")
        fire_dot = debuff_stacks(0, critical=False)["FireDot"]
        assert fire_dot > 0
        for count in (5, 10, 14):
            assert debuff_stacks(count, critical=False)["FireDot"] == pytest.approx(
                fire_dot * (1 + min(count, 10) * 0.05)
            )
        load_gem("Essence Drain")
        chaos_hit = debuff_stacks(0, critical=False)["ChaosHitAverage"]
        assert chaos_hit > 0
        assert debuff_stacks(10, critical=False)["ChaosHitAverage"] == pytest.approx(chaos_hit)
