# SPDX-License-Identifier: GPL-3.0-only
"""Screen whole items in PoB before asking the crafting engine for a legal route."""

import re
from dataclasses import dataclass, field, replace

from poe2brain.crafting.equipped import _candidate, _low_roll, _mid_roll, _shape, _targets
from poe2brain.crafting.pool import CraftingState, _extract_all_roll_bounds
from poe2brain.crafting.workshop import route, workshop_target
from poe2brain.models.items import ItemRarity


@dataclass
class Comparisons:
    service: object
    slot: str
    metric: str
    cache: dict = field(default_factory=dict)

    def evaluate(self, samples):
        pending = list(dict.fromkeys(raw for raw in samples if raw and raw not in self.cache))
        for start in range(0, len(pending), 32):
            batch = pending[start : start + 32]
            diffs = self.service.diff_items_batch(batch, target_slot=self.slot)
            self.cache.update(dict.fromkeys(batch))
            for d in diffs:
                if d.equipment_slot != self.slot:
                    continue
                self.cache[d.candidate_item_text] = d.model_dump(
                    include={
                        "full_dps_delta",
                        "total_ehp_delta",
                        "phys_max_hit_delta",
                        "movement_speed_delta",
                        "spirit_unreserved_delta",
                        "resist_deltas",
                        "warnings",
                    }
                )

    def eligible(self, raw):
        d = self.cache.get(raw)
        return bool(
            d
            and d[self.metric] > 0.01
            and d["full_dps_delta"] >= -0.01
            and d["total_ehp_delta"] >= -0.01
            and (self.slot != "Boots" or d["movement_speed_delta"] >= -0.01)
            and not any(
                w.startswith("Unmet ")
                or (w.startswith("Insufficient Spirit") and d["spirit_unreserved_delta"] < 0)
                for w in d["warnings"]
            )
        )


def _pick(groups, threshold):
    choices = []
    for group in groups:
        regular = [m for m in group if m.source_pool == "normal"]
        choices.append(min(regular or group, key=lambda m: abs(m.display_tier - threshold)))
    return choices


def _gain(m, weights):
    rolls = _extract_all_roll_bounds(m.stat_text)
    magnitude = sum(a for a, _ in rolls) / len(rolls) if rolls else 1
    return weights[_shape(m.stat_text)] * magnitude


def _compatible_prefixes(pool, base, ordered):
    chosen = []
    for m in ordered:
        cap = base.max_prefixes if m.affix_side == "prefix" else base.max_suffixes
        if sum(g.affix_side == m.affix_side for g in chosen) >= cap:
            continue
        try:
            pool.compatible(base, [*chosen, m])
        except ValueError:
            continue
        chosen.append(m)
        yield tuple(chosen)


def _sample(state, goals):
    # No credit for a fortunate filler, quality or sockets. The first endpoint is
    # an explicit, reproducible comparison, including the base's implicit roll.
    prefixes = sum(m.affix_side == "prefix" for m in goals)
    magic = len(goals) <= 2 and prefixes <= 1 and len(goals) - prefixes <= 1
    rarity = (
        ItemRarity.MAGIC
        if magic and all(m.source_pool == "normal" for m in goals)
        else ItemRarity.RARE
    )
    sample = CraftingState(state.base, state.ilvl, rarity=rarity)
    steps = [{"added": m.mod_id, "removed": "", "currencies": [""]} for m in goals]
    return _candidate(
        {}, sample, True, {m.mod_id: m for m in goals}, steps, "", roll_text=_low_roll
    )


def _base_rolls(base):
    yield base
    if len(base.implicits) != 1 or not re.search(r"\(\d+[–—-]\d+\)", base.implicits[0]):
        return
    template = base.implicits[0]
    high = re.sub(r"\(\d+[–—-](\d+)\)", r"\1", template)
    for text in dict.fromkeys((_mid_roll(template), high)):
        if text != _low_roll(template):
            yield replace(base, implicits=(text,))


def verify_implicit_rolls(plan, base, comparison):
    required = plan.get("required_implicits")
    if not required or len(required) != 1 or len(base.implicits) != 1:
        return
    template = base.implicits[0]
    ranges = list(re.finditer(r"\((\d+)[–—-](\d+)\)", template))
    if len(ranges) != 1 or "\n" in template:
        return
    match = ranges[0]
    lo, hi = map(int, match.groups())
    if hi - lo > 30:
        return
    lines = plan["_raw"].splitlines()
    index = lines.index("Implicits: 1") + 1
    variants = {}
    for n in range(lo, hi + 1):
        lines[index] = template[: match.start()] + str(n) + template[match.end() :]
        variants["\n".join(lines)] = lines[index]
    comparison.evaluate(variants)
    gains = {
        stat: comparison.cache[raw][comparison.metric]
        for raw, stat in variants.items()
        if comparison.eligible(raw)
    }
    if len(gains) > 1:
        plan["implicit_gains"] = gains
        plan["allowed_implicits"] = plan["follow"]["allowed_implicits"] = list(gains)
        partial = plan.get("_before_finish")
        if partial:
            marker = "Implicits: 1\n" + required[0] + "\n"
            samples = [partial.replace(marker, "Implicits: 1\n" + s + "\n", 1) for s in gains]
            comparison.evaluate(samples)
            plan["all_partial_pass"] = all(comparison.eligible(raw) for raw in samples)


