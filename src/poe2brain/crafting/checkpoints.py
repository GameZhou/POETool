# SPDX-License-Identifier: GPL-3.0-only
"""Conditional instructions for making one equipped item, evaluated on its actual affixes."""

from dataclasses import replace

from poe2brain.crafting.pool import CraftingMod
from poe2brain.crafting.workshop import mod_label, route
from poe2brain.models.items import ItemRarity


def _after_rarity(state, lever):
    if "Transmutation" in lever.name:
        return ItemRarity.MAGIC
    if "Regal" in lever.name or lever.category == "essence":
        return ItemRarity.RARE
    return state.rarity


def room_for_goals(pool, state, missing):
    """Check the remaining rare slots, exclusive families and generated tags."""
    tags = state.effective_tags()
    families = state.blocked_families()
    for side, used, cap in (
        ("prefix", state.prefix_count, state.base.max_prefixes),
        ("suffix", state.suffix_count, state.base.max_suffixes),
    ):
        if used + sum(s.affix_side == side for s in missing) > cap:
            return False
    for spec in missing:
        if not any(
            not families.intersection(m.families)
            and (m.source_pool != "desecrated" or not state.has_desecrated)
            and (m.source_pool != "normal" or pool._is_tag_eligible(m, tags))
            for m in spec.matching_entries
        ):
            return False
    return True


def checkpoint(pool, state, specs, step):
    currency, *omens = step["currencies"]
    lever = pool.resolve_lever(currency)
    missing = [s for s in specs if not s.is_satisfied_by(state)]
    ids = set().union(*(s.matching_mod_ids for s in missing))
    rarity = _after_rarity(state, lever)
    promotion = rarity != state.rarity
    filler = step["added"] not in ids
    # A regal on a qualified magic item may roll any affix that leaves room for the goals.
    allow_filler = promotion and (
        filler or (rarity == ItemRarity.RARE and len(missing) < len(specs))
    )
    accepted_ids = set(ids)
    if allow_filler and lever.category != "essence":
        for mod, _ in pool.eligible_pool(state, target_rarity=rarity):
            trial = replace(state, mods=[*state.mods, CraftingMod.from_entry(mod)], rarity=rarity)
            if room_for_goals(pool, trial, [s for s in missing if not s.is_satisfied_by(trial)]):
                accepted_ids.add(mod.mod_id)
    result = pool.evaluate_action(state, accepted_ids, currency, omens)
    matches = {m.mod_id for m in result.matching_tiers}
    keep = []
    for spec in missing:
        eligible = [m for m in result.matching_tiers if m.mod_id in spec.matching_mod_ids]
        if eligible:
            weakest = max(eligible, key=lambda m: m.display_tier)
            keep.append(mod_label(weakest) if weakest.source_pool == "normal" else spec.label)
    gate = {
        "currencies": step["currencies"],
        "chance": result.hit_probability,
        "accept": keep,
        "room": bool(matches - ids) and allow_filler,
        "slots": {
            side: sum(s.affix_side == side for s in missing) for side in ("prefix", "suffix")
        },
        "matched": [s.label for s in specs if s not in missing],
        "example": step["example"],
        "rarity": state.rarity.value,
        "bone": lever.category == "bone",
    }
    basic = currency.removeprefix("Perfect ").removeprefix("Greater ")
    if basic != currency and not omens and lever.category == "orb":
        other = pool.evaluate_action(state, accepted_ids, basic)
        if other.hit_probability > 0:
            gate["basic"] = {
                "currency": basic,
                "chance": other.hit_probability,
                "accept": [
                    s.label
                    for s in missing
                    if any(m.mod_id in s.matching_mod_ids for m in other.matching_tiers)
                ],
            }
    return gate


def opening_branches(pool, state, specs, first, prices, level):
    """Show the next action for each qualifying first affix family on a white base."""
    if state.rarity != ItemRarity.NORMAL or len(specs) < 2:
        return []
    return _addition_branches(pool, state, specs, first, prices, level)


