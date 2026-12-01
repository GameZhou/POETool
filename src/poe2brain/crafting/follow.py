# SPDX-License-Identifier: GPL-3.0-only
"""Evaluate a pasted item against the original goals and replacement policy."""

import math
import re
from collections import Counter, defaultdict
from dataclasses import replace

from poe2brain.crafting.equipped_budget import _chaos_attempt, _staged_attempt
from poe2brain.crafting.planner import PriceBook
from poe2brain.crafting.workshop import (
    WorkshopPool,
    mod_label,
    route,
    row_matches,
    site_row,
    workshop_target,
)
from poe2brain.knowledge.tw_names import tw_name
from poe2brain.models.items import ItemRarity, ModDomain
from poe2brain.trade.craft_market import load_market
from poe2brain.trade.item_parser import parse_clipboard_item

ROLL = re.compile(r"\(([\d.]+)[—–\-]([\d.]+)\)|\d+(?:\.\d+)?")


def _translate_mods(item, options):
    from poe2brain.desktop_crafting import search_text

    chinese = [m for m in item.mods if re.search(r"[\u3400-\u9fff]", m.raw_text)]
    if not chinese:
        return

    def shape(text):
        return re.sub(r"\s+", "", search_text(ROLL.sub("#", text)))

    templates = defaultdict(set)
    for m in options.values():
        row = site_row(m)
        if not row_matches(row, m):
            continue
        for zh, en in zip(row["text"].split(" / "), m.stat_text.splitlines(), strict=False):
            if [r.groups() if r[1] else r[0] for r in ROLL.finditer(zh)] == [
                r.groups() if r[1] else r[0] for r in ROLL.finditer(en)
            ]:
                templates[shape(zh)].add(ROLL.sub("#", en))
    for m in chinese:
        choices = templates[shape(m.raw_text)]
        if len(choices) == 1:
            nums = iter(r[0] for r in ROLL.finditer(m.raw_text))
            m.raw_text = re.sub("#", lambda _, ns=nums: next(ns), next(iter(choices)))


def _read_state(pool, base, ilvl, raw, options, *, rune_lines=None):
    if not raw.strip():
        raise ValueError("请贴上包含基底、物品等级和全部词缀的装备文本。")

    # Chinese advanced-copy headers carry the affix side and tier outside the stat line.
    def header(match):
        text = match[0]
        for old, new in (
            ("破裂", "Fractured "),
            ("褻瀆", "Desecrated "),
            ("亵渎", "Desecrated "),
            ("固定詞綴", "Implicit Modifier"),
            ("固定词缀", "Implicit Modifier"),
            ("基底詞綴", "Implicit Modifier"),
            ("基底词缀", "Implicit Modifier"),
            ("前綴", "Prefix"),
            ("前缀", "Prefix"),
            ("後綴", "Suffix"),
            ("后缀", "Suffix"),
            ("詞綴", " Modifier "),
            ("词缀", " Modifier "),
            ("階級", "Tier"),
            ("阶级", "Tier"),
            ("等階", "Tier"),
            ("等阶", "Tier"),
            ("：", ":"),
            ("（", "("),
            ("）", ")"),
            ("「", '"'),
            ("」", '"'),
        ):
            text = text.replace(old, new)
        return text

    raw = re.sub(r"\{[^\n{}]*\}", header, raw)
    for text, flag in (
        ("已鏡像", "Mirrored"),
        ("已镜像", "Mirrored"),
        ("已聖化", "Sanctified"),
        ("已圣化", "Sanctified"),
    ):
        raw = re.sub(rf"(?m)^\s*{text}\s*$", flag, raw)
    item = parse_clipboard_item(raw)
    if item.rarity == ItemRarity.MAGIC and item.base_type != base.name:
        # A Chinese magic name can include a random prefix and suffix in the nameplate.
        from poe2brain.desktop_crafting import search_text

        name = search_text(item.base_type)
        known = search_text(tw_name(base.name))
        if not known.isascii() and known in name:
            matches = {
                b.name: len(label)
                for b in pool.bases().values()
                if (label := search_text(tw_name(b.name))) in name
            }
            if all(n == base.name or length < len(known) for n, length in matches.items()):
                item.base_type = base.name
    if item.base_type != base.name or item.item_level != ilvl:
        raise ValueError(f"本路线需要 {tw_name(base.name)}，物品等级 {ilvl}。请核对所贴装备。")
    if (
        item.corrupted
        or item.mirrored
        or item.sanctified
        or item.rarity not in (ItemRarity.NORMAL, ItemRarity.MAGIC, ItemRarity.RARE)
    ):
        return None, "这件装备的稀有度或锁定状态不允许继续这条制作路线。"
    if not item.identified or item.veiled_desecrated:
        raise ValueError("请先鉴定或揭露词缀，再贴上完整结果。")
    if rune_lines is not None:
        rune_lines.extend(m.raw_text for m in item.mods if m.domain == ModDomain.RUNE)
    _translate_mods(item, options)
    state = pool.parse_state_from_item(item)
    state.base = base
    if any(m.mod_id not in options for m in state.mods):
        raise ValueError(
            "有词缀未能对应当前基底的词池。请用 Ctrl+Alt+C 复制完整装备，暂缓使用通货。"
        )
    if any(m.domain == ModDomain.CRAFTED for m in item.mods):
        raise ValueError("含有未纳入本路线的工艺词缀，无法核算下一步。")
    pool.compatible(base, [options[m.mod_id] for m in state.mods])
    caps = state.max_slots_for_rarity()
    if state.prefix_count > caps[0] or state.suffix_count > caps[1]:
        raise ValueError("词缀数量超过上限，请核对进阶复制文本。")
    return state, ""


