# SPDX-License-Identifier: GPL-3.0-only
"""One equipped item, one editable affix or socket, and a hard currency cap."""

import math
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction

from poe2brain.crafting.equipped import _candidate, _shape, _start
from poe2brain.crafting.planner import CraftingPlanner
from poe2brain.crafting.workshop import WorkshopPool, can_add, mod_label, row_matches, site_row
from poe2brain.knowledge.service import KnowledgeService
from poe2brain.models.items import ItemRarity
from poe2brain.ninja.xml_inspector import decode_pob2_code_to_xml
from poe2brain.pob.bridge import Pob2Bridge
from poe2brain.pob.service import BuildService
from poe2brain.trade.craft_market import load_market


@dataclass
class Action:
    currencies: list
    cost: float
    removed: str
    rolls: list  # (PoB item text, mod ID or socket effect, unconditional probability)
    repeats: bool = False
    socket: dict | None = None
    stripped: str | None = None


def capped_attempts(cost, budget, chance, repeat):
    if not 0 < chance <= 1 or not 0 < cost <= budget:
        return 0, 0, 0
    n = Fraction(str(budget)) // Fraction(str(cost)) if repeat and chance < 1 else 1
    if n == 1:
        return 1, chance, cost
    success = -math.expm1(n * math.log1p(-chance))
    return n, success, cost * success / chance


def _affix_actions(pool, state, item, options, wanted, prices, budget, raw):
    actions = []
    variants = pool.forced[state.base.poe2db_slug]
    for name, omens in CraftingPlanner(pool)._candidate_action_pairs(state, wanted):
        lever = pool.resolve_lever(name)
        names = [name, *omens]
        if prices is not None and any(k not in prices for k in names):
            continue
        cost = 1 if prices is None else sum(prices[k] for k in names)
        if not 0 < cost <= budget or lever.max_item_level and state.ilvl > lever.max_item_level:
            continue
        chaos, exalt = "Chaos Orb" in name, "Exalted Orb" in name
        forced = lever.category in ("alloy", "perfect_or_corrupted_essence")
        if not (chaos or exalt or forced) or any(
            "Catalysing" in n or "Greater Exaltation" in n for n in omens
        ):
            continue
        side = next(
            (
                v.omen_side_constraint
                for n in omens
                if (v := pool.resolve_lever(n)).omen_side_constraint
            ),
            None,
        )
        removed, bare, repeat = "", state, False
        if chaos or forced:
            indices = pool._removable_indices(
                state, side_constraint=side, whittling="Omen of Whittling" in omens
            )
            if len(indices) != 1:
                continue
            old = state.mods[indices[0]]
            # Keep reservation, requirements and existing resistance coverage on the worn item.
            if re.search(
                r"Resistance|Spirit|Strength|Dexterity|Intelligence|Level of", old.stat_text
            ):
                continue
            removed = old.mod_id
            bare = replace(state, mods=[m for m in state.mods if m != old])
            # With only one removable affix, a miss leaves exactly the same next roll pool.
            repeat = chaos and not omens and sum(not m.fractured for m in state.mods) == 1
        if forced:
            entries = variants.get(name, {})
            if len(entries) != 1:
                continue
            m = next(iter(entries.values()))
            if m.mod_id not in wanted or not can_add(bare, m):
                continue
            check = pool.evaluate_action(state, {m.mod_id}, name, omens)
            if check.hit_probability < 1:
                continue
            eligible = [(m, 1)]
        else:
            eligible = pool.eligible_pool(
                bare,
                target_rarity=ItemRarity.RARE,
                min_mod_level=lever.min_mod_level_floor or 1,
                side_constraint=side if exalt else None,
            )
        total = sum(w for _, w in eligible)
        rolls = []
        for m, weight in eligible:
            if m.mod_id not in wanted or m.mod_id == removed or weight <= 0:
                continue
            step = {"currencies": names, "removed": removed, "added": m.mod_id}
            text = _candidate(item, state, False, options, [step], raw, roll_text=_low_roll)
            if text:
                rolls.append((text, m.mod_id, weight / total))
        if rolls:
            stripped = None
            if chaos:
                stripped = _candidate(
                    item, state, False, options, [{"currencies": names, "removed": removed}], raw
                )
                if not stripped:
                    continue
            actions.append(Action(names, cost, removed, rolls, repeat, stripped=stripped))
    return actions


def _low_roll(text):
    return re.sub(r"\((-?[\d.]+)[-–—](-?[\d.]+)\)", r"\1", text)


