# SPDX-License-Identifier: GPL-3.0-only
from types import SimpleNamespace

import pytest

from poe2brain.crafting.equipped import equipped_plan
from poe2brain.crafting.follow import _staged_tail, assess, remaining_budget
from poe2brain.crafting.pool import CraftingState
from poe2brain.desktop_guidance import follow_lines
from poe2brain.desktop_priorities import Upgrade, shortlist
from poe2brain.models.items import ItemRarity


def test_shortlist_shares_currency_points_and_slots():
    options = [
        Upgrade("A", "", 20, 4, "support"),
        Upgrade("B", "", 19, 1, "support"),
        Upgrade("C", "", 18, 3, "ring"),
        Upgrade("D", "", 15, 0, "node1", 2, (1, 2)),
        Upgrade("E", "", 14, 0, "node2", 2, (2, 3)),
        Upgrade("F", "", 12, 0, "node3", 1, (4,)),
    ]
    assert [r.title for r in shortlist(options, 5, 4)] == ["B", "C", "D"]
    assert [r.title for r in shortlist(options, 3, 0)] == ["B"]
    assert shortlist(options, 0, 0) == []


def test_intermediate_cost_uses_original_checkpoint_only_after_losing_item():
    a = {"success": 0.5, "per_attempt": {"Chaos Orb": 2}, "first_stop": 0.25}
    original = {"success": 0.1, "units": {"Chaos Orb": 40}}
    b = remaining_budget(a, original, {}, [], 3)
    assert b["this_item"] == {"Chaos Orb": 2}
    assert b["units"] == {"Chaos Orb": 22}
    assert b["replacements"] == 5 and b["materials"] == 22 and b["total"] == 37
    r = {**b, "status": "继续", "currencies": ["Chaos Orb"], "reason": "继续洗。"}
    assert follow_lines(r, None, 36)[0][1] == "停手"
    assert follow_lines(r, None, 37)[0][1] == "继续"
    assert remaining_budget(a, original, {}, [], None)["total"] is None
    assert (
        remaining_budget({"success": 1, "per_attempt": {"Exalted Orb": 1}}, original, {}, [], None)[
            "total"
        ]
        is None
    )


def helmet_input():
    mods = [
        "+201 to Evasion Rating",
        "90% increased Evasion Rating",
        "+35% to Fire Resistance",
        "+45% to Lightning Resistance",
        "Gain Deflection Rating equal to 22% of Evasion Rating",
        "39% increased Evasion Rating",
        "+43 to maximum Life",
    ]
    item = {
        "slot": "Helmet",
        "rarity": "RARE",
        "itemLevel": 82,
        "baseName": "Freebooter Cap",
        "mods": [{"kind": "explicit", "text": m} for m in mods],
    }
    goals = {"metric": "TotalEHP", "mods": ["#% to Chaos Resistance", "#% to Fire Resistance"]}
    text = "Rarity: Rare\nGrim Shelter\nFreebooter Cap\n--------\nItem Level: 82\n--------\n"
    return item, goals, text + "\n".join(mods)


@pytest.fixture
def helmet(monkeypatch):
    market = {"league": "fixture", "prices": {"Chaos Orb": 1}, "ex_per_chaos": 1}
    monkeypatch.setattr("poe2brain.crafting.equipped.load_market", lambda: market)
    monkeypatch.setattr("poe2brain.crafting.follow.load_market", lambda _: market)
    item, goals, raw = helmet_input()
    return equipped_plan(item, goals)["plans"][1]["follow"], raw


def test_equipment_materials_and_follow_do_not_request_market(monkeypatch):
    from poe2brain.desktop_results import equipped_sections

    def forbidden(*args, **kwargs):
        pytest.fail("equipment upgrade attempted a market lookup")

    monkeypatch.setattr("poe2brain.crafting.equipped.load_market", forbidden)
    monkeypatch.setattr("poe2brain.crafting.follow.load_market", forbidden)
    item, goals, raw = helmet_input()
    result = equipped_plan(item, goals, materials_only=True)
    medium = result["plans"][1]
    units = medium["budget"]["units"]
    assert units and all(count > 0 for count in units.values())
    assert "expected_chaos" not in medium["budget"]
    report = list(equipped_sections(item, result, {}))
    assert "混沌石等值" not in str(report)
    follow = assess(medium["follow"], raw)
    assert "total" not in follow
    assert follow["units"] == pytest.approx(units)


def test_pasted_helmet_repeat_miss_lost_and_done(helmet):
    session, raw = helmet
    first = assess(session, raw)
    assert first["currencies"] == ["Chaos Orb"]
    assert first["materials"] == pytest.approx(session["original_budget"]["units"]["Chaos Orb"])
    wrong = raw.replace("+35% to Fire Resistance", "+35% to Cold Resistance")
    assert assess(session, wrong)["status"] == "继续"
    assert assess(session, wrong) == assess(session, wrong)
    one = raw.replace("+35% to Fire Resistance", "+43% to Fire Resistance")
    assert len(assess(session, one)["matched"]) == 1
    done = one.replace(
        "Gain Deflection Rating equal to 22% of Evasion Rating", "+24% to Chaos Resistance"
    )
    assert assess(session, done)["total"] == 0
    assert (
        assess(session, done.replace("+45% to Lightning Resistance", "+41% to Cold Resistance"))[
            "status"
        ]
        == "停手"
    )
    assert assess(session, raw + "\n--------\nCorrupted")["status"] == "停手"
    with pytest.raises(ValueError, match="物品等级"):
        assess(session, raw.replace("82", "81"))
    with pytest.raises(ValueError):
        assess(session, raw + "\nUnknown extra modifier")


def test_manual_follow_reuses_target_tiers(helmet):
    session, raw = helmet
    manual = {
        "base": session["base"],
        "ilvl": 82,
        "target": [None] * 3 + [session["target"][1], None, None],
    }
    assert (
        assess(manual, raw.replace("+35% to Fire Resistance", "+45% to Fire Resistance"))["status"]
        == "达标停手"
    )


def test_staged_checkpoint_accepts_better_tier_and_only_safe_cleanup():
    def mod(name, fractured=False):
        return SimpleNamespace(mod_id=name, fractured=fractured, is_desecrated=False)

    s1 = {"added": "T2", "removed": "", "currencies": ["Exalted Orb"], "goal": "A"}
    s2 = {"added": "B", "removed": "", "currencies": ["Exalted Orb"], "goal": "B"}
    session = {"initial": ["keep"], "rarity": "rare", "steps": [s1, s2]}
    specs = [SimpleNamespace(label="A", matching_mod_ids={"T1", "T2"})]
    state = CraftingState(None, 82, ItemRarity.RARE, [mod("keep"), mod("T1")])
    assert _staged_tail(session, state, specs)[1:] == ([s2], [])
    state.mods[1] = mod("miss")
    assert _staged_tail(session, state, specs)[0] is None
    state.mods[0] = mod("keep", fractured=True)
    prior, _, repair = _staged_tail(session, state, specs)
    assert repair == ["Orb of Annulment"] and len(prior.mods) == 1