def alternatives(pool, base, ilvl, weights, prices, comparison, search, character_level, item):
    # Stay within the same equipment and defence type. Resolve potentials per base:
    # tags, implicit slot limits and the item's natural defences all affect the result.
    entries = []
    probes = []
    weights = dict(weights)
    support = [
        _shape(m["text"])
        for m in item.get("mods", [])
        if m["kind"] == "explicit"
        and re.search(
            r"Spirit|Resistance|maximum Life|Energy Shield|Evasion Rating|"
            r"Strength|Dexterity|Intelligence|Movement Speed",
            m["text"],
        )
    ]
    for shape in support:
        weights.setdefault(shape, 0)
    conversion = "increases and reductions to projectile speed also apply to damage with bows"
    if conversion in weights:
        weights.setdefault(
            "#% increased projectile speed", weights.get("#% increased damage with bow skills", 1)
        )
    compatible_groups = {base.poe2db_slug}
    if base.item_class == "Jewel":
        compatible_groups.update(("Ruby", "Emerald", "Diamond", "Sapphire"))
    for b in pool.bases().values():
        if (
            b.item_class != base.item_class
            or b.poe2db_slug not in compatible_groups
            or b.drop_level > ilvl
            or (character_level and b.drop_level > character_level)
            or b.name == b.item_class
            or "unique" in b.tags
        ):
            continue
        state = CraftingState(b, ilvl)
        options = pool.options(b, ilvl)
        groups = _targets(options, weights)
        if not groups:
            continue
        top = sorted(_pick(groups, 1), key=lambda m: -_gain(m, weights))
        goals = list(_compatible_prefixes(pool, b, top))
        if not goals:
            continue
        best_roll = list(_base_rolls(b))[-1]
        samples = [_sample(state, ()), _sample(replace(state, base=best_roll), goals[-1])]
        entries.append((state, options, groups, samples))
        probes.extend(samples)
    comparison.evaluate(probes)
    search["bases"] = len(
        {s.base.id for s, _, _, probes in entries if any(comparison.cache.get(x) for x in probes)}
    )
    shortlisted = []
    for index in (0, 1):
        ranked = sorted(
            entries,
            key=lambda e: (comparison.cache.get(e[3][index]) or {}).get(
                comparison.metric, -float("inf")
            ),
            reverse=True,
        )
        shortlisted.extend(ranked[:3])
    shortlisted.extend(e for e in entries if e[0].base.id == base.id)
    seen = set()
    designs = {}
    for state, options, groups, _ in shortlisted:
        if state.base.id in seen:
            continue
        seen.add(state.base.id)
        for tier in (3, 2, 1):
            picks = _pick(groups, tier)
            by_gain = sorted(picks, key=lambda m: -_gain(m, weights))
            orders = [picks, by_gain, sorted(by_gain, key=lambda m: m.source_pool != "normal")]
            orders.extend([m, *(n for n in by_gain if n != m)] for m in by_gain[1:5])
            preserved = [m for m in picks if _shape(m.stat_text) in support]
            if preserved:
                for anchors in (preserved[:1], preserved[:3]):
                    orders.append([*anchors, *(m for m in by_gain if m not in anchors)])
            for order in orders:
                for goals in _compatible_prefixes(pool, state.base, order):
                    level = 1 if len(goals) <= 2 else 2 if len(goals) <= 4 else 3
                    for b in _base_rolls(state.base):
                        start = replace(state, base=b)
                        raw = _sample(start, sorted(goals, key=lambda m: m.mod_id))
                        if raw not in designs:
                            designs[raw] = (level, start, options, goals)
    comparison.evaluate(designs)
    search["combinations"] = sum(comparison.cache.get(k) is not None for k in designs)
    if comparison.slot == "Boots":
        rejected = [
            d
            for raw in designs
            if (d := comparison.cache.get(raw))
            and d["total_ehp_delta"] > 0
            and d["full_dps_delta"] >= -0.01
            and d["movement_speed_delta"] < -0.01
        ]
        if rejected:
            search["slower_boots"] = max(rejected, key=lambda d: d["total_ehp_delta"])
    # Try high-impact recipes as well as the least demanding qualifying targets.
    # Use PoB only for screening. Every displayed recipe must still pass route()
    # and a final replay with the actual rarity and surviving affixes.
    for level in (1, 2, 3):
        positive = [k for k, (n, *_) in designs.items() if n == level and comparison.eligible(k)]

        def burden(raw):
            goals = designs[raw][3]
            return (
                len(goals),
                sum(m.source_pool != "normal" for m in goals),
                -sum(m.display_tier for m in goals),
                -comparison.cache[raw][comparison.metric],
            )

        budget_order = sorted(positive, key=burden)
        gain_order = sorted(positive, key=lambda k: -comparison.cache[k][comparison.metric])
        made = set()
        for order in (budget_order, gain_order):
            successes = 0
            for raw in order:
                if raw in made:
                    continue
                _, state, options, goals = designs[raw]
                specs = [workshop_target(pool, state.base, m, ilvl) for m in goals]
                steps = route(pool, state, specs, prices, difficulty=level, add_only=True)
                if not steps:
                    continue
                made.add(raw)
                yield level, state, True, options, goals, steps, []
                successes += 1
                if successes == 3:
                    break
