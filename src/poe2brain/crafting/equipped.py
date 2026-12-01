# SPDX-License-Identifier: GPL-3.0-only
"""Plan conditional upgrades for a single equipped item in a PoB2 snapshot."""

import re
import xml.etree.ElementTree as ET

from poe2brain.crafting.equipped_budget import equipped_budget
from poe2brain.crafting.planner import PriceBook
from poe2brain.crafting.pool import (
    CraftingState,
    _extract_all_roll_bounds,
    _strip_numbers_to_pattern,
)
from poe2brain.crafting.workshop import WorkshopPool, mod_label, route, workshop_target
from poe2brain.models.items import ItemRarity, ModDomain, ParsedItem, ParsedMod
from poe2brain.trade.craft_market import load_market


def _shape(text):
    return _strip_numbers_to_pattern(text).removesuffix(" (local)").replace("+#", "#")


def _start(pool, base, item, ilvl):
    for flag, reason in (
        ("corrupted", "已腐化"),
        ("mirrored", "已镜像"),
        ("sanctified", "已圣化"),
    ):
        if item.get(flag):
            return CraftingState(base, ilvl), reason
    if item["rarity"] not in ("NORMAL", "MAGIC", "RARE"):
        return CraftingState(base, ilvl), "传奇专属效果无法用稀有词缀复刻"
    lines = [m for m in item.get("mods", []) if m["kind"] == "explicit"]
    mods = []
    for line in lines:
        domain = ModDomain.EXPLICIT
        if line.get("fractured"):
            domain = ModDomain.FRACTURED
        elif line.get("desecrated"):
            domain = ModDomain.DESECRATED
        mods.append(
            ParsedMod(
                raw_text=line["text"],
                affix_side=line.get("side"),
                domain=domain,
                values=[float(n) for n in re.findall(r"[+-]?\d+(?:\.\d+)?", line["text"])],
            )
        )
    parsed = ParsedItem(
        base_type=base.name,
        rarity=ItemRarity(item["rarity"].lower()),
        item_level=ilvl,
        mods=mods,
    )
    state = pool.parse_state_from_item(parsed)
    state.base = base  # Includes slot-count changes from the base's implicits.
    caps = state.max_slots_for_rarity()
    if (
        any(m.mod_id.startswith("Unknown_") for m in state.mods)
        or state.prefix_count > caps[0]
        or state.suffix_count > caps[1]
        or len({f for m in state.mods for f in m.families})
        < sum(len(set(m.families)) for m in state.mods)
        or (item.get("desecrated") and not state.has_desecrated)
    ):
        return CraftingState(base, ilvl), "存档词缀无法完整对应制作词池"
    return state, ""


def _targets(options, weights):
    # Match complete stat descriptions. A local flat roll, hybrid or implicit must not
    # silently turn into a different affix with a similar name.
    grouped = {}
    for entry in options.values():
        shape = _shape(entry.stat_text)
        if shape in weights:
            grouped.setdefault(shape, []).append(entry)
    return sorted(grouped.values(), key=lambda group: -weights[_shape(group[0].stat_text)])


def _tier_plan(pool, state, groups, difficulty, replacement, weights, prices):
    goals = []
    specs = []
    steps = []
    keep = []
    priorities = set(sorted(weights, key=weights.get, reverse=True)[:3])
    count = (1, 3, 6)[difficulty - 1] if replacement else difficulty
    if difficulty == 1 and not replacement:
        free = state.base.max_prefixes + state.base.max_suffixes - len(state.mods)
        count = min(3, max(1, free))
    for group in groups:
        # Easy aims for an accessible T3, medium T2, complex the best available tier.
        threshold = (3, 2, 1)[difficulty - 1]
        normal = [m for m in group if m.source_pool == "normal"]
        eligible = normal or group
        tier = min((m.display_tier for m in eligible), key=lambda t: (abs(t - threshold), t))
        choices = [m for m in eligible if m.display_tier == tier]
        for mod in choices:
            spec = workshop_target(pool, state.base, mod, state.ilvl)
            if spec.is_satisfied_by(state) or any(
                old.fractured and set(old.families).intersection(mod.families) for old in state.mods
            ):
                continue
            try:
                pool.compatible(state.base, [*goals, mod])
            except ValueError:
                continue
            if sum(m.affix_side == mod.affix_side for m in goals) >= (
                state.base.max_prefixes if mod.affix_side == "prefix" else state.base.max_suffixes
            ):
                continue
            families = {f for goal in [*goals, mod] for f in goal.families}
            protected = (
                [
                    m
                    for m in state.mods
                    if not families.intersection(m.families)
                    and (
                        _shape(m.stat_text) in priorities
                        or m.fractured
                        or re.search(
                            r"Resistance|Strength|Dexterity|Intelligence|Spirit", m.stat_text
                        )
                    )
                ]
                if difficulty > 1
                else list(state.mods)
            )
            trial = route(
                pool,
                state,
                [*specs, spec],
                prices,
                difficulty=difficulty,
                keep_ids=[m.mod_id for m in protected],
            )
            if not trial:
                continue
            steps, keep = trial, protected
            goals.append(mod)
            specs.append(spec)
            break
        if len(goals) == count:
            break
    return goals, steps, keep


