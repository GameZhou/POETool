# SPDX-License-Identifier: GPL-3.0-only
"""Renewal budgets for the actual currencies, affix goals and starting item of a route."""

from collections import Counter, defaultdict
from dataclasses import replace

from poe2brain.crafting.pool import CraftingMod
from poe2brain.crafting.route_cost import absorption_values
from poe2brain.models.items import ItemRarity


def _chaos_attempt(pool, state, steps, specs):
    """Roll one/two expendable affixes in any order until done or a retained affix is lost.

    Factor the chain at the moment after removal. With two expendable affixes only one
    survivor determines the incoming roll pool, even after arbitrarily many misses.
    """
    names = steps[0]["currencies"]
    removed = {s["removed"] for s in steps}
    if (
        len(names) != 1
        or "Chaos Orb" not in names[0]
        or any(s["currencies"] != names for s in steps)
        or not 1 <= len(removed) <= 2
    ):
        return None
    editable = [m for m in state.mods if m.mod_id in removed and not m.fractured]
    if len(editable) != len(removed):
        return None
    locked = [m for m in state.mods if m.mod_id not in removed]
    protected = sum(not m.fractured for m in locked)
    n = len(editable) + protected
    floor = pool.resolve_lever(names[0]).min_mod_level_floor or 1
    classes = {}

    def group(m):
        targets = tuple(i for i, s in enumerate(specs) if m.mod_id in s.matching_mod_ids)
        signature = m.affix_side, tuple(sorted(m.families)), m.adds_tags, targets
        return classes.setdefault(signature, m)

    rows, hits = [], []
    states = [None]
    indices = {}

    def index(kept):
        if kept not in indices:
            indices[kept] = len(states)
            states.append(kept)
        return indices[kept]

    def remove(mods, mass, edges):
        for i in range(len(mods)):
            edges[index(mods[:i] + mods[i + 1 :])] += mass / n

    for kept in states:
        edges = defaultdict(float)
        success = 0.0
        if kept is None:
            remove(tuple(group(m) for m in editable), 1.0, edges)
        else:
            partial = replace(state, mods=[*locked, *kept])
            rolls = pool.eligible_pool(partial, target_rarity=ItemRarity.RARE, min_mod_level=floor)
            total = sum(w for _, w in rolls)
            if not total:
                return {"unavailable": "此状态没有可验证的混沌石词池。"}
            masses = Counter()
            for entry, weight in rolls:
                masses[group(CraftingMod.from_entry(entry))] += weight
            for mod, weight in masses.items():
                p = weight / total
                full = replace(partial, mods=[*partial.mods, mod])
                if all(s.is_satisfied_by(full) for s in specs):
                    success += p
                else:
                    remove((*kept, mod), p, edges)
        # A click is charged only before the next removal. Completion on the pending
        # roll costs nothing further. Both completion and collateral loss end this item.
        again = max(0.0, 1 - success)
        rows.append((again, success + again * protected / n, edges))
        hits.append(success)
    clicks = absorption_values(rows)
    probs = absorption_values(
        [(h, end, dest) for h, (_, end, dest) in zip(hits, rows, strict=True)]
    )
    if not clicks or not probs or probs[0] <= 0:
        return {"unavailable": "这套混沌石策略无法给出有限的达标期望。"}
    return {
        "success": min(1.0, probs[0]),
        "per_attempt": {names[0]: clicks[0]},
        "policy": "chaos",
        "protected": [m.mod_id for m in locked],
        "first_stop": protected / n,
    }