def _addition_branches(pool, state, specs, first, prices, level, *, alternatives_only=False):
    ids = set().union(*(s.matching_mod_ids for s in specs))
    currency = first["currencies"][0]
    rarity = _after_rarity(state, pool.resolve_lever(currency))
    result = pool.evaluate_action(state, ids, currency, first["currencies"][1:])
    branches = []
    for spec in specs:
        if spec.is_satisfied_by(state) or (
            alternatives_only and first.get("added") in spec.matching_mod_ids
        ):
            continue
        hits = [m for m in result.matching_tiers if m.mod_id in spec.matching_mod_ids]
        if not hits:
            continue
        sample = max(hits, key=lambda m: m.weight)
        trial = replace(state, mods=[*state.mods, CraftingMod.from_entry(sample)], rarity=rarity)
        tail = route(pool, trial, specs, prices, difficulty=level, add_only=True)
        branches.append(
            {
                "hit": mod_label(sample),
                "next": checkpoint(pool, trial, specs, tail[0])
                if tail and tail[0]["chance"] is not None
                else None,
            }
        )
    return branches


def two_mod_magic_odds(pool, state, specs, steps):
    if state.rarity != ItemRarity.NORMAL or len(steps) < 2:
        return None
    first, second = [s["currencies"][0] for s in steps[:2]]
    if "Transmutation" not in first or "Augmentation" not in second:
        return None
    ids = set().union(*(s.matching_mod_ids for s in specs))
    floor = pool.resolve_lever(first).min_mod_level_floor or 1
    if any(s.get("added") not in ids for s in steps[:2]):
        return None
    omens = [pool.resolve_lever(n) for n in steps[0]["currencies"][1:]]
    side = next((o.omen_side_constraint for o in omens if o.omen_side_constraint), None)
    rolls = pool.eligible_pool(
        state, target_rarity=ItemRarity.MAGIC, min_mod_level=floor, side_constraint=side
    )
    total = sum(w for _, w in rolls)
    mass = 0.0
    for mod, weight in rolls:
        if mod.mod_id in ids:
            blue = replace(state, mods=[CraftingMod.from_entry(mod)], rarity=ItemRarity.MAGIC)
            remaining = set().union(
                *(s.matching_mod_ids for s in specs if not s.is_satisfied_by(blue))
            )
            mass += (
                weight
                / total
                * pool.evaluate_action(
                    blue, remaining, second, steps[1]["currencies"][1:]
                ).hit_probability
            )
    return mass


def finish_options(pool, state, specs, protected, options, quotes):
    """Compare one Chaos click, protecting every keeper and already achieved goal."""
    if state.rarity != ItemRarity.RARE:
        return []
    missing = [s for s in specs if not s.is_satisfied_by(state)]
    if len(missing) != 1:
        return []
    targets = {m.mod_id for m in missing[0].matching_entries if m.source_pool == "normal"}
    if not targets:
        return []
    protected = set(protected).union(*(s.matching_mod_ids for s in specs if s not in missing))
    rows = []
    for side, omen in (
        (None, None),
        ("prefix", "Omen of Sinistral Erasure"),
        ("suffix", "Omen of Dextral Erasure"),
    ):
        for whittle in (False, True):
            omens = ([omen] if omen else []) + (["Omen of Whittling"] if whittle else [])
            indices = pool._removable_indices(state, side_constraint=side, whittling=whittle)
            if not indices or any(state.mods[i].mod_id in protected for i in indices):
                continue
            result = pool.evaluate_action(
                state, targets, "Chaos Orb", omens, protected_mod_ids=protected
            )
            if result.hit_probability <= 0:
                continue
            currencies = ["Chaos Orb", *omens]
            price = (
                sum(quotes[n] for n in currencies)
                if all(quotes.get(n, 0) > 0 for n in currencies)
                else None
            )
            rows.append(
                {
                    "currencies": currencies,
                    "chance": result.hit_probability,
                    "price": price,
                    "removes": [
                        f"{mod_label(options[state.mods[i].mod_id])}"
                        f"（词缀等级 {state.mods[i].required_level}）"
                        for i in indices
                    ],
                    "indices": tuple(indices),
                }
            )
    # Omit redundant extra omens, but keep distinct currencies with the same effect
    # so the player can choose between them at their own prices.
    rows.sort(
        key=lambda r: (r["price"] is None, (r["price"] or len(r["currencies"])) / r["chance"])
    )
    return [
        row
        for row in rows
        if not any(
            other["indices"] == row["indices"] and set(other["currencies"]) < set(row["currencies"])
            for other in rows
        )
    ]


