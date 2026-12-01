# SPDX-License-Identifier: GPL-3.0-only
from copy import deepcopy

from poe2brain.crafting.equipped import equipped_plan
from poe2brain.desktop_results import equipped_sections


def ring():
    mods = [
        "Adds 33 to 59 Cold damage to Attacks",
        "Adds 6 to 110 Lightning damage to Attacks",
        "Adds 41 to 59 Fire damage to Attacks",
    ]
    return {
        "slot": "Ring 2",
        "rarity": "RARE",
        "baseName": "Breach Ring",
        "itemLevel": 81,
        "mods": [{"kind": "explicit", "text": s} for s in mods],
    }


def test_three_prefixes_start_from_equipped_ring_and_keep_prefixes(monkeypatch):
    monkeypatch.setattr("poe2brain.crafting.equipped.load_market", lambda: {})
    item = ring()
    before = deepcopy(item)
    result = equipped_plan(item, {"metric": "TotalEHP", "mods": ["#% to Cold Resistance"]})
    assert (result["prefix"], result["suffix"], result["reason"]) == (3, 0, "")
    assert len(result["plans"]) == 3
    simple = result["plans"][0]
    assert simple["steps"] and len(simple["keep"]) == 3
    for step in simple["steps"]:
        assert step["loss"] == 0 and not step["removed"] and step["cost"] is None
        assert "Chaos Orb" not in step["currencies"]
    assert item == before
    titles = [line for tag, line in equipped_sections(item, result, {}) if tag == "title"]
    assert all(level in titles for level in ("简单", "中等", "复杂"))


def test_locked_item_plans_use_separate_base_and_only_real_quotes(monkeypatch):
    monkeypatch.setattr(
        "poe2brain.crafting.equipped.load_market",
        lambda: {
            "league": "test",
            "prices": {"Orb of Transmutation": 0.25},
        },
    )
    item = {**ring(), "corrupted": True}
    result = equipped_plan(item, {"metric": "TotalEHP", "mods": ["#% to Cold Resistance"]})
    assert result["reason"] == "已腐化" and result["prefix"] == 0
    assert result["plans"][0]["steps"][0]["currencies"] == ["Orb of Transmutation"]
    assert result["plans"][0]["steps"][0]["cost"] == 0.25
    assert "note" in equipped_plan(item, {})