def _mid_roll(text):
    def midpoint(match):
        a, b = match.groups()
        n = (float(a) + float(b)) / 2
        if "." in a or "." in b:
            return f"{n:.1f}"
        return str(int(n))

    return re.sub(r"\((-?\d+(?:\.\d+)?)[-–—](-?\d+(?:\.\d+)?)\)", midpoint, text)


def _candidate(item, state, replacement, options, steps, original, *, roll_text=_mid_roll):
    # Replay precisely the displayed success branch. Keep the actual rolls on untouched mods.
    if replacement:
        implicits = [_mid_roll(m) for m in state.base.implicits]
        lines = []
        header = [
            f"Item Level: {state.ilvl}",
            "Unique ID: workshop-candidate",
            "Quality: 0",
            f"Implicits: {len(implicits)}",
            *implicits,
        ]
    else:
        raw = original.strip().splitlines()
        pos = next((n for n, v in enumerate(raw) if v.startswith("Implicits: ")), None)
        if pos is None or item["rarity"] != "RARE":
            return None
        end = pos + 1 + int(raw[pos].split()[-1])
        header = raw[3:end]
        lines = raw[end:]
        # Crafted PoB templates can regenerate their affixes on import.
        if any(v.startswith(("Prefix:", "Suffix:", "Variant:")) for v in header):
            return None
    rarity = state.rarity
    for step in steps:
        if removed := step["removed"]:
            if removed not in options:
                return None
            for pattern in options[removed].stat_text.splitlines():
                matching = [
                    i
                    for i, line in enumerate(lines)
                    if _shape(re.sub(r"\{[^}]*\}", "", line)) == _shape(pattern)
                ]
                if len(matching) != 1:
                    return None
                lines.pop(matching[0])
        if added := step.get("added"):
            if added not in options:
                return None
            entry = options[added]
            lines.extend(roll_text(entry.stat_text).splitlines())
        name = step["currencies"][0]
        if "Transmutation" in name:
            rarity = ItemRarity.MAGIC
        elif "Regal" in name or (rarity == ItemRarity.MAGIC and "Essence" in name):
            rarity = ItemRarity.RARE
    names = (
        ["Workshop candidate", state.base.name] if rarity == ItemRarity.RARE else [state.base.name]
    )
    return "\n".join([f"Rarity: {rarity.value.upper()}", *names, *header, *lines])


def _compare(code, slot, plans):
    from poe2brain.pob.bridge import Pob2Bridge
    from poe2brain.pob.service import BuildService

    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        service.load_build(code)
        simulated = {}
        for plan in plans:
            if not (raw := plan.pop("candidate", None)):
                continue
            try:
                if raw not in simulated:
                    simulated[raw] = service.diff_item(raw, target_slot=slot)
                diff = simulated[raw]
                plan["diff"] = diff.model_dump(
                    include={
                        "full_dps_delta",
                        "total_ehp_delta",
                        "phys_max_hit_delta",
                        "spirit_unreserved_delta",
                        "resist_deltas",
                    }
                )
            except Exception as exc:
                plan["comparison_error"] = str(exc)