def _worn_labels(item, state, options):
    """Show actual rolls together when a single affix has two stat lines."""
    raw = [m["text"] for m in item["mods"] if m["kind"] == "explicit"]
    number = re.compile(r"\([\d.]+[-–—][\d.]+\)|\d+(?:\.\d+)?")
    labels, pos = {}, 0
    for mod in state.mods:
        entry = options[mod.mod_id]
        patterns = entry.stat_text.splitlines()
        actual = raw[pos : pos + len(patterns)]
        pos += len(patterns)
        row = site_row(entry)
        local = row.get("text", "").split(" / ") if row_matches(row, entry) else []
        lines = []
        for i, pattern in enumerate(patterns):
            if i >= len(actual) or _shape(pattern) != _shape(actual[i]):
                lines = [mod_label(entry)]
                break
            line = actual[i]
            if i < len(local) and number.findall(pattern) == number.findall(
                local[i].replace("—", "-").replace("–", "-")
            ):
                rolls = iter(number.findall(line))
                line = number.sub(lambda _, it=rolls: next(it), local[i])
            lines.append(line)
        side = "前缀" if mod.affix_side == "prefix" else "后缀"
        labels[mod.mod_id] = side + " · " + " / ".join(lines)
    return labels


def _socket_text(raw, current, index, new):
    """Let PoB regenerate socket stats from the rune names, retaining true implicits."""
    lines = raw.strip().splitlines()
    start = next((i for i, s in enumerate(lines) if s.startswith("Implicits: ")), None)
    if start is None or [s[6:] for s in lines[:start] if s.startswith("Rune: ")] != current:
        return None
    end = start + 1 + int(lines[start].split()[-1])
    implicits = [s for s in lines[start + 1 : end] if "{rune}" not in s]
    slots = [*current]
    slots[index : index + 1] = [new]
    header = [s for s in lines[:start] if not s.startswith("Rune: ")]
    return "\n".join(
        [
            *header,
            *["Rune: " + n for n in slots],
            f"Implicits: {len(implicits)}",
            *implicits,
            *lines[end:],
        ]
    )


def _socket_actions(item, raw, weights, prices, budget, level):
    count = item.get("runeSockets") or 0
    current = item.get("runes") or []
    if not count or len(current) > count:
        return []
    gear = item.get("type", "")
    if gear in ("Helmet", "Body Armour", "Gloves", "Boots"):
        gear = "Armour"
    elif gear in (
        "Bow",
        "Crossbow",
        "Quarterstaff",
        "Spear",
        "Mace",
        "One Handed Mace",
        "Two Handed Mace",
    ):
        gear = "Martial Weapon"
    ks = KnowledgeService()
    try:
        catalog = {
            a.name: a
            for kind in ("Rune", "Soul Core", "Idol")
            for a in ks.inspect_augment(kind, limit=500)
            if a.is_live_poe2
        }
    finally:
        ks.db.close()
    edits = (
        [len(current)]
        if len(current) < count
        else [
            i
            for i, old in enumerate(current)
            if old in catalog
            and catalog[old].can_overwrite_in_socket
            and not catalog[old].is_socket_bound
        ]
    )
    original_effects = [m["text"] for m in item.get("mods", []) if m["kind"] == "rune"]
    actions = []
    for a in catalog.values():
        effects = a.slot_effects.get(gear, [])
        cost = 1 if prices is None else prices.get(a.name)
        if (
            not cost
            or cost > budget
            or a.limit_count
            or a.is_socket_bound
            or a.required_level > level
            or a.name in current
            or not any(_shape(s) in weights for s in effects)
        ):
            continue
        # A distinct new socket line lets a pasted item confirm this substitution.
        signature = next((s for s in effects if s not in original_effects), None)
        if not signature:
            continue
        for i in edits:
            text = _socket_text(raw, current, i, a.name)
            if text:
                old = current[i] if i < len(current) else ""
                actions.append(
                    Action(
                        [a.name],
                        cost,
                        "",
                        [(text, signature, 1.0)],
                        socket={
                            "old": old,
                            "new": a.name,
                            "effect": signature,
                            "old_effects": catalog[old].slot_effects.get(gear, []) if old else [],
                            "restore": prices.get(old) if prices is not None else None,
                        },
                    )
                )
    return actions