def _staged_attempt(pool, initial, steps, specs):
    """Follow the witness, accepting qualifying tiers and recomputing later pools.

    Off-route outcomes retire the item. A safe annulment restoring the exact prior
    state instead retries that stage. Each frontier entry is a probability mass on
    one surviving item's state, never a free reset to the original piece.
    """
    frontier = {tuple(initial.mods): 1.0}
    aliases = [m.mod_id for m in initial.mods]
    rarity = initial.rarity
    spend = Counter()
    repairs = {}
    for number, s in enumerate(steps, 1):
        names = s["currencies"]
        lever = pool.resolve_lever(names[0])
        omens = [pool.resolve_lever(name) for name in names[1:]]
        if s.get("chance") is None or "Omen of Greater Exaltation" in names:
            return {"unavailable": f"第 {number} 步缺少完整的结果权重，无法核算重试平均值。"}
        added = s.get("added")
        remove_at = aliases.index(s["removed"]) if s["removed"] else None
        wanted = next((g.matching_mod_ids for g in specs if g.label == s["goal"]), {added})
        next_rarity = rarity
        if "Transmutation" in lever.name:
            next_rarity = ItemRarity.MAGIC
        elif "Regal" in lever.name or lever.category == "essence":
            next_rarity = ItemRarity.RARE
        next_states = defaultdict(float)
        for mods, mass in frontier.items():
            state = replace(initial, mods=list(mods), rarity=rarity)
            side = next((o.omen_side_constraint for o in omens if o.omen_side_constraint), None)
            bare = list(mods)
            remove_p = 1.0
            if remove_at is not None:
                if lever.category == "bone" and state.has_abyss_mark:
                    indices = [i for i, m in enumerate(mods) if m.is_abyss_mark]
                else:
                    indices = pool._removable_indices(
                        state,
                        side_constraint=side,
                        only_desecrated="Omen of Light" in names,
                        whittling="Omen of Whittling" in names,
                    )
                if remove_at not in indices:
                    continue  # The retained tier no longer permits the specified removal: stop.
                remove_p = 1 / len(indices)
                bare.pop(remove_at)
            sub = replace(state, mods=bare, rarity=next_rarity)
            outcomes = []
            if not added:
                outcomes = [(None, remove_p)]
            elif lever.category in ("essence", "perfect_or_corrupted_essence", "alloy"):
                forced = pool._lookup_forced_mod_entry(state.base, lever)
                if forced and forced.mod_id in wanted:
                    outcomes = [(CraftingMod.from_entry(forced), remove_p)]
            elif lever.category == "bone":
                # Choose the best qualifying unveil offered. Differences of cumulative
                # three-choice probabilities give each retained tier's actual mass.
                check = pool.evaluate_action(state, set(wanted), lever.name, names[1:])
                prior, ids = 0.0, set()
                for entry in sorted(check.matching_tiers, key=lambda m: (m.display_tier, m.mod_id)):
                    ids.add(entry.mod_id)
                    p = pool.evaluate_action(state, ids, lever.name, names[1:]).hit_probability
                    outcomes.append((CraftingMod.from_entry(entry, is_desecrated=True), p - prior))
                    prior = p
            else:
                elig = pool.eligible_pool(
                    sub,
                    target_rarity=next_rarity,
                    min_mod_level=lever.min_mod_level_floor or 1,
                    side_constraint=None if remove_at is not None else side,
                    use_catalyst="Omen of Catalysing Exaltation" in names,
                )
                total = sum(w for _, w in elig)
                outcomes = [
                    (CraftingMod.from_entry(m), remove_p * w / total)
                    for m, w in elig
                    if m.mod_id in wanted and w > 0
                ]
            p = sum(prob for _, prob in outcomes)
            repair = []
            if p > 0 and remove_at is None and next_rarity == rarity and added:
                if all(m.fractured for m in mods):
                    repair = ["Orb of Annulment"]
                elif lever.category == "bone" and not state.has_desecrated:
                    repair = ["Orb of Annulment", "Omen of Light"]
            repeat = 1 / p if repair else 1.0
            for name in names:
                spend[name] += mass * repeat
            if repair and p < 1:
                repairs[number] = repair
                for name in repair:
                    spend[name] += mass * (1 - p) * repeat
            for mod, prob in outcomes:
                if prob > 0:
                    key = tuple(bare) + ((mod,) if mod else ())
                    next_states[key] += mass * repeat * prob
        frontier = next_states
        if remove_at is not None:
            aliases.pop(remove_at)
        if added:
            aliases.append(added)
        rarity = next_rarity
    success = sum(frontier.values())
    if success <= 0:
        return {"unavailable": "按所列停手与补救条件无法做成目标。"}
    return {
        "success": min(1.0, success),
        "per_attempt": dict(spend),
        "policy": "staged",
        "repairs": repairs,
    }


def equipped_budget(pool, state, steps, specs, market, *, materials_only=False):
    attempt = _chaos_attempt(pool, state, steps, specs) or _staged_attempt(
        pool, state, steps, specs
    )
    if "unavailable" in attempt:
        return attempt
    p = attempt["success"]
    units = {k: n / p for k, n in attempt["per_attempt"].items() if n > 0}
    base = {
        **attempt,
        "units": units,
        "replacements": (1 - p) / p,
    }
    if materials_only:
        return base
    quotes = market.get("prices", {})
    missing = sorted(units.keys() - quotes.keys())
    total = None if missing else sum(n * quotes[k] for k, n in units.items())
    rate = market.get("ex_per_chaos")
    return {
        **base,
        "expected_ex": total,
        "expected_chaos": total / rate if total is not None and rate else None,
        "missing_quotes": missing,
    }