def _staged_tail(session, state, specs):
    """Match the actual item to a route checkpoint, allowing all qualifying tiers."""
    steps = session["steps"]
    expected = {k: {k} for k in session["initial"]}
    goals = {g.label: g.matching_mod_ids for g in specs}
    actual = {m.mod_id for m in state.mods}
    rarity = session["rarity"]
    for i, step in enumerate(steps):
        aliases = {k: next(iter(ids & actual), None) for k, ids in expected.items()}
        if all(aliases.values()) and state.rarity == rarity:
            extra = [m for m in state.mods if m.mod_id not in aliases.values()]
            tail = [{**s, "removed": aliases.get(s["removed"], s["removed"])} for s in steps[i:]]
            if not extra:
                return state, tail, []
            if len(extra) == 1 and not step["removed"] and step["added"] and not extra[0].fractured:
                prior = replace(state, mods=[m for m in state.mods if m != extra[0]])
                # Only undo a miss when removal deterministically restores this checkpoint.
                repair = []
                if extra[0].is_desecrated and not prior.has_desecrated:
                    repair = ["Orb of Annulment", "Omen of Light"]
                elif all(m.fractured for m in prior.mods):
                    repair = ["Orb of Annulment"]
                if repair and not actual.intersection(goals.get(step["goal"], {step["added"]})):
                    return prior, tail, repair
        if step["removed"]:
            expected.pop(step["removed"], None)
        if step["added"]:
            expected[step["added"]] = goals.get(step["goal"], {step["added"]})
        currency = step["currencies"][0]
        if "Transmutation" in currency:
            rarity = "magic"
        elif "Regal" in currency or "Essence" in currency:
            rarity = "rare"
    return None, [], []


def remaining_budget(attempt, original, market, repair, base_price, *, materials_only=False):
    if not attempt or "success" not in attempt:
        return {"note": (attempt or {}).get("unavailable", "缺少可验证的结果权重。")}
    p = attempt["success"]
    if p < 1 and not original.get("success"):
        return {"note": "同起点重试的期望未知。"}
    current = Counter(attempt["per_attempt"])
    current.update(repair)
    units = current.copy()
    if p < 1:
        for name, n in original.get("units", {}).items():
            units[name] += (1 - p) * n
    copies = (1 - p) / original["success"] if p < 1 else 0.0
    if materials_only:
        return {
            "units": dict(units),
            "this_item": dict(current),
            "first_stop": attempt.get("first_stop"),
            "replacements": copies,
            "spare_bases": copies,
            "success": p,
        }
    prices = market.get("prices", {})
    rate = market.get("ex_per_chaos")
    missing = sorted(n for n in units if not prices.get(n))
    cost = sum(prices[n] * qty for n, qty in units.items()) / rate if rate and not missing else None
    if set(units) == {"Chaos Orb"}:
        cost, missing = units["Chaos Orb"], []
    return {
        "units": dict(units),
        "this_item": dict(current),
        "first_stop": attempt.get("first_stop"),
        "replacements": copies,
        "success": p,
        "materials": cost,
        "missing": missing,
        "total": cost + copies * (base_price or 0)
        if cost is not None and (not copies or base_price is not None)
        else None,
    }