def equipped_plan(item, ranking, code=None, *, materials_only=False):
    result = {"plans": [], "metric": ranking.get("metric"), "directions": ranking.get("mods", [])}
    if not item.get("itemLevel"):
        return {**result, "note": "存档缺少物品等级。补全后可核对可制作的词缀阶级。"}
    if not ranking.get("mods"):
        return {**result, "note": "PoB2 未给出此部位的正收益词缀，暂时没有可验证的制作目标。"}
    with WorkshopPool() as pool:
        base = next((b for b in pool.bases().values() if b.name == item["baseName"]), None)
        if not base:
            return {**result, "note": "当前补丁的制作词池未收录这个基底。"}
        ilvl = int(item["itemLevel"])
        state, reason = _start(pool, base, item, ilvl)
        original = ""
        if code:
            from poe2brain.ninja.xml_inspector import decode_pob2_code_to_xml

            tree = ET.fromstring(decode_pob2_code_to_xml(code))
            original = tree.findtext(f"./Items/Item[@id='{int(item['itemId'])}']") or ""
        result.update(
            reason=reason,
            prefix=state.prefix_count,
            suffix=state.suffix_count,
            caps=[base.max_prefixes, base.max_suffixes],
        )
        weights = ranking.get("craft_weights") or {
            label: 1 / i for i, label in enumerate(ranking["mods"], 1)
        }
        weights = {_shape(k): v for k, v in weights.items()}
        options = pool.options(base, ilvl)
        groups = _targets(options, weights)
        if not groups:
            return {**result, "note": "PoB2 推荐的词缀与该物等的制作词池没有可核实的交集。"}
        if materials_only:
            result["materials_only"] = True
            market = {}
            quotes = {}
            result["league"] = None
        else:
            try:
                market = load_market()
            except Exception:
                market = {}
            result["league"] = market.get("league")
            quotes = market.get("prices", {})
        # Use unit weights to choose a legal branch by number of materials per hit.
        # Only genuine quotes enter the displayed budget.
        structural = PriceBook.build(
            {v.name: 1 for v in pool.list_levers()}, use_fallback_prices=False
        )
        priced = (
            None
            if materials_only
            else (PriceBook.build(quotes, use_fallback_prices=False) if quotes else None)
        )
        lookup = {m.mod_id: mod_label(m) for m in options.values()}
        budget_inputs = {}
        orders = [groups]
        if code:

            def roll_value(group):
                bounds = [_extract_all_roll_bounds(m.stat_text) for m in group]
                size = max(
                    (sum(hi for _, hi in row) / len(row) for row in bounds if row), default=1
                )
                return weights[_shape(group[0].stat_text)] * size

            by_roll = sorted(groups, key=roll_value, reverse=True)
            if by_roll != groups:
                orders.append(by_roll)
        for level, order in ((n, order) for n in (1, 2, 3) for order in orders):
            goals, steps, keep = _tier_plan(
                pool, state, order, level, reason, weights, priced or structural
            )
            if priced and not steps:
                goals, steps, keep = _tier_plan(
                    pool, state, order, level, reason, weights, structural
                )
            plan = {
                "level": level,
                "targets": [mod_label(m) for m in goals],
                "steps": [],
                "keep": [lookup.get(m.mod_id, m.stat_text) for m in keep],
            }
            if code and steps:
                plan["candidate"] = _candidate(item, state, reason, options, steps, original)
            if steps:
                plan["follow"] = {
                    "base": base.id,
                    "ilvl": ilvl,
                    "level": level,
                    "rarity": state.rarity.value,
                    "initial": [m.mod_id for m in state.mods],
                    "fractures": [m.mod_id for m in state.mods if m.fractured],
                    "desecrated": [m.mod_id for m in state.mods if m.is_desecrated],
                    "protected": [m.mod_id for m in keep],
                    "target": [m.mod_id for m in goals],
                    "steps": steps,
                    "league": market.get("league"),
                    "replacement": bool(reason),
                    "materials_only": bool(materials_only),
                }
                budget_inputs[id(plan)] = (
                    steps,
                    [workshop_target(pool, base, goal, ilvl) for goal in goals],
                )
            for step in steps or []:
                currencies = step["currencies"]
                price = (
                    sum(quotes[n] for n in currencies)
                    if all(n in quotes for n in currencies)
                    else None
                )
                plan["steps"].append(
                    {
                        **step,
                        "cost": price,
                        "removed": lookup.get(step["removed"], step["removed"]),
                    }
                )
            result["plans"].append(plan)
    if code and any(p.get("candidate") for p in result["plans"]):
        try:
            _compare(code, item["slot"], result["plans"])
        except Exception as exc:
            result["comparison_error"] = str(exc)
    metric = "full_dps_delta" if result["metric"] == "FullDPS" else "total_ehp_delta"
    result["plans"] = [
        max(
            (p for p in result["plans"] if p["level"] == level),
            key=lambda p: (p.get("diff", {}).get(metric, float("-inf")), bool(p["steps"])),
        )
        for level in (1, 2, 3)
    ]
    with WorkshopPool() as pool:
        for plan in result["plans"]:
            if id(plan) in budget_inputs:
                steps, specs = budget_inputs[id(plan)]
                budget = equipped_budget(
                    pool, state, steps, specs, market, materials_only=materials_only
                )
                follow = plan["follow"]
                follow["original_budget"] = {
                    k: budget[k] for k in ("units", "success", "policy") if k in budget
                }
                if budget.get("policy") == "chaos":
                    follow["protected"] = list(budget["protected"])
                if budget.get("protected"):
                    budget["protected"] = [lookup.get(k, k) for k in budget["protected"]]
                plan["budget"] = budget
    return result
