# SPDX-License-Identifier: GPL-3.0-only
"""Plan conditional upgrades for a single equipped item in a PoB2 snapshot."""

import re
import xml.etree.ElementTree as ET
from collections import Counter

from poe2brain.crafting.checkpoints import (
    describe_steps,
    finish_options,
    guide,
    opening_branches,
    opening_cost,
    states_before_steps,
    two_mod_magic_odds,
)
from poe2brain.crafting.equipped_budget import equipped_budget
from poe2brain.crafting.planner import PriceBook
from poe2brain.crafting.pool import (
    CraftingState,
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


def _low_roll(text):
    return re.sub(r"\((-?\d+(?:\.\d+)?)[-–—](-?\d+(?:\.\d+)?)\)", r"\1", text)


def _candidate(item, state, replacement, options, steps, original, *, roll_text=_mid_roll):
    # Replay precisely the displayed success branch. Keep the actual rolls on untouched mods.
    if replacement:
        implicits = [line for m in state.base.implicits for line in roll_text(m).splitlines()]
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


def _recipe(
    pool,
    item,
    level,
    state,
    replacement,
    options,
    goals,
    steps,
    keep,
    market,
    materials_only,
    original,
    compare,
):
    lookup = {
        step["removed"]: mod_label(options[step["removed"]])
        for step in steps
        if step["removed"] in options
    }
    quotes = market.get("prices", {})
    specs = [workshop_target(pool, state.base, goal, state.ilvl) for goal in goals]
    plan = {
        "level": level,
        "targets": [mod_label(m) for m in goals],
        "steps": [],
        "keep": [
            mod_label(options[m.mod_id]) if m.mod_id in options else m.stat_text for m in keep
        ],
        "base_name": state.base.name,
        "ilvl": state.ilvl,
        "replacement": bool(replacement),
    }
    if not steps:
        return plan
    plan["follow"] = {
        "base": state.base.id,
        "base_name": state.base.name,
        "ilvl": state.ilvl,
        "level": level,
        "rarity": state.rarity.value,
        "initial": [m.mod_id for m in state.mods],
        "fractures": [m.mod_id for m in state.mods if m.fractured],
        "desecrated": [m.mod_id for m in state.mods if m.is_desecrated],
        "protected": [m.mod_id for m in keep],
        "target": [m.mod_id for m in goals],
        "steps": steps,
        "league": market.get("league"),
        "replacement": bool(replacement),
        "materials_only": bool(materials_only),
    }
    plan["_context"] = state, options, specs
    for step in steps:
        currencies = step["currencies"]
        price = sum(quotes[n] for n in currencies) if all(n in quotes for n in currencies) else None
        plan["steps"].append(
            {**step, "cost": price, "removed": lookup.get(step["removed"], step["removed"])}
        )
    if compare:
        floor = {
            mid: goal.mod_id
            for goal, spec in zip(goals, specs, strict=True)
            for mid in spec.matching_mod_ids
        }
        # Do not credit a promotion filler or a lucky higher tier. Retain actual
        # rolls on unchanged equipped affixes and use the goal tier on additions.
        witness = [{**s, "added": floor.get(s.get("added"), "")} for s in steps]
        for key, branch in (("_raw", witness), ("_before_finish", steps[:-1])):
            plan[key] = _candidate(
                item, state, replacement, options, branch, original, roll_text=_low_roll
            )
    return plan


def _details(pool, plan, market, prices, materials_only, confirmed):
    state, options, specs = plan.pop("_context")
    usage = plan.pop("_usage", None)
    follow = plan["follow"]
    steps = follow["steps"]
    quotes = market.get("prices", {})
    states = states_before_steps(pool, state, steps, options)
    plan["basket"] = dict(Counter(n for step in steps for n in step["currencies"]))
    for display_step, details in zip(
        plan["steps"],
        describe_steps(pool, state, steps, specs, options, follow["protected"], quotes),
        strict=True,
    ):
        display_step["guide"] = details
    if all(s.get("added") and not s["removed"] and s["chance"] is not None for s in steps):
        if "opening_cost" not in plan:
            plan["opening_cost"] = opening_cost(pool, state, specs, steps)
        if materials_only and not plan["opening_cost"]:
            plan["fixed_order_usage"] = usage or equipped_budget(
                pool, state, steps, specs, {}, materials_only=True
            )
        plan["checkpoints"] = guide(
            pool, states, steps, specs, options, follow["protected"], quotes
        )
        for display_step, gate in zip(plan["steps"], plan["checkpoints"], strict=True):
            display_step["chance"] = gate["chance"]
            if gate["room"] and not gate["accept"]:
                display_step["goal"] = "升阶后为剩余目标留足词位"
        plan["opening_branches"] = opening_branches(
            pool, state, specs, steps[0], prices, plan["level"]
        )
        plan["magic_pair"] = two_mod_magic_odds(pool, state, specs, steps)
        follow["checkpoints"] = True
        # Partial goals may be tested on the real item, but an arbitrary subset
        # must never inherit the PoB gain of the finished item.
        plan["stop_count"] = len(specs) if confirmed else max(1, len(specs) - 1)
        follow["stop_count"] = plan["stop_count"]
        follow["opening_filler"] = bool(plan["checkpoints"][0]["room"])
        if confirmed and len(steps) > 1 and states[-1].rarity == ItemRarity.RARE:
            floor = {
                mid: target
                for target, spec in zip(follow["target"], specs, strict=True)
                for mid in spec.matching_mod_ids
            }
            plan["prepared"] = {
                "mods": [mod_label(options[m.mod_id]) for m in states[-1].mods],
                "minimum": [
                    mod_label(options[floor.get(m.mod_id, m.mod_id)]) for m in states[-1].mods
                ],
                "prefix": states[-1].prefix_count,
                "suffix": states[-1].suffix_count,
                "target": steps[-1]["goal"],
                "chance": plan["checkpoints"][-1]["chance"],
            }
            if plan.get("can_stop_before_finish") and plan.get("all_partial_pass", True):
                follow["tested_partial"] = sorted(m.mod_id for m in states[-1].mods)
        return
    budget = usage or equipped_budget(
        pool, state, steps, specs, market, materials_only=materials_only
    )
    follow["original_budget"] = {
        k: budget[k] for k in ("units", "success", "policy") if k in budget
    }
    if budget.get("policy") == "chaos":
        follow["protected"] = list(budget["protected"])
    follow["compare_finish"] = True
    plan["finish"] = finish_options(pool, states[-1], specs, follow["protected"], options, quotes)
    if budget.get("protected"):
        budget["protected"] = [
            mod_label(options[k]) if k in options else k for k in budget["protected"]
        ]
    plan["budget"] = budget


def _cost_key(pool, plan, market, metric):
    from poe2brain.crafting.checkpoints import checkpoint

    state, options, specs = plan["_context"]
    steps = plan["follow"]["steps"]
    states = states_before_steps(pool, state, steps, options)
    # Compare the hardest checkpoint and the number of clicks on one run.
    # This is a ranking heuristic, never quoted as the cost to finish an item.
    odds = []
    for before, step in zip(states, steps, strict=True):
        p = step["chance"]
        if p and not step["removed"] and step.get("added"):
            p = checkpoint(pool, before, specs, step)["chance"]
        odds.append(p or 0)
    pair = two_mod_magic_odds(pool, state, specs, steps)
    if pair is not None:
        odds.append(pair)
    basket = Counter(name for step in steps for name in step["currencies"])
    plan["basket"] = dict(basket)
    opening = plan["opening_cost"] = opening_cost(pool, state, specs, steps)
    if plan["follow"]["materials_only"]:
        if opening:
            units = Counter(opening["units"]) + Counter(opening["finish_units"])
            bases = opening["bases"]
        else:
            usage = plan.get("_usage") or equipped_budget(
                pool, state, steps, specs, {}, materials_only=True
            )
            plan["_usage"] = usage
            units = usage.get("units", {})
            bases = 1 + usage.get("replacements", float("inf"))
        return (
            any(s["loss"] for s in steps),
            sum(units.values()) if units else float("inf"),
            bases,
            -min(odds),
            basket.total(),
            plan.get("_implicit_rank", 0),
            -plan["diff"][metric],
        )
    quotes = market.get("prices", {})
    quoted = (
        sum(q * quotes[n] for n, q in basket.items())
        if all(quotes.get(n) for n in basket)
        else None
    )
    plan["basket_price"] = quoted
    expected = None
    if opening:
        units = Counter(opening["units"]) + Counter(opening["finish_units"])
        if all(quotes.get(k) for k in units):
            expected = sum(q * quotes[k] for k, q in units.items())
            plan["expected_material_price"] = expected
    return (
        any(s["loss"] for s in steps),
        expected is None,
        expected or 0,
        quoted is None,
        quoted or 0,
        opening["bases"] if opening else (1 if not plan["replacement"] else float("inf")),
        -min(odds),
        basket.total(),
        plan.get("_implicit_rank", 0),
        -plan["diff"][metric],
    )


def equipped_plan(item, ranking, code=None, *, materials_only=False):
    result = {"plans": [], "metric": ranking.get("metric"), "directions": ranking.get("mods", [])}
    if not item.get("itemLevel"):
        return {**result, "note": "存档缺少物品等级。补全后可核对可制作的词缀阶级。"}
    if not ranking.get("mods") and not ranking.get("craft_weights"):
        return {**result, "note": "PoB2 未给出此部位的正收益词缀，暂时没有可验证的制作目标。"}
    with WorkshopPool() as pool:
        base = next((b for b in pool.bases().values() if b.name == item["baseName"]), None)
        if not base:
            return {**result, "note": "当前补丁的制作词池未收录这个基底。"}
        ilvl = int(item["itemLevel"])
        state, reason = _start(pool, base, item, ilvl)
        result.update(
            reason=reason,
            prefix=state.prefix_count,
            suffix=state.suffix_count,
            caps=[base.max_prefixes, base.max_suffixes],
            materials_only=materials_only,
        )
        weights = ranking.get("craft_weights") or {
            label: 1 / i for i, label in enumerate(ranking["mods"], 1)
        }
        weights = {_shape(k): v for k, v in weights.items() if v > 0}
        options = pool.options(base, ilvl)
        groups = _targets(options, weights)
        if not groups and not code:
            return {**result, "note": "PoB2 推荐的词缀与该物等的制作词池没有可核实的交集。"}
        market = {}
        if not materials_only:
            try:
                market = load_market()
            except Exception:
                pass
        result["league"] = market.get("league")
        structural = PriceBook.build(
            {v.name: 1 for v in pool.list_levers()}, use_fallback_prices=False
        )
        prices = (
            PriceBook.build(market["prices"], use_fallback_prices=False)
            if market.get("prices")
            else structural
        )
        metric = "full_dps_delta" if result["metric"] == "FullDPS" else "total_ehp_delta"
        original = ""
        character_level = 0
        if code:
            from poe2brain.ninja.xml_inspector import decode_pob2_code_to_xml

            tree = ET.fromstring(decode_pob2_code_to_xml(code))
            original = tree.findtext(f"./Items/Item[@id='{int(item['itemId'])}']") or ""
            build = tree.find("./Build")
            if build is not None:
                character_level = int(build.get("level") or 0)

        def make(level, start, replacement, opts, goals, steps, keep):
            return _recipe(
                pool,
                item,
                level,
                start,
                replacement,
                opts,
                goals,
                steps or [],
                keep,
                market,
                materials_only,
                original,
                bool(code),
            )

        candidates = []
        for level in (1, 2, 3):
            goals, steps, keep = _tier_plan(pool, state, groups, level, reason, weights, prices)
            if prices is not structural and not steps:
                goals, steps, keep = _tier_plan(
                    pool, state, groups, level, reason, weights, structural
                )
            candidates.append(make(level, state, reason, options, goals, steps, keep))
        if code:
            from poe2brain.crafting.upgrade_search import (
                Comparisons,
                alternatives,
                verify_implicit_rolls,
            )
            from poe2brain.pob.bridge import Pob2Bridge
            from poe2brain.pob.service import BuildService

            search = result["search"] = {"bases": 0, "combinations": 0}
            try:
                with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
                    service.load_build(code)
                    comparison = Comparisons(service, item["slot"], metric)
                    bases = pool.bases()
                    for recipe in alternatives(
                        pool, base, ilvl, weights, prices, comparison, search, character_level, item
                    ):
                        p = make(*recipe)
                        chosen = recipe[1].base
                        if chosen.implicits != bases[chosen.id].implicits:
                            p["required_implicits"] = p["follow"]["required_implicits"] = list(
                                chosen.implicits
                            )
                            p["_implicit_rank"] = (
                                1
                                if chosen.implicits[0] == _mid_roll(bases[chosen.id].implicits[0])
                                else 2
                            )
                        candidates.append(p)
                    comparison.evaluate(p.get("_raw") for p in candidates)
                    selected = []
                    alternative = None
                    for level in (1, 2, 3):
                        eligible = [
                            p
                            for p in candidates
                            if p["level"] == level and comparison.eligible(p.get("_raw"))
                        ]
                        for p in eligible:
                            p["diff"] = comparison.cache[p["_raw"]]
                        affordable = []
                        for p in eligible:
                            if not p["replacement"] and any(
                                s["removed"] for s in p["follow"]["steps"]
                            ):
                                start, _, specs = p["_context"]
                                budget = equipped_budget(
                                    pool,
                                    start,
                                    p["follow"]["steps"],
                                    specs,
                                    market,
                                    materials_only=materials_only,
                                )
                                if materials_only:
                                    p["_usage"] = budget
                                success = budget.get("success", 0)
                                loss = budget.get("first_stop", max(s["loss"] for s in p["steps"]))
                                if loss > success:
                                    search["risk"] = {
                                        "success": success,
                                        "loss": loss,
                                        "gain": p["diff"][metric],
                                    }
                                    continue
                            affordable.append(p)
                        eligible = affordable
                        if eligible:
                            winner = min(eligible, key=lambda p: _cost_key(pool, p, market, metric))
                            verify_implicit_rolls(
                                winner, bases[winner["follow"]["base"]], comparison
                            )
                            selected.append(winner)
                            if alternative is None and winner.get("opening_cost"):
                                upgrades = [
                                    p
                                    for p in eligible
                                    if p.get("opening_cost")
                                    and p["diff"][metric] > winner["diff"][metric]
                                    and p["targets"] != winner["targets"]
                                ]
                                if upgrades:
                                    alternative = max(upgrades, key=lambda p: p["diff"][metric])
                                    verify_implicit_rolls(
                                        alternative,
                                        bases[alternative["follow"]["base"]],
                                        comparison,
                                    )
                        else:
                            selected.append(
                                {"level": level, "steps": [], "targets": [], "keep": []}
                            )
                    if alternative is not None:
                        selected.append(alternative)
                    comparison.evaluate(p.get("_before_finish") for p in selected)
                    for p in selected:
                        p["before_finish_diff"] = comparison.cache.get(p.get("_before_finish"))
                        p["can_stop_before_finish"] = comparison.eligible(p.get("_before_finish"))
                    candidates = selected
            except Exception as exc:
                return {**result, "note": f"整件换装试算未完成，暂时保留现装。{exc}"}
        for plan in candidates:
            if "_context" in plan:
                _details(pool, plan, market, prices, materials_only, bool(code))
            plan.pop("_raw", None)
            plan.pop("_before_finish", None)
            plan.pop("_implicit_rank", None)
        result["plans"] = candidates[:3]
        if len(candidates) > 3:
            result["alternative"] = candidates[3]
        return result