def _choices(action, diffs, metric, budget):
    metric_attr = "full_dps_pct" if metric == "FullDPS" else "total_ehp_pct"
    miss_gain = 0.0
    if action.stripped:
        if action.stripped not in diffs:
            return
        miss_gain = min(0.0, getattr(diffs[action.stripped], metric_attr))
    wins = []
    for text, key, p in action.rolls:
        d = diffs.get(text)
        if (
            d is None
            or any(v < 0 for v in d.resist_deltas.values())
            or d.spirit_unreserved_delta < 0
        ):
            continue
        gain = getattr(d, metric_attr)
        if gain > 0.0001 and d.full_dps_pct >= -0.001 and d.total_ehp_pct >= -0.001:
            wins.append((gain, key, p, d))
    wins.sort(key=lambda row: -row[0])
    accepted, p, weighted = [], 0.0, 0.0
    for i, (gain, key, mass, d) in enumerate(wins):
        accepted.append(key)
        p = min(1.0, p + mass)
        weighted += gain * mass
        if i + 1 < len(wins) and wins[i + 1][0] == gain:
            continue
        n, success, spend = capped_attempts(action.cost, budget, p, action.repeats)
        yield (
            weighted / p * success + (1 - success) * miss_gain,
            {
                "accepted": list(accepted),
                "chance": p,
                "success": success,
                "cap": n,
                "expected": spend,
                "unit": action.cost,
                "maximum": n * action.cost,
                "gain": gain,
                "metric": metric,
                "diff": d.model_dump(),
                "removed": action.removed,
                "currencies": action.currencies,
                "socket": action.socket,
            },
        )


def recommend(report, item, budget, *, keep_sockets=False, materials_only=False):
    if not math.isfinite(budget) or budget < 0:
        raise ValueError("预算需要填写非负的有限数。")
    if budget == 0:
        return {"reason": "预算为零，保留当前装备。"}
    ranking = next(
        (r for r in report.get("suggestions", {}).get("affixes", []) if r["slot"] == item["slot"]),
        {},
    )
    weights = {_shape(k) for k in (ranking.get("craft_weights") or ranking.get("mods", []))}
    if not weights or not report.get("equipment_build_code") or not item.get("itemLevel"):
        return {"reason": "当前存档缺少这个部位的 PoB2 词缀收益或物等，请先重新分析角色。"}
    with WorkshopPool() as pool:
        base = next((b for b in pool.bases().values() if b.name == item["baseName"]), None)
        if not base:
            return {"reason": "当前词池未收录这个基底。"}
        state, reason = _start(pool, base, item, item["itemLevel"])
        if reason or state.rarity != ItemRarity.RARE:
            return {"reason": f"保留原件。{reason or '当前预算制作只评估已穿的稀有装备。'}"}
        code = report["equipment_build_code"]
        raw = (
            ET.fromstring(decode_pob2_code_to_xml(code)).findtext(
                f"./Items/Item[@id='{int(item['itemId'])}']"
            )
            or ""
        )
        if materials_only:
            # Each action consumes one attempt. Keep its named ingredients on the action.
            market, prices = {}, None
        else:
            try:
                market = load_market(socketables=True)
            except Exception:
                market = {}
            rate = market.get("ex_per_chaos")
            prices = {
                k: v / rate
                for k, v in market.get("prices", {}).items()
                if rate and v and math.isfinite(v)
            }
            prices["Chaos Orb"] = 1.0
        options = pool.options(base, state.ilvl)
        if any(m.mod_id not in options for m in state.mods):
            return {"reason": "未能核对装备的全部词缀，先保留原件。"}
        wanted = {k for k, m in options.items() if _shape(m.stat_text) in weights}
        actions = _affix_actions(pool, state, item, options, wanted, prices, budget, raw)
        if (
            not keep_sockets
            or not item.get("runes")
            or len(item["runes"]) < (item.get("runeSockets") or 0)
        ):
            actions.extend(
                _socket_actions(
                    item, raw, weights, prices, budget, report.get("identity", {}).get("level") or 1
                )
            )
        labels = _worn_labels(item, state, options)
        out = {
            "budget": budget,
            "materials_only": materials_only,
            "league": market.get("league"),
            "keep": list(labels.values()),
            "editable_count": sum(not m.fractured for m in state.mods),
            "initial": list(labels),
            "base": base.id,
            "ilvl": state.ilvl,
            "fractures": [m.mod_id for m in state.mods if m.fractured],
            "desecrated": [m.mod_id for m in state.mods if m.is_desecrated],
        }
        texts = list(dict.fromkeys(text for a in actions for text, _, _ in a.rolls))
        texts.extend(dict.fromkeys(a.stripped for a in actions if a.stripped))
        diffs = {}
        if texts:
            with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
                service.load_build(code)
                for i in range(0, len(texts), 32):
                    for d in service.diff_items_batch(texts[i : i + 32], target_slot=item["slot"]):
                        diffs[d.candidate_item_text] = d
        best, best_key, best_chance = None, None, 0.0
        for action in actions:
            for score, choice in _choices(action, diffs, ranking.get("metric"), budget):
                best_chance = max(best_chance, choice["success"])
                if choice["success"] < 0.5 or score <= 0:
                    continue
                key = (score, choice["success"], -choice["expected"])
                if best_key is None or key > best_key:
                    best, best_key = choice, key
        if not best:
            return {
                **out,
                "reason": "保留原件。可行方案在給定上限內未同時達到五成達標率及正預期收益。",
                "best_chance": best_chance,
            }
        removed = best["removed"]
        protected = [k for k in labels if k != removed]
        goals = []
        if best["socket"]:
            goals = [best["socket"]["effect"]]
        else:
            groups = defaultdict(list)
            for k in best["accepted"]:
                m = options[k]
                groups[_shape(m.stat_text)].append(m)
            for entries in groups.values():
                weakest = max(entries, key=lambda m: m.display_tier)
                tiers = sorted({m.display_tier for m in entries})
                goals.append(
                    f"{mod_label(weakest)}（可接受阶级 {', '.join('T' + str(t) for t in tiers)}）"
                )
            # The clipboard parser and the drop pool can give the same tier different IDs.
            equivalent = {(options[k].affix_side, options[k].stat_text) for k in best["accepted"]}
            best["accepted"] = [
                k for k, m in options.items() if (m.affix_side, m.stat_text) in equivalent
            ]
        return {
            **out,
            **best,
            "protected": protected,
            "keep": [labels[k] for k in protected],
            "edit": labels.get(removed),
            "labels": goals,
        }


