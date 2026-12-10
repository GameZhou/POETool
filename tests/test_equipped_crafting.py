# SPDX-License-Identifier: GPL-3.0-only
from copy import deepcopy

import pytest

from poe2brain.crafting.equipped import equipped_plan
from poe2brain.crafting.follow import assess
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


def test_quiver_promotion_counts_legal_fillers_and_follow_accepts_alternate_openings():
    item = {"itemLevel": 82, "baseName": "Primed Quiver", "rarity": "UNIQUE", "slot": "Weapon 2"}
    ranking = {
        "metric": "FullDPS",
        "mods": [
            "#% increased Damage with Bow Skills",
            "Increases and Reductions to Projectile Speed also apply to Damage with Bows",
            "#% increased Attack Speed",
        ],
    }
    result = equipped_plan(item, ranking, materials_only=True)
    medium = result["plans"][1]
    opening, augment, regal, bone = medium["checkpoints"]
    # Each first hit has weight 500. The open side on the resulting blue item differs.
    assert opening["chance"] == pytest.approx(1000 / 6951)
    assert len(opening["accept"]) == 2
    assert medium["magic_pair"] == pytest.approx(500 / 6951 * (500 / 4251 + 500 / 2700))
    assert [b["next"]["chance"] for b in medium["opening_branches"]] == pytest.approx(
        [500 / 4251, 500 / 2700]
    )
    assert 0 < augment["chance"] < 1 and regal["chance"] == 1 and regal["room"]
    assert medium["steps"][2]["chance"] == 1
    assert medium["follow"]["steps"][2]["chance"] < 0.02  # One specific PoB example.
    assert medium["stop_count"] == 2 and bone["bone"] and not bone["finish"]
    assert "7,025" not in str(list(equipped_sections(item, result, {})))

    def check(rarity, lines):
        name = "Test Quiver\nPrimed Quiver" if rarity == "Rare" else "Primed Quiver"
        raw = f"Rarity: {rarity}\n{name}\n--------\nItem Level: 82\n--------\n" + "\n".join(lines)
        return assess(medium["follow"], raw)

    bow, speed, junk = (
        "55% increased Damage with Bow Skills",
        "12% increased Attack Speed",
        "+6 to Dexterity",
    )
    assert check("Magic", [junk])["status"] == "停手"
    assert check("Magic", [bow, junk])["status"] == "停手"
    assert check("Magic", [speed])["currencies"] == ["Perfect Orb of Augmentation"]
    assert check("Magic", [bow, speed])["usable"]
    assert check("Rare", [bow, speed, junk])["currencies"] == ["Ancient Jawbone"]
    miss = check("Rare", [bow, speed, junk, "+11 to Accuracy Rating (desecrated)"])
    assert miss["status"] == "可选精修"
    assert miss["currencies"] == ["Orb of Annulment", "Omen of Light"]
    assert check("Rare", [bow, speed, junk, ranking["mods"][1]])["status"] == "达标停手"


def test_finishing_omens_filter_the_side_before_lowest_level_and_disallow_tied_keepers():
    from dataclasses import replace

    from poe2brain.crafting.checkpoints import finish_options
    from poe2brain.crafting.pool import CraftingMod, CraftingState
    from poe2brain.crafting.workshop import WorkshopPool, workshop_target
    from poe2brain.models.items import ItemRarity

    with WorkshopPool() as pool:
        base = next(b for b in pool.bases().values() if b.name == "Primed Quiver")
        options = pool.options(base, 82)
        entries = [m for m in options.values() if m.source_pool == "normal"]
        goal = next(m for m in entries if "Damage with Bow Skills" in m.stat_text)
        spec = workshop_target(pool, base, goal, 82)
        picked = []
        blocked = set(goal.families)
        for side in ("suffix", "prefix", "prefix"):
            m = next(
                m for m in entries if m.affix_side == side and not blocked.intersection(m.families)
            )
            picked.append(CraftingMod.from_entry(m))
            blocked.update(m.families)
        # The global lowest affix is protected. Only the lowest prefix may be replaced.
        keep_suffix, keep_prefix, junk = [
            replace(m, required_level=lvl) for m, lvl in zip(picked, (1, 70, 10), strict=True)
        ]
        state = CraftingState(base, 82, ItemRarity.RARE, [keep_suffix, keep_prefix, junk])
        locked = [keep_suffix.mod_id, keep_prefix.mod_id]
        rows = finish_options(pool, state, [spec], locked, options, {})
        assert [r["currencies"] for r in rows] == [
            ["Chaos Orb", "Omen of Sinistral Erasure", "Omen of Whittling"]
        ]
        assert len(rows[0]["removes"]) == 1 and rows[0]["price"] is None and rows[0]["chance"] > 0
        state.mods[1] = replace(keep_prefix, required_level=10)
        assert not finish_options(pool, state, [spec], locked, options, {})