def assess(session, raw, base_price=None, *, attempts=0, remaining=None):
    if base_price is not None and (not math.isfinite(base_price) or base_price < 0):
        raise ValueError("同起点单价须为非负有限数。")
    with WorkshopPool() as pool:
        base = pool.bases()[session["base"]]
        ilvl = int(session["ilvl"])
        options = pool.options(base, ilvl)
        if "cap" in session:
            from poe2brain.crafting.affordable import check_result

            if remaining is not None and (not math.isfinite(remaining) or remaining < 0):
                raise ValueError("剩余预算须为非负有限数。")
            runes = []
            state, reason = _read_state(pool, base, ilvl, raw, options, rune_lines=runes)
            if reason:
                return {"status": "停手", "reason": reason}
            return check_result(session, state, options, runes, attempts, remaining)
        specs = [workshop_target(pool, base, options[k], ilvl) for k in session["target"] if k]
        if not specs:
            raise ValueError("请至少选择一个目标词缀。")
        state, reason = _read_state(pool, base, ilvl, raw, options)
        if reason:
            return {"status": "停手", "reason": reason}
        ids = {m.mod_id for m in state.mods}
        protected = set(session.get("protected", ()))
        fractures = set(session.get("fractures", ()))
        if session.get("fractured"):
            fractures.add(session["fractured"])
        lost = (protected - ids) | (fractures - {m.mod_id for m in state.mods if m.fractured})
        lost |= set(session.get("desecrated", ())).intersection(protected) - {
            m.mod_id for m in state.mods if m.is_desecrated
        }
        info = {
            "matched": [s.label for s in specs if s.is_satisfied_by(state)],
            "goals": [s.label for s in specs],
            "mods": {m.mod_id: mod_label(options[m.mod_id]) for m in state.mods},
        }
        if lost:
            return {
                **info,
                "status": "停手",
                "reason": "已失去要保留的词缀："
                + "、".join(mod_label(options[k]) for k in sorted(lost)),
            }
        if len(info["matched"]) == len(specs):
            return {
                **info,
                "status": "达标停手",
                "reason": "目标词缀和保留条件均已满足。",
                "total": 0,
            }
        materials_only = bool(session.get("materials_only"))
        if materials_only:
            market = {}
        else:
            try:
                market = load_market(session.get("league") or "")
            except Exception:
                market = {}
        if "steps" not in session:
            from poe2brain.crafting.route_cost import PolicyCosts

            policies = (
                PolicyCosts(pool, state, specs, market).ranked()
                if market.get("ex_per_chaos")
                else []
            )
            if policies and policies[0]["steps"]:
                best = policies[0]
                step = best["steps"][0]
                currencies = step["currencies"]
                sequential = len(currencies) > 1 and not currencies[1].startswith("Omen of ")
                return {
                    **info,
                    "status": "继续",
                    "currencies": currencies[:1] if sequential else currencies,
                    "reason": "先准备可替换的词缀，操作后重新粘贴。"
                    if sequential
                    else step["goal"],
                    "total": best["expected_chaos"],
                }
            prices = PriceBook.build(
                {v.name: 1 for v in pool.list_levers()}, use_fallback_prices=False
            )
            steps = route(pool, state, specs, prices, keep_ids=protected)
            if steps:
                return {
                    **info,
                    "status": "继续",
                    "currencies": steps[0]["currencies"],
                    "reason": steps[0]["goal"],
                    "note": "此状态缺少完整的重试预算。",
                }
            return {
                **info,
                "status": "停手",
                "reason": "从当前状态未找到通往所选目标的可验证路线。",
            }
        original = session["original_budget"]
        repair = []
        if original.get("policy") == "chaos":
            editable = [m for m in state.mods if m.mod_id not in protected]
            if (
                state.rarity != session["rarity"]
                or len(state.mods) != len(session["initial"])
                or any(m.fractured for m in editable)
            ):
                return {
                    **info,
                    "status": "停手",
                    "reason": "当前装备已偏离这条混沌石路线的起点结构。",
                }
            currencies = session["steps"][0]["currencies"]
            steps = [{"currencies": currencies, "removed": m.mod_id} for m in editable]
            attempt = _chaos_attempt(pool, state, steps, specs)
            reason = "保留词缀仍在，继续洗剩余目标。"
        else:
            prior, steps, repair = _staged_tail(session, state, specs)
            if not steps:
                return {
                    **info,
                    "status": "停手",
                    "reason": "本件已偏离所选路线，也没有能确定回到上一步的补救。",
                }
            attempt = _staged_attempt(pool, prior, steps, specs)
            currencies = repair or steps[0]["currencies"]
            reason = "先移除这次未命中的词缀，恢复上一步。" if repair else steps[0]["goal"]
        return {
            **info,
            "status": "继续",
            "currencies": currencies,
            "reason": reason,
            **remaining_budget(
                attempt,
                original,
                market,
                repair,
                base_price,
                materials_only=bool(session.get("materials_only")),
            ),
        }
