# SPDX-License-Identifier: GPL-3.0-only
import random

import pytest

from poe2brain.desktop_simulation import catalogue, operation
from poe2brain.desktop_web import Workshop
from poe2brain.simulation_currency import data, recipes


@pytest.fixture
def app():
    w = Workshop()
    w.simulation.rng = random.Random(96)
    return w


def post(w, action, **args):
    return w.post("simulation/" + action, {"revision": w.simulation.revision, **args})


def gear(w, base, rarity="NORMAL", mods=(), **props):
    return post(
        w,
        "import",
        gear={
            "baseName": base,
            "itemLevel": 82,
            "rarity": rarity,
            "mods": [dict(kind="explicit", text=m) if isinstance(m, str) else m for m in mods],
            **props,
        },
    )


def use(w, name):
    return post(w, "use", id=next(k for k, lever in catalogue().items() if lever.name == name))


def reason(snapshot, name):
    return next(c["reason"] for c in snapshot["currencies"] if c["english"] == name)


def test_chance_omen_and_rebinding(app):
    start = gear(app, "Stellar Amulet")
    use(app, "Omen of Chance")
    outcome = use(app, "Orb of Chance")
    assert outcome["total"] == 2
    miss = post(app, "reveal", id="miss")
    assert miss["current"] == start["original"]
    use(app, "Orb of Chance")
    result = post(app, "reveal", id="unique")
    assert result["current"]["rarity"] == "unique" and result["current"]["mods"]
    post(app, "reset")
    use(app, "Omen of the Ancients")
    upgraded = use(app, "Orb of Chance")
    assert (
        upgraded["current"]["rarity"] == "unique"
        and upgraded["total"] == 2
        and not upgraded["pending"]
    )
    assert post(app, "reset")["current"] == start["original"]


def test_lock_caches_actual_future_value_and_spending(app):
    start = gear(app, "Topaz Ring")
    use(app, "Hinekora's Lock")
    first = use(app, "Orb of Transmutation")
    assert first["preview"]["rarity"] == "magic" and first["total"] == 1
    assert first["current"] == start["original"]
    other = use(app, "Orb of Alchemy")
    assert other["preview"]["rarity"] == "rare"
    again = use(app, "Orb of Transmutation")
    assert again["preview"] == first["preview"] and again["total"] == 1
    applied = use(app, "Orb of Transmutation")
    assert (
        applied["current"] == first["preview"] and applied["total"] == 2 and not applied["locked"]
    )


def test_gems_can_skip_socket_tiers_and_cannot_spend_at_cap(app):
    start = post(app, "import", raw="稀有度: 寶石\n火球\n--------\n等級: 12\n插槽: S S")
    assert start["current"]["gemLevel"] == 12 and reason(start, "Orb of Chance")
    assert use(app, "Perfect Jeweller's Orb")["current"]["gemSockets"] == 5
    assert reason(app.simulation.snapshot(), "Greater Jeweller's Orb")
    assert use(app, "Gemcutter's Prism")["current"]["quality"] == 5
    post(app, "import", raw="Rarity: Gem\nTriskelion Cascade\n--------\nLevel: 5\nSockets: S S")
    for level in range(8, 21):
        r = use(app, f"Thaumaturgic Flux (Level {level})")
        assert r["current"]["gemLevel"] == level and reason(r, f"Thaumaturgic Flux (Level {level})")
    post(app, "import", raw="Rarity: Gem\nFireball\n--------\nLevel: 20\n--------\nCorrupted")
    r = use(app, "Crystallised Corruption")
    assert r["total"] == 1 and (r["current"]["destroyed"] or "雙重腐化" in r["current"]["flags"])


def test_granted_skill_can_take_flux_and_jewellers(app):
    start = post(
        app,
        "import",
        raw=(
            "Rarity: Rare\nStorm Branch\nAttuned Wand\n--------\n"
            "Item Level: 82\n--------\nGrants Skill: Level 12 Mana Drain"
        ),
    )
    r = use(app, "Perfect Flux")
    assert "20" in str(r["current"]["mods"]) and reason(r, "Perfect Flux")
    assert use(app, "Greater Jeweller's Orb")["current"]["gemSockets"] == 4
    assert start["original"]["mods"] != r["current"]["mods"]


def test_extraction_and_identification(app):
    original = gear(
        app,
        "Warmonger Bow",
        "RARE",
        mods=["176% increased Physical Damage"],
        runeSockets=1,
        runes=["Iron Rune"],
        corrupted=True,
    )["original"]
    result = use(app, "Orb of Extraction")
    assert (
        result["current"]["destroyed"]
        and result["current"]["returned"]
        and result["original"] == original
    )
    gear(app, "Topaz Ring", "RARE", identified=False)
    assert reason(app.simulation.snapshot(), "Exalted Orb")
    result = use(app, "Scroll of Wisdom")
    assert not result["current"]["flags"] and len(result["current"]["mods"]) >= 4


