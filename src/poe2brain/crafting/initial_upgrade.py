# SPDX-License-Identifier: GPL-3.0-only
"""Compare reachable crafting outcomes against the entered item on the same PoB character."""

import math

from poe2brain.crafting.checkpoints import describe_steps
from poe2brain.crafting.equipped import _mid_roll, _shape, _targets, _tier_plan
from poe2brain.crafting.equipped_budget import equipped_budget
from poe2brain.crafting.planner import PriceBook
from poe2brain.crafting.pool import CraftingMod, _extract_all_roll_bounds
from poe2brain.crafting.workshop import mod_label, workshop_target
from poe2brain.models.items import ItemRarity
from poe2brain.pob.bridge import Pob2Bridge
from poe2brain.pob.service import BuildService


def _item_text(state):
    names = [state.base.name]
    if state.rarity == ItemRarity.RARE:
        names.insert(0, "Workshop candidate")
    implicit = [_mid_roll(t) for t in state.base.implicits]
    return "\n".join(
        [
            f"Rarity: {state.rarity.value.upper()}",
            *names,
            f"Item Level: {state.ilvl}",
            "Quality: 0",
            f"Implicits: {len(implicit)}",
            *implicit,
            *(_mid_roll(m.stat_text) for m in state.mods),
        ]
    )


def _replay(state, steps, options):
    result = state.clone()
    for step in steps:
        if removed := step.get("removed"):
            index = next(i for i, mod in enumerate(result.mods) if mod.mod_id == removed)
            if result.mods[index].fractured:
                raise ValueError("製作路線無法移除破裂詞綴。")
            result.mods.pop(index)
        if added := step.get("added"):
            result.mods.append(CraftingMod.from_entry(options[added]))
        currency = step["currencies"][0]
        if "Transmutation" in currency:
            result.rarity = ItemRarity.MAGIC
        elif "Regal" in currency or (result.rarity == ItemRarity.MAGIC and "Essence" in currency):
            result.rarity = ItemRarity.RARE
    return result


def recommend(pool, state, options, code, objective):
    if objective not in ("dps", "ehp"):
        raise ValueError("請選擇每秒傷害或有效生命。")
    if not state.mods:
        raise ValueError("請至少輸入一條初始詞綴。")
    if not code:
        raise ValueError("請先在角色分析載入角色。")
    metric = "FullDPS" if objective == "dps" else "TotalEHP"
    structural = PriceBook.build(
        {lv.name: 1 for lv in pool.list_levers()}, use_fallback_prices=False
    )
    labels = {mid: mod_label(mod) for mid, mod in options.items()}
    best = None
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        service.load_build(code)
        start_text = _item_text(state)
        first = service.diff_item(start_text)
        slot = first.equipment_slot
        if not slot:
            raise ValueError("找不到此基底可用的裝備欄位。")
        if slot in ("Weapon 1", "Weapon 2"):
            snapshot = service.bridge.call("get_character_snapshot", {"slot": "main"})
            if snapshot.get("weaponSet") == 2:
                slot += " Swap"
                first = service.diff_item(start_text, target_slot=slot)
        use_full = bool(first.full_dps_after or first.full_dps_before)

        def stats(diff, moment):
            return {
                "dps": getattr(diff, ("full_dps_" if use_full else "total_dps_") + moment),
                "ehp": getattr(diff, "total_ehp_" + moment),
            }

        before = stats(first, "after")
        result = {
            "initial_upgrade": True,
            "objective": objective,
            "slot": slot,
            "before": before,
            "after": before,
            "worn": stats(first, "before"),
            "compared": 0,
            "steps": [],
            "targets": [],
            "budget": {},
            "initial": [labels[m.mod_id] for m in state.mods],
        }
        # Derive trade weights from the entered item in this private PoB process.
        service.equip_item(start_text, target_slot=slot)
        ranking = service.compute_slot_trade_weights(slot, metric=metric, top_n=80)
        weights = {
            _shape(w.stat_label): w.weight
            for w in ranking.weights
            if w.weight > 0 and w.stat_id.startswith("explicit.")
        }
        groups = _targets(options, weights)

        def roll_score(group):
            size = max(
                (
                    sum(hi for _, hi in row) / len(row)
                    for m in group
                    if (row := _extract_all_roll_bounds(m.stat_text))
                ),
                default=1,
            )
            return weights[_shape(group[0].stat_text)] * size

        by_roll = sorted(groups, key=roll_score, reverse=True)
        # Sample alternate goal families as well as the three crafting difficulty policies.
        orders = [groups] if groups else []
        if by_roll != groups:
            orders.append(by_roll)
        for group in by_roll[1:5]:
            orders.append([group, *(g for g in by_roll if g is not group)])
        seen = set()
        for order in orders:
            for level in (1, 2, 3):
                goals, steps, keep = _tier_plan(
                    pool, state, order, level, False, weights, structural
                )
                if not steps:
                    continue
                candidate = _item_text(_replay(state, steps, options))
                if candidate in seen:
                    continue
                seen.add(candidate)
                difference = service.diff_item(candidate, target_slot=slot)
                after = stats(difference, "after")
                result["compared"] += 1
                if (
                    math.isfinite(after[objective])
                    and after[objective] > result["after"][objective]
                ):
                    result["after"] = after
                    best = goals, steps, keep, level
    if best is None:
        result["note"] = "在此基底與物品等級可驗證的路線中，未找到高於初始裝備的方案。"
        return result
    goals, steps, keep, level = best
    specs = [workshop_target(pool, state.base, goal, state.ilvl) for goal in goals]
    budget = equipped_budget(pool, state, steps, specs, {}, materials_only=True)
    follow = {
        "base": state.base.id,
        "ilvl": state.ilvl,
        "level": level,
        "rarity": state.rarity.value,
        "initial": [m.mod_id for m in state.mods],
        "fractures": [m.mod_id for m in state.mods if m.fractured],
        "desecrated": [m.mod_id for m in state.mods if m.is_desecrated],
        "protected": budget.get("protected", [m.mod_id for m in keep]),
        "target": [m.mod_id for m in goals],
        "steps": steps,
        "materials_only": True,
        "original_budget": {k: budget[k] for k in ("units", "success", "policy") if k in budget},
    }
    result.update(
        targets=[labels[g.mod_id] for g in goals],
        follow=follow,
        budget=budget,
        steps=[
            {**step, "removed": labels.get(step.get("removed"), ""), "guide": details}
            for step, details in zip(
                steps,
                describe_steps(pool, state, steps, specs, options, follow["protected"]),
                strict=True,
            )
        ],
    )
    return result
