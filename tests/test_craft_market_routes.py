# SPDX-License-Identifier: GPL-3.0-only
"""Route-level costs, market isolation and numerical stability."""

import pytest

from poe2brain.crafting import workshop
from poe2brain.crafting.route_cost import absorption_values
from poe2brain.desktop_results import craft_sections
from poe2brain.trade.craft_market import quotes_from_payloads, trading_leagues

WAND = "Metadata/Items/Weapons/OneHandWeapons/Wands/FourWand3"


def test_currency_cross_rate_and_market_isolation():
    core = {"primary": "divine", "rates": {"exalted": 400, "chaos": 20}}
    table = {
        "core": core,
        "items": [{"id": "regal", "name": "Regal Orb"}],
        "lines": [{"id": "regal", "primaryValue": 0.1}],
    }
    snapshot = quotes_from_payloads("A", {"Currency": table})
    assert snapshot["ex_per_chaos"] == 20
    assert snapshot["prices"]["Regal Orb"] / snapshot["ex_per_chaos"] == 2
    with pytest.raises(ValueError, match="汇率"):
        quotes_from_payloads("B", {"Essences": {}})
    rows = {
        "result": [
            {"realm": "poe2", "id": n} for n in ("Season", "HC Season", "Standard", "Hardcore")
        ]
    }
    assert trading_leagues(rows) == ["Season"]


def test_absorption_includes_failed_clicks_and_all_recovery_branches():
    # Five per attempt. Half fail and cost two to restore the initial state.
    assert absorption_values([(5, 0.5, {1: 0.5}), (2, 0.0, {0: 1.0})]) == pytest.approx([12, 14])
    assert absorption_values([(1, 1e-18, {0: 1.0})])[0] == pytest.approx(1e18)
    assert absorption_values([(1, 0.0, {0: 1.0})]) is None


def craft(**kw):
    return {
        "base": WAND,
        "ilvl": 82,
        "rarity": "rare",
        "mode": "plan",
        "initial": [None] * 6,
        "target": [None] * 5 + ["Intelligence8"],
        **kw,
    }


@pytest.mark.parametrize("omens", [[], ["Omen of Dextral Exaltation"]])
def test_expected_units_count_failed_clicks_and_repairs(monkeypatch, omens):
    monkeypatch.setattr(workshop.PolicyCosts, "chaos_repair", lambda self, ids: None)
    monkeypatch.setattr(
        workshop.CraftingPlanner,
        "_candidate_action_pairs",
        lambda self, state, targets: [("Exalted Orb", omens)],
    )
    result = workshop.calculate(craft())
    chance = result["steps"][0]["chance"]
    assert result["routes"][0]["once"] == dict.fromkeys(["Exalted Orb", *omens], 1)
    assert result["units"] == pytest.approx(
        {
            **dict.fromkeys(["Exalted Orb", *omens], 1 / chance),
            "Orb of Annulment": (1 - chance) / chance,
        }
    )
    assert "market" not in result and "expected_chaos" not in result
    assert "待报价" not in str(list(craft_sections(result)))


def test_isolated_chaos_rerolls_consume_only_the_reroll_currency(monkeypatch):
    monkeypatch.setattr(
        workshop.CraftingPlanner,
        "_candidate_action_pairs",
        lambda self, state, targets: [("Exalted Orb", [])],
    )
    result = workshop.calculate(craft())
    units = result["units"]
    chance = result["steps"][0]["chance"]
    with workshop.WorkshopPool() as pool:
        base = pool.bases()[WAND]
        options = pool.options(base, 82)
        state = workshop.CraftingState(base, 82, workshop.ItemRarity.RARE)
        goal = workshop.workshop_target(pool, base, options["Intelligence8"], 82)
        rows = pool.eligible_pool(
            state,
            target_rarity=state.rarity,
            min_mod_level=pool.resolve_lever("Perfect Chaos Orb").min_mod_level_floor,
        )
        hit = sum(w for m, w in rows if m.mod_id in goal.matching_mod_ids) / sum(w for _, w in rows)
    assert units == pytest.approx({"Exalted Orb": 1, "Perfect Chaos Orb": (1 - chance) / hit})


def test_zero_materials_and_one_click_odds():
    done = workshop.calculate(craft(initial=[None] * 5 + ["Intelligence8"]))
    assert done["complete"] and done["units"] == {} and not done["steps"]
    odds = workshop.calculate(craft(mode="odds"))
    assert odds["odds"] and all(a["once"] and "step_cost_exalted" not in a for a in odds["odds"])


def test_policy_shows_required_cleanup_before_reveal():
    data = workshop.calculate(
        craft(
            base="Metadata/Items/Amulets/FourAmuletB1c",
            rarity="normal",
            target=[
                "AbyssModAmuletAmanamuPrefixArmourFromEquippedBody",
                None,
                None,
                None,
                None,
                None,
            ],
        )
    )
    assert data["routes"]
    assert all(step["cleanup"]["currencies"] == ["Orb of Annulment"] for step in data["steps"][:2])
    assert data["steps"][-1]["guide"]["matched"] == 1
    rows = [text for tag, text in craft_sections(data) if tag == "recipe_action"]
    assert any("雜詞被移除" in text for text in rows)
    assert data["routes"][0]["once"]["Orb of Annulment"] == 2