def test_quality_and_known_imported_catalyst(app):
    gear(
        app,
        "Topaz Ring",
        "RARE",
        ["+110 to maximum Life"],
        quality=10,
        catalystType="Life Modifiers",
    )
    result = use(app, "Flesh Catalyst")
    assert result["current"]["quality"] == 11 and "111" in str(result["current"]["mods"])
    r = use(app, "Neural Catalyst")
    assert r["current"]["quality"] == 1 and "100" in str(r["current"]["mods"])
    gear(app, "Gold Ring", "UNIQUE", ["+10 to Dexterity"], title="Andvarius")
    for _ in range(10):
        result = use(app, "Adaptive Catalyst")
    assert "11" in str(result["current"]["mods"])
    gear(app, "Iron Greaves", "NORMAL", quality=20)
    r = use(app, "Vaal Armourer's Infuser")
    assert r["current"]["quality"] in (21, 22) and not r["current"]["flags"]
    assert reason(r, "Vaal Blacksmith's Infuser")


def test_flux_and_sacrifice(app):
    start = gear(app, "Topaz Ring", "RARE", ["+33% to Cold Resistance", "+100 to maximum Life"])
    result = use(app, "Blazing Flux")
    assert (
        start["original"] == result["original"]
        and "Fire Resistance" in app.simulation.current.state.mods[0].stat_text
    )
    assert reason(result, "Blazing Flux") and not reason(result, "Void Flux")
    gear(
        app,
        "Topaz Ring",
        "RARE",
        [dict(kind="enchant", text="+17% to Chaos Resistance"), "+100 to maximum Life"],
        corrupted=True,
    )
    r = use(app, "Kamasa's Orb of Sacrifice")
    assert not app.simulation.current.state.mods and r["total"] == 1
    assert int(app.simulation.current.fixed[0][1].split("%")[0]) >= 31


def test_jewel_and_amulet_emotions(app):
    gear(app, "Ruby", "NORMAL")
    use(app, "Orb of Alchemy")
    result = use(app, "Liquid Paranoia")
    assert sum("工藝" in k for k, _ in result["current"]["mods"]) == 1
    assert app.simulation.current.crafted
    recipe, passive = next(iter(recipes().items()))
    gear(app, "Stellar Amulet")
    use(app, recipe[0])
    cancelled = post(app, "cancel_emotions")
    assert not cancelled["emotions"] and cancelled["total"] == 0
    for n in recipe:
        result = use(app, n)
    assert result["total"] == 3 and not result["emotions"]
    assert any(passive in text for _, text in app.simulation.current.fixed)


def test_tablet_and_soul_core_branches(app):
    gear(app, "Abyss Tablet", "RARE")
    r = use(app, "Ancient Infuser")
    assert set(c["id"] for c in r["pending"]) == {"uses", "type", "mod", "destroy"}
    assert not r["current"]["flags"]
    assert "已腐化" in post(app, "reveal", id="type")["current"]["flags"]
    gear(app, "Soul Core of Opiloti", "CURRENCY")
    assert use(app, "Core Destabiliser")["total"] == 1
    assert post(app, "reveal", id="ancient")["current"]["base"]


def test_unveil_echo_putrefaction_and_breach_family(app):
    gear(app, "Topaz Ring")
    use(app, "Orb of Alchemy")
    r = use(app, "Altered Collarbone")
    assert any(c["id"].startswith("Breach:") for c in r["pending"])
    echo = use(app, "Omen of Abyssal Echoes")
    assert echo["pending"] != r["pending"] and reason(echo, "Omen of Abyssal Echoes")
    post(app, "reveal", id=echo["pending"][0]["id"])
    use(app, "Omen of Putrefaction")
    r = use(app, "Preserved Collarbone")
    while r["pending"]:
        r = post(app, "reveal", id=r["pending"][0]["id"])
    assert "已腐化" in r["current"]["flags"] and r["total"] == 5
    assert all(m.is_desecrated for m in app.simulation.current.state.mods)


def test_divine_omens_and_cultivation(app):
    gear(
        app,
        "Topaz Ring",
        "RARE",
        [dict(kind="implicit", text="+25% to Lightning Resistance"), "+100 to maximum Life"],
    )
    use(app, "Omen of the Blessed")
    r = use(app, "Divine Orb")
    assert "100" in r["current"]["mods"][-1][1]
    use(app, "Omen of Sanctification")
    assert "已聖化" in use(app, "Divine Orb")["current"]["flags"]
    unique = next(n for n in data()[0]["cultivated"] if n in data()[2])
    row = data()[2][unique]
    import json

    gear(
        app,
        row["base_type"],
        "UNIQUE",
        json.loads(row["explicits_json"]),
        title=unique,
        corrupted=True,
    )
    result = use(app, "Vaal Cultivation Orb")
    assert result["current"]["mods"] != result["original"]["mods"] and reason(
        result, "Vaal Cultivation Orb"
    )


def test_button_catalogue(app):
    state = gear(app, "Stellar Amulet")
    assert len(state["currencies"]) == 290
    outside = [lever for lever in catalogue().values() if not operation(lever)]
    assert len(outside) == 33
    for lever in outside:
        assert reason(state, lever.name)
        assert "缺少" not in reason(state, lever.name)
