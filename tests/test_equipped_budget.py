# SPDX-License-Identifier: GPL-3.0-only
from dataclasses import replace
from types import SimpleNamespace

import pytest

from poe2brain.crafting.equipped_budget import equipped_budget
from poe2brain.crafting.pool import CraftingMod, CraftingState
from poe2brain.desktop_results import _equipped_budget, _material_summary
from poe2brain.models.common import AffixSide
from poe2brain.models.items import ItemRarity


def entry(name):
    return SimpleNamespace(
        mod_id=name,
        mod_type=name,
        family_id=name,
        families=(name,),
        affix_side=AffixSide.SUFFIX,
        display_tier=1,
        required_level=1,
        stat_text=name,
        adds_tags=(),
        mod_tags=(),
        source_pool="normal",
    )


def target(name):
    return SimpleNamespace(
        label=name,
        matching_mod_ids={name},
        is_satisfied_by=lambda state: any(m.mod_id == name for m in state.mods),
    )


def step(currency, added, removed=""):
    return {
        "currencies": [currency],
        "goal": added,
        "removed": removed,
        "added": added,
        "chance": 0.5,
    }


class Pool:
    def __init__(self, roll):
        self.roll = roll

    def resolve_lever(self, name):
        return SimpleNamespace(name=name, category="orb", min_mod_level_floor=1)

    def eligible_pool(self, state, **_):
        return [(entry(name), weight) for name, weight in self.roll(state)]


def test_chaos_count_until_success_vs_until_stop():
    pool = Pool(lambda _: [("goal", 1), ("junk", 3)])
    state = CraftingState(
        None, 82, ItemRarity.RARE, [CraftingMod.from_entry(entry(k)) for k in ("keep", "old")]
    )
    market = {"prices": {"Chaos Orb": 3}, "ex_per_chaos": 3}
    budget = equipped_budget(
        pool, state, [step("Chaos Orb", "goal", "old")], [target("goal")], market
    )
    assert budget["success"] == pytest.approx(0.2)
    assert budget["per_attempt"]["Chaos Orb"] == pytest.approx(1.6)
    assert budget["units"]["Chaos Orb"] == pytest.approx(8)
    assert budget["replacements"] == pytest.approx(4)
    assert budget["first_stop"] == 0.5
    assert budget["expected_chaos"] == pytest.approx(8)
    summary = list(_material_summary({**budget, "once": {"Chaos Orb": 1}}))
    assert any(line.split("\t")[1:] == ["1", "8"] for tag, line in summary if tag == "material_row")
    assert any("底材，平均 4 件" in line for _, line in summary)
    assert any("平均用 1.6 颗" in line for _, line in _equipped_budget({"budget": budget}))


def test_chaos_accepts_both_orders_and_recomputes_blocked_families():
    def roll(state):
        return [(k, 1) for k in ("A", "B") if k not in state.blocked_families()]

    state = CraftingState(
        None,
        82,
        ItemRarity.RARE,
        [CraftingMod.from_entry(entry(k)) for k in ("keep", "old1", "old2")],
    )
    steps = [step("Chaos Orb", "A", "old1"), step("Chaos Orb", "B", "old2")]
    budget = equipped_budget(Pool(roll), state, steps, [target("A"), target("B")], {})
    assert budget["success"] == pytest.approx(1 / 3)
    assert budget["units"]["Chaos Orb"] == pytest.approx(6)
    assert budget["expected_chaos"] is None


def test_staged_budget_charges_late_clicks_only_when_reached():
    def roll(state):
        return [("A", 1), ("junk", 1)] if not state.mods else [("B", 1), ("junk", 3)]

    steps = [step("Orb of Transmutation", "A"), step("Regal Orb", "B")]
    budget = equipped_budget(
        Pool(roll), CraftingState(None, 82), steps, [target("A"), target("B")], {}
    )
    assert budget["success"] == pytest.approx(1 / 8)
    assert budget["units"] == {"Orb of Transmutation": 8, "Regal Orb": 4}
    assert budget["replacements"] == 7


def test_guaranteed_cleanup_retries_same_item_and_counts_annuls():
    state = CraftingState(
        None, 82, ItemRarity.RARE, [replace(CraftingMod.from_entry(entry("keep")), fractured=True)]
    )
    pool = Pool(lambda _: [("A", 1), ("junk", 3)])
    budget = equipped_budget(pool, state, [step("Exalted Orb", "A")], [target("A")], {})
    assert budget["success"] == 1 and budget["replacements"] == 0
    assert budget["units"] == {"Exalted Orb": 4, "Orb of Annulment": 3}
    assert budget["repairs"] == {1: ["Orb of Annulment"]}
    unknown = {**step("Unpublished Essence", "A"), "chance": None}
    result = equipped_budget(pool, state, [unknown], [target("A")], {})
    assert result.keys() == {"unavailable"}