def check_result(plan, state, options, rune_lines, attempts, remaining):
    from poe2brain.desktop_crafting import search_text
    from poe2brain.desktop_results import AFFIX_STATS

    if not isinstance(attempts, int) or attempts < 0:
        raise ValueError("已用次数须为非负整数。")
    mods = {m.mod_id: mod_label(options[m.mod_id]) for m in state.mods}
    info = {"mods": mods}
    missing = set(plan["protected"]) - mods.keys()
    missing.update(set(plan["fractures"]) - {m.mod_id for m in state.mods if m.fractured})
    missing.update(
        (set(plan["protected"]) & set(plan["desecrated"]))
        - {m.mod_id for m in state.mods if m.is_desecrated}
    )
    if missing:
        return {
            **info,
            "status": "停手",
            "reason": "已失去要保留的词缀："
            + "、".join(mod_label(options[k]) for k in sorted(missing)),
        }
    if state.rarity != ItemRarity.RARE:
        return {**info, "status": "停手", "reason": "物品稀有度已改变，原预算路线结束。"}
    socket = plan["socket"]
    editable = mods.keys() - set(plan["protected"])
    expected_count = len(plan["initial"]) + (0 if socket or plan["removed"] else 1)
    if socket:

        def normalized(s):
            for en, zh in AFFIX_STATS.items():
                s = s.replace(" to " + en, zh)
            return "".join(search_text(s).split()).replace("％", "%")

        hit = normalized(socket["effect"]) in {normalized(s) for s in rune_lines}
    else:
        hit = bool(editable.intersection(plan["accepted"]))
    if hit and len(mods) == expected_count:
        return {
            **info,
            "status": "达标停手",
            "reason": "已做到预算目标，保留条件满足。",
            "total": 0,
        }
    if len(mods) != expected_count and (
        socket or plan["removed"] or mods.keys() != set(plan["initial"])
    ):
        return {**info, "status": "停手", "reason": "装备的词缀结构已偏离这条路线。"}
    if attempts == 0 and mods.keys() != set(plan["initial"]):
        raise ValueError("装备已发生变化，请填入实际已用次数后核对。")
    left = max(0, plan["cap"] - attempts)
    if any(m.fractured and m.mod_id in editable for m in state.mods):
        return {**info, "status": "停手", "reason": "要洗的词缀已破裂，无法继续这条路线。"}
    if remaining is not None:
        left = min(left, Fraction(str(remaining)) // Fraction(str(plan["unit"])))
    if not left:
        reason = "已到次数或通货上限，保留这次结果。"
        if socket and not rune_lines:
            reason += "文本没有可核对的符文词缀，可用进阶复制再次核对。"
        return {**info, "status": "停手", "reason": reason}
    chance = plan["chance"]
    p = -math.expm1(left * math.log1p(-chance)) if chance < 1 else 1.0
    if plan.get("materials_only"):
        from collections import Counter

        return {
            **info,
            "status": "继续",
            "currencies": plan["currencies"],
            "reason": f"最多還可操作 {left} 次，期限內達標率 {p:.1%}。",
            "expected_units": {k: v * p / chance for k, v in Counter(plan["currencies"]).items()},
        }
    return {
        **info,
        "status": "继续",
        "currencies": plan["currencies"],
        "reason": f"本轮最多再做 {left} 次，最多花 {left * plan['unit']:.2f} 混沌石。"
        f"达标或到上限就停，剩余预算内达标率 {p:.1%}。",
        "budget_spend": plan["unit"] * p / chance,
    }