def guide(pool, states, steps, specs, options, protected, quotes):
    gates = []
    for state, step in zip(states, steps, strict=True):
        gate = checkpoint(pool, state, specs, step)
        gate["finish"] = finish_options(pool, state, specs, protected, options, quotes)
        if (
            gate["bone"]
            and step is steps[-1]
            and not state.has_desecrated
            and not state.has_abyss_mark
        ):
            gate["bone_choices"] = bone_choices(pool, state, specs, gate)
        gates.append(gate)
    return gates


def bone_choices(pool, state, specs, gate):
    from poe2brain.crafting.planner import CraftingPlanner

    missing = [s for s in specs if not s.is_satisfied_by(state)]
    if len(missing) != 1:
        return []
    targets = missing[0].matching_mod_ids
    choices = {}
    for currency, omens in CraftingPlanner(pool)._candidate_action_pairs(state, targets):
        if pool.resolve_lever(currency).category != "bone":
            continue
        p = pool.evaluate_action(state, targets, currency, omens).hit_probability
        click = [currency, *omens]
        if p > 0 and (bool(omens) not in choices or p > choices[bool(omens)]["chance"]):
            choices[bool(omens)] = {"currencies": click, "chance": p}
    return [row for row in choices.values() if row["currencies"] != gate["currencies"]]


def _after_step(pool, before, step, options):
    state = before.clone()
    if removed := step["removed"]:
        state.mods = [m for m in state.mods if m.mod_id != removed]
    lever = pool.resolve_lever(step["currencies"][0])
    if added := step.get("added"):
        state.mods.append(
            CraftingMod.from_entry(options[added], is_desecrated=lever.category == "bone")
        )
    state.rarity = _after_rarity(state, lever)
    return state


def states_before_steps(pool, initial, steps, options):
    states = [initial]
    for step in steps[:-1]:
        states.append(_after_step(pool, states[-1], step, options))
    return states


def step_details(pool, before, after, step, specs, options):
    """Describe the particular successful branch used to plan the following click."""

    def label(mod):
        return mod_label(options[mod.mod_id]) if mod.mod_id in options else mod.stat_text

    matched = [s for s in specs if s.is_satisfied_by(after)]
    return {
        "base": before.base.name,
        "ilvl": before.ilvl,
        "before": before.rarity.value,
        "after": after.rarity.value,
        "start_mods": [
            ("破裂 · " if m.fractured else "褻瀆 · " if m.is_desecrated else "") + label(m)
            for m in before.mods
        ],
        "counts": [after.prefix_count, after.suffix_count],
        "caps": list(after.max_slots_for_rarity()),
        "keep": [s.label for s in matched if s.is_satisfied_by(before)],
        "new": [s.label for s in matched if not s.is_satisfied_by(before)],
        "matched": len(matched),
        "total": len(specs),
        "kind": pool.resolve_lever(
            step["currencies"][-1 if step.get("sequential") else 0]
        ).category,
        "clean_bone": not before.has_desecrated
        and not before.has_abyss_mark
        and not step["removed"],
    }


def describe_steps(pool, state, steps, specs, options, protected=(), quotes=None, prices=None):
    for index, step in enumerate(steps):
        after = _after_step(pool, state, step, options)
        details = step_details(pool, state, after, step, specs, options)
        currency, *omens = step["currencies"]
        basic = currency.removeprefix("Perfect ").removeprefix("Greater ")
        if basic in ("Orb of Transmutation", "Orb of Augmentation", "Regal Orb", "Exalted Orb"):
            if prices and len(specs) > details["matched"]:
                details["openings"] = _addition_branches(
                    pool, state, specs, step, prices, 3, alternatives_only=True
                )
            # A missed pure addition can be removed safely only when the new
            # affix is the sole removable affix on the selected side.
            if state.rarity != ItemRarity.NORMAL:
                tools = [pool.resolve_lever(o) for o in omens]
                side = next((o.omen_side_constraint for o in tools if o.omen_side_constraint), None)
                rolls = pool.eligible_pool(
                    state,
                    target_rarity=after.rarity,
                    side_constraint=side,
                    min_mod_level=pool.resolve_lever(currency).min_mod_level_floor or 1,
                )
                goal_ids = set().union(*(s.matching_mod_ids for s in specs))
                repairs = {}
                blocked = {}
                for bad_side in sorted(
                    {m.affix_side for m, w in rolls if w and m.mod_id not in goal_ids}
                ):
                    if pool._removable_indices(state, side_constraint=bad_side):
                        missing = [
                            s.label
                            for s in specs
                            if s.affix_side == bad_side and not s.is_satisfied_by(state)
                        ]
                        capacity = (
                            state.base.max_prefixes
                            if bad_side == "prefix"
                            else state.base.max_suffixes
                        )
                        used = sum(m.affix_side == bad_side for m in state.mods) + 1
                        if len(missing) > capacity - used:
                            blocked[bad_side.value] = missing
                        continue
                    names = ["Orb of Annulment"]
                    if pool._removable_indices(state):
                        hand = "Sinistral" if bad_side == "prefix" else "Dextral"
                        names.append(f"Omen of {hand} Annulment")
                    cost = (
                        sum(quotes[n] for n in names)
                        if quotes and all(n in quotes for n in names)
                        else None
                    )
                    repairs[bad_side.value] = {"currencies": names, "price": cost}
                details["safe_removals"] = repairs
                details["blocked"] = blocked
        if index == len(steps) - 1:
            details["finish"] = finish_options(pool, state, specs, protected, options, quotes or {})
        yield details
        state = after