def test_replace_quiver_search_requires_positive_whole_item_and_routes_on_new_base(monkeypatch):
    from poe2brain.models.builds import ItemUpgradeDiff
    from poe2brain.pob.service import BuildService

    profitable = True

    def compare(_service, texts, *, target_slot):
        return [
            ItemUpgradeDiff(
                equipment_slot=target_slot,
                candidate_item_text=raw,
                full_dps_delta=3
                if profitable
                and "Broadhead Quiver" in raw
                and "+1 to Level of all Projectile Skills" in raw
                else -60000,
            )
            for raw in texts
        ]

    monkeypatch.setattr(BuildService, "load_build", lambda *_: None)
    monkeypatch.setattr(BuildService, "diff_items_batch", compare)
    item = {
        "itemId": 1,
        "slot": "Weapon 2",
        "baseName": "Primed Quiver",
        "rarity": "RARE",
        "itemLevel": 82,
        "corrupted": True,
    }
    rank = {
        "metric": "FullDPS",
        "mods": ["#% increased Damage with Bow Skills", "# to Level of all Projectile Skills"],
    }
    xml = '<PathOfBuilding><Build level="95"/><Items><Item id="1"/></Items></PathOfBuilding>'
    plan = equipped_plan(item, rank, xml, materials_only=True)
    assert plan["search"]["bases"] > 1
    easy = plan["plans"][0]
    assert easy["base_name"] == easy["follow"]["base_name"] == "Broadhead Quiver"
    assert easy["diff"]["full_dps_delta"] == 3
    assert easy["opening_cost"]["bases"] > 1
    assert "basket_price" not in easy
    assert "开工底子" in str(list(equipped_sections(item, plan, {})))
    profitable = False
    neither = equipped_plan(item, rank, xml, materials_only=True)
    assert not any(r.get("follow") or r["steps"] for r in neither["plans"])
    assert "保留现装" in str(list(equipped_sections(item, neither, {})))


def test_gate_budget_counts_both_orders_and_follow_checks_implicit_only():
    from poe2brain.crafting.checkpoints import opening_cost
    from poe2brain.crafting.pool import CraftingState
    from poe2brain.crafting.workshop import WorkshopPool, workshop_target

    item = {"slot": "Weapon 2", "baseName": "Primed Quiver", "itemLevel": 82, "rarity": "UNIQUE"}
    rank = {
        "metric": "FullDPS",
        "mods": ["#% increased Damage with Bow Skills", "#% increased Attack Speed"],
    }
    plan = equipped_plan(item, rank, materials_only=True)["plans"][1]
    session = plan["follow"]
    with WorkshopPool() as pool:
        base = pool.bases()[session["base"]]
        options = pool.options(base, 82)
        specs = [workshop_target(pool, base, options[k], 82) for k in session["target"]]
        cost = opening_cost(pool, CraftingState(base, 82), specs, session["steps"])
    assert cost["chance"] == pytest.approx(plan["magic_pair"])
    assert cost["bases"] == pytest.approx(1 / plan["magic_pair"])
    assert sum(cost["units"].values()) > cost["bases"]
    session = {
        **session,
        "required_implicits": ["8% increased Attack Speed"],
        "allowed_implicits": ["8% increased Attack Speed", "9% increased Attack Speed"],
    }
    raw = (
        "Rarity: Rare\nTest\nPrimed Quiver\n--------\nItem Level: 82\n--------\n"
        "{Implicit Modifier}\n7% increased Attack Speed\n--------\n"
        "51% increased Damage with Bow Skills\n14% increased Attack Speed"
    )
    assert assess(session, raw)["status"] == "停手"
    assert assess(session, raw.replace("7%", "9%"))["status"] == "达标停手"