def opening_cost(pool, state, specs, steps):
    """Exact renewal cost when every opening roll must land any missing goal.

    A failed natural roll retires the base. The three slots on a successful
    magic-to-rare opening can arrive in either legal order. Price the optional
    unveiling separately from obtaining that qualifying base.
    """
    if state.rarity != ItemRarity.NORMAL or not steps:
        return None
    opening = list(steps)
    bone = pool.resolve_lever(steps[-1]["currencies"][0]).category == "bone"
    if bone:
        opening.pop()
    if not 1 <= len(opening) <= 3 or len(specs) != len(steps):
        return None
    allowed = {"Orb of Transmutation", "Orb of Augmentation", "Regal Orb"}
    if any(
        s["removed"]
        or s["currencies"][0].removeprefix("Perfect ").removeprefix("Greater ") not in allowed
        or any(
            not o.endswith(("Coronation", "Augmentation", "Transmutation"))
            for o in s["currencies"][1:]
        )
        for s in opening
    ):
        return None
    frontier = [(state, 1.0)]
    spend = {}
    for step in opening:
        lever = pool.resolve_lever(step["currencies"][0])
        mass = sum(prob for _, prob in frontier)
        for currency in step["currencies"]:
            spend[currency] = spend.get(currency, 0) + mass
        omens = [pool.resolve_lever(o) for o in step["currencies"][1:]]
        side = next((o.omen_side_constraint for o in omens if o.omen_side_constraint), None)
        survivors = []
        for current, prob in frontier:
            missing = [s for s in specs if not s.is_satisfied_by(current)]
            ids = set().union(*(s.matching_mod_ids for s in missing))
            rarity = _after_rarity(current, lever)
            rolls = pool.eligible_pool(
                current,
                target_rarity=rarity,
                side_constraint=side,
                min_mod_level=lever.min_mod_level_floor or 1,
            )
            total = sum(w for _, w in rolls)
            for mod, w in rolls:
                if mod.mod_id in ids and w > 0:
                    nxt = replace(
                        current, rarity=rarity, mods=[*current.mods, CraftingMod.from_entry(mod)]
                    )
                    survivors.append((nxt, prob * w / total))
        frontier = survivors
    finish_spend = {}
    success = 0.0
    for current, mass in frontier:
        missing = [s for s in specs if not s.is_satisfied_by(current)]
        if bone:
            if len(missing) != 1 or current.has_desecrated or current.has_abyss_mark:
                continue
            currency, *omens = steps[-1]["currencies"]
            p = pool.evaluate_action(
                current, missing[0].matching_mod_ids, currency, omens
            ).hit_probability
            if p <= 0:
                continue
            for name in [currency, *omens]:
                finish_spend[name] = finish_spend.get(name, 0) + mass / p
            for name in ("Omen of Light", "Orb of Annulment"):
                if p < 1:
                    finish_spend[name] = finish_spend.get(name, 0) + mass * (1 - p) / p
        elif missing:
            continue
        success += mass
    if not success:
        return None
    return {
        "chance": success,
        "bases": 1 / success,
        "units": {name: qty / success for name, qty in spend.items()},
        "finish_units": {name: qty / success for name, qty in finish_spend.items()},
        "before_bone": bone,
    }
