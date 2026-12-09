# SPDX-License-Identifier: GPL-3.0-only
"""Patch-matched desktop affix catalogue and conditional crafting routes."""

import json
import re
from dataclasses import replace
from functools import cache, lru_cache

from poe2brain.config import POE2_PATCH, get_cache_dir
from poe2brain.crafting.planner import CraftingPlanner, PriceBook
from poe2brain.crafting.pool import BaseItemEntry, CraftingMod, CraftingState, ModPoolEngine
from poe2brain.crafting.route_cost import PolicyCosts
from poe2brain.desktop_rules import preview_enabled
from poe2brain.knowledge.tw_names import tw_name
from poe2brain.models.common import AffixSide
from poe2brain.models.items import ItemRarity
from poe2brain.trade.craft_market import load_market


@lru_cache(maxsize=1)
def translations():
    path = get_cache_dir() / "locale" / f"poe2db-craft-tw-{POE2_PATCH}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("patch") != POE2_PATCH:
            return {}
        data["normal_by_id"] = {
            key: row
            for base in data.get("mods", {}).values()
            for key, row in base.get("normal", {}).items()
        }
        return data
    except (OSError, ValueError):
        return {}


def slot_limit(base_limit, implicits, side):
    pattern = rf"([+-]\d+) {side} Modifiers? allowed"
    return max(0, base_limit + sum(int(n) for n in re.findall(pattern, " ".join(implicits), re.I)))


def site_row(mod):
    rows = translations().get("mods", {}).get(mod.base_group_slug, {})
    return rows.get(mod.source_pool, {}).get(mod.mod_id) or rows.get(mod.mod_id, {})


class WorkshopPool(ModPoolEngine):
    def __init__(self):
        super().__init__()
        self.forced = {}

    def get_mod_tiers(self, base_slug, source_pool=None):
        if base_slug not in self._mods_by_slug:
            entries = super().get_mod_tiers(base_slug)
            mechanics = translations().get("mechanics", {}).get("groups", {})
            for index, entry in enumerate(entries):
                row = site_row(entry)
                families = list(entry.families)
                api_row = mechanics.get(entry.mod_id)
                if api_row and api_row[:2] == [entry.required_level, entry.affix_side.value]:
                    families.extend(api_row[2])
                elif row_matches(row, entry) and row.get("families"):
                    families.extend(row["families"])
                entries[index] = replace(entry, families=tuple(dict.fromkeys(families)))
            self._mods_by_slug[base_slug] = entries
            forced = {}
            for entry in entries:
                if entry.currency_name:
                    forced.setdefault(entry.currency_name, {})[entry.mod_id] = entry
            self.forced[base_slug] = forced
        return super().get_mod_tiers(base_slug, source_pool)

    def bases(self):
        rows = self._conn.execute("""
            SELECT * FROM base_items b WHERE is_live_poe2=1 AND name NOT LIKE '[DNT%'
              AND EXISTS(SELECT 1 FROM mod_tiers m WHERE m.base_group_slug=b.poe2db_slug)
            ORDER BY name, id
        """)
        return {
            r["id"]: BaseItemEntry(
                r["id"],
                r["name"],
                r["item_class"],
                r["poe2db_slug"],
                r["drop_level"],
                slot_limit(r["max_prefixes"], json.loads(r["implicits_json"]), "Prefix"),
                slot_limit(r["max_suffixes"], json.loads(r["implicits_json"]), "Suffix"),
                tuple(json.loads(r["tags_json"])),
                tuple(json.loads(r["implicits_json"])),
                True,
            )
            for r in rows
        }

    def options(self, base, ilvl):
        tags = CraftingState(base, ilvl).effective_tags()
        return {
            m.mod_id: m
            # The same game ID may also be granted by an essence.
            for m in sorted(
                self.get_mod_tiers(base.poe2db_slug), key=lambda e: e.source_pool == "normal"
            )
            if m.required_level <= ilvl
            and m.affix_side in (AffixSide.PREFIX, AffixSide.SUFFIX)
            and (
                m.source_pool in ("essence", "perfect_essence", "desecrated")
                or (m.source_pool == "normal" and m.weight > 0 and self._is_tag_eligible(m, tags))
            )
        }

    def compatible(self, base, selected):
        families = set()
        for mod in selected:
            overlap = families.intersection(mod.families)
            if overlap:
                raise ValueError("词缀互斥，同组只能选一条（" + "、".join(sorted(overlap)) + "）。")
            families.update(mod.families)
        if sum(m.source_pool == "desecrated" for m in selected) > 1:
            raise ValueError("同一件物品最多保留一条亵渎词缀。")
        if not any(m.adds_tags for m in selected):
            return

        # A one-way spawn block permits a particular order. Reject only if no order works.
        @cache
        def possible(mask):
            tags = set(base.tags) | {"default"}
            for i, mod in enumerate(selected):
                if mask & (1 << i):
                    tags.update(mod.adds_tags)
            if mask == (1 << len(selected)) - 1:
                return True
            return any(
                not mask & (1 << i)
                and (mod.source_pool != "normal" or self._is_tag_eligible(mod, tags))
                and possible(mask | (1 << i))
                for i, mod in enumerate(selected)
            )

        if not possible(0):
            raise ValueError("这些词缀的生成标签相互封锁，没有可行的添加顺序。")


def row_matches(row, mod):
    return row.get("level") == mod.required_level and row.get("side") == mod.affix_side


def roll_numbers(text):
    # The site can reorder the clauses of a translated modifier.
    return sorted(re.findall(r"\d+(?:\.\d+)?", text))


def forced_description(mod):
    card = translations().get("effects", {}).get(mod.currency_name, "")
    groups = {}
    scope = None
    for line in card.split(" / "):
        if ": " in line:
            scope, line = line.split(": ", 1)
            groups[scope] = []
        if scope:
            groups[scope].append(line)
    group_name = re.sub(r"(?:_(?:str|dex|int))+$", "", mod.base_group_slug)
    item_class = tw_name(group_name.replace("_", " "))
    matches = {
        k: " / ".join(v)
        for k, v in groups.items()
        if roll_numbers(" / ".join(v)) == roll_numbers(mod.stat_text)
    }
    for scope, text in matches.items():
        if item_class in scope.split("或"):
            return text
    texts = set(matches.values())
    return texts.pop() if len(texts) == 1 else mod.stat_text


def mod_label(mod):
    row = site_row(mod)
    if mod.currency_name and " or " in mod.stat_text:
        specific = translations().get("normal_by_id", {}).get(mod.mod_id, {})
        if row_matches(specific, mod) and roll_numbers(specific["text"]) == roll_numbers(
            mod.stat_text
        ):
            row = specific
    # Names/ranges from a newer site revision must not change a patch-stamped roll.
    matched = row_matches(row, mod)
    text = mod.stat_text
    if matched and roll_numbers(row["text"]) == roll_numbers(text):
        text = row["text"]
    elif mod.currency_name:
        text = forced_description(mod)
    source = {"essence": "精髓", "perfect_essence": "精髓", "desecrated": "褻瀆"}.get(
        mod.source_pool
    )
    if mod.currency_name:
        source = tw_name(mod.currency_name)
    name = row.get("name") if matched else mod.affix_name
    if source == name:
        name = None
    tier = f"T{mod.display_tier}"
    if mod.source_pool in ("essence", "perfect_essence"):
        tier = (
            "合金限定"
            if mod.is_alloy or (mod.currency_name or "").endswith("Alloy")
            else "精髓限定"
        )
    return " · ".join(filter(None, (tier, text.replace("\n", " / "), name, source)))


def workshop_target(pool, base, mod, ilvl):
    spec = pool.resolve_target(
        base.poe2db_slug, {"mod_id": mod.mod_id, "source_pool": mod.source_pool}, ilvl
    )
    if mod.source_pool in ("essence", "perfect_essence"):
        # Forced rows can all have display tier 1 even when the currencies grant
        # different magnitudes. Compare only identical stat ladders and sides.
        shape = re.sub(r"\d+(?:\.\d+)?", "#", mod.stat_text)
        entries = tuple(
            m
            for m in pool.get_mod_tiers(base.poe2db_slug, mod.source_pool)
            if m.mod_type == mod.mod_type
            and m.affix_side == mod.affix_side
            and m.family_id == mod.family_id
            and mod.required_level <= m.required_level <= ilvl
            and (
                m.mod_id == mod.mod_id
                or (
                    m.required_level > mod.required_level
                    and re.sub(r"\d+(?:\.\d+)?", "#", m.stat_text) == shape
                )
            )
        )
    else:
        entries = tuple(m for m in spec.matching_entries if m.affix_side == mod.affix_side)
    return replace(
        spec,
        label=mod_label(mod),
        matching_entries=entries,
        matching_mod_ids=frozenset(m.mod_id for m in entries),
    )


def _transition(pool, state, target, all_targets, prices, *, difficulty=3):
    """Choose an add/forced replacement for this target along a successful branch."""
    ids = set(target.matching_mod_ids)
    protected = {m.mod_id for m in state.mods if m.mod_id in all_targets}
    choices = []
    variants = pool.forced[state.base.poe2db_slug]
    for name, entries in variants.items():
        if len(entries) > 1 and ids.intersection(entries):
            choices.extend(
                variant_transitions(pool, state, target, protected, prices, name, entries)
            )
    for name, omens in CraftingPlanner(pool)._candidate_action_pairs(state, ids):
        if (omens and difficulty < 3) or ("Chaos Orb" in name and difficulty == 1):
            continue
        lever = pool.resolve_lever(name)
        replace = lever.category in ("alloy", "perfect_or_corrupted_essence")
        if name in ("Fracturing Orb", "Orb of Alchemy") or len(variants.get(name, {})) > 1:
            continue
        if "Chaos Orb" in name:
            if any(not m.fractured and m.mod_id not in protected for m in state.mods):
                transition = chaos_transition(pool, state, target, protected, prices, lever, omens)
                if transition:
                    choices.append(transition)
            continue
        if lever.category == "bone" and not any(
            m.source_pool == "desecrated" for m in target.matching_entries
        ):
            continue
        try:
            result = pool.evaluate_action(state, ids, name, omens, protected_mod_ids=protected)
        except ValueError:
            continue
        if not result.hit_probability or not result.matching_tiers:
            continue
        cost = prices.action_cost(lever, result.omens)
        if cost is None:
            continue
        matches = [m for m in result.matching_tiers if m.mod_id in ids]
        if not matches:
            continue
        mod = max(matches, key=lambda m: (m.weight, -m.display_tier))
        nxt = state.clone()
        if "Transmutation" in name:
            nxt.rarity = ItemRarity.MAGIC
        if "Regal" in name or lever.category == "essence":
            nxt.rarity = ItemRarity.RARE
        removed = None
        side = next((o.omen_side_constraint for o in result.omens if o.omen_side_constraint), None)
        if lever.category == "bone" and state.has_abyss_mark:
            removed = next(m for m in nxt.mods if m.is_abyss_mark)
            if removed.mod_id in protected:
                continue
            nxt.mods.remove(removed)
        elif lever.category == "bone" and "overwrite" in result.notes.lower():
            continue
        if replace:
            candidates = pool._removable_indices(nxt, side_constraint=side)
            for index in candidates:
                old = nxt.mods[index]
                trial = nxt.clone()
                trial.mods.pop(index)
                if old.mod_id not in protected and can_add(trial, mod):
                    nxt, removed = trial, old
                    break
            if removed is None:
                continue
        if not can_add(nxt, mod):
            continue
        nxt.mods.append(CraftingMod.from_entry(mod, is_desecrated=lever.category == "bone"))
        # For a replacement, only count the displayed removal branch.
        p = 1 / len(candidates) if replace else result.hit_probability
        step = {
            "currencies": [name, *omens],
            "chance": p,
            "cost": cost,
            "goal": target.label,
            "removed": removed.mod_id if removed else "",
            "added": mod.mod_id,
            "example": mod_label(mod),
            "loss": result.collateral_remove_probability,
        }
        choices.append((cost / p, step, nxt))
    if difficulty == 1:
        choices = [row for row in choices if not row[1]["loss"]]
    return min(choices, key=lambda row: (row[1]["loss"], row[0]), default=None)


def variant_transitions(pool, state, target, protected, prices, name, entries):
    """The card specifies several possible outcomes but publishes no relative odds."""
    lever = pool.resolve_lever(name)
    if lever.max_item_level and state.ilvl > lever.max_item_level:
        return
    cost = prices.price_of(lever)
    if cost is None:
        return
    if lever.category == "essence" and state.rarity == ItemRarity.MAGIC:
        indices = [None]
    elif lever.category == "perfect_or_corrupted_essence" and state.rarity == ItemRarity.RARE:
        indices = pool._removable_indices(state)
    else:
        return
    loss = sum(i is not None and state.mods[i].mod_id in protected for i in indices)
    for index in indices:
        nxt = state.clone()
        nxt.rarity = ItemRarity.RARE
        old = nxt.mods.pop(index) if index is not None else None
        if old and old.mod_id in protected:
            continue
        for mid in sorted(target.matching_mod_ids.intersection(entries)):
            mod = entries[mid]
            if mod.required_level > state.ilvl or not can_add(nxt, mod):
                continue
            branch = nxt.clone()
            branch.mods.append(CraftingMod.from_entry(mod))
            step = {
                "currencies": [name],
                "cost": cost,
                "chance": None,
                "goal": target.label,
                "removed": old.mod_id if old else "",
                "added": mod.mod_id,
                "example": mod_label(mod),
                "loss": loss / len(indices),
            }
            yield float("inf"), step, branch


def chaos_transition(pool, state, target, protected, prices, lever, omens):
    tools = [pool.resolve_lever(n) for n in omens]
    cost = prices.action_cost(lever, tools)
    if cost is None or (lever.max_item_level and state.ilvl > lever.max_item_level):
        return None
    side = next((o.omen_side_constraint for o in tools if o.omen_side_constraint), None)
    indices = pool._removable_indices(
        state, side_constraint=side, whittling="Omen of Whittling" in omens
    )
    branches = []
    for index in indices:
        old = state.mods[index]
        if old.mod_id in protected:
            continue
        nxt = state.clone()
        nxt.mods.pop(index)
        eligible = pool.eligible_pool(
            nxt, target_rarity=ItemRarity.RARE, min_mod_level=lever.min_mod_level_floor or 1
        )
        hits = [(m, w) for m, w in eligible if m.mod_id in target.matching_mod_ids]
        if not hits:
            continue
        mod = max(hits, key=lambda pair: pair[1])[0]
        prob = sum(w for _, w in hits) / sum(w for _, w in eligible) / len(indices)
        nxt.mods.append(CraftingMod.from_entry(mod))
        loss = sum(state.mods[i].mod_id in protected for i in indices) / len(indices)
        step = {
            "currencies": [lever.name, *omens],
            "chance": prob,
            "cost": cost,
            "goal": target.label,
            "removed": old.mod_id,
            "added": mod.mod_id,
            "example": mod_label(mod),
            "loss": loss,
        }
        branches.append((cost / prob, step, nxt))
    return min(branches, key=lambda row: row[0], default=None)


def annul_step(pool, state, index, protected, prices):
    mod = state.mods[index]
    ann = pool.resolve_lever("Orb of Annulment")
    side = "Sinistral" if mod.affix_side == AffixSide.PREFIX else "Dextral"
    candidates = [None, f"Omen of {side} Annulment"]
    if mod.is_desecrated:
        candidates.append("Omen of Light")
    ranked = []
    for name in candidates:
        omen = pool.resolve_lever(name) if name else None
        indices = pool._removable_indices(
            state,
            side_constraint=omen.omen_side_constraint if omen else None,
            only_desecrated=name == "Omen of Light",
        )
        cost = prices.action_cost(ann, [omen] if omen else [])
        if index not in indices or cost is None:
            continue
        loss = sum(state.mods[i].mod_id in protected for i in indices) / len(indices)
        step = {
            "currencies": [ann.name, *([name] if name else [])],
            "cost": cost,
            "chance": 1 / len(indices),
            "goal": "移除指定词缀，腾出位置",
            "removed": mod.mod_id,
            "example": "",
            "loss": loss,
        }
        ranked.append((loss, cost * len(indices), step))
    return min(ranked, key=lambda row: row[:2])[2] if ranked else None


def can_add(state, mod):
    capacity = (
        state.has_open_prefix() if mod.affix_side == AffixSide.PREFIX else state.has_open_suffix()
    )
    return capacity and not set(mod.families).intersection(state.blocked_families())


def route(pool, state, specs, prices, *, difficulty=3, keep_ids=()):
    all_targets = set(keep_ids).union(*(spec.matching_mod_ids for spec in specs))
    visited = set()

    def walk(current):
        missing = [spec for spec in specs if not spec.is_satisfied_by(current)]
        if not missing:
            return []
        key = current.rarity, tuple(sorted((m.mod_id, m.is_desecrated) for m in current.mods))
        if key in visited:
            return None
        visited.add(key)
        choices = [
            _transition(pool, current, spec, all_targets, prices, difficulty=difficulty)
            for spec in missing
        ]
        for _, step, nxt in sorted(filter(None, choices), key=lambda row: (row[1]["loss"], row[0])):
            tail = walk(nxt)
            if tail is not None:
                return [step, *tail]
        # The existing item can block a target by family, tags, or a full side.
        for i, mod in enumerate(current.mods):
            if difficulty < 3 or mod.mod_id in all_targets or mod.fractured:
                continue
            if keep_ids and not mod.adds_tags and not any(
                m.affix_side == mod.affix_side or set(m.families).intersection(mod.families)
                for spec in missing for m in spec.matching_entries
            ):
                continue
            nxt = current.clone()
            nxt.mods.pop(i)
            removal = annul_step(pool, current, i, all_targets, prices)
            if removal is None:
                continue
            tail = walk(nxt)
            if tail is not None:
                return [removal, *tail]
        # A guaranteed essence or desecration can require a higher starting rarity.
        if current.rarity != ItemRarity.RARE:
            name, rarity = (
                ("Orb of Transmutation", ItemRarity.MAGIC)
                if current.rarity == ItemRarity.NORMAL
                else ("Regal Orb", ItemRarity.RARE)
            )
            reserved = {f for spec in specs for m in spec.matching_entries for f in m.families}
            eligible = pool.eligible_pool(current, target_rarity=rarity)
            fillers = [
                (m, w) for m, w in eligible if not set(m.families) & reserved and not m.adds_tags
            ]
            if fillers and prices.price_of(pool.resolve_lever(name)) is not None:
                mod, weight = max(fillers, key=lambda pair: pair[1])
                nxt = current.clone()
                nxt.rarity = rarity
                nxt.mods.append(CraftingMod.from_entry(mod))
                tail = walk(nxt)
                if tail is not None:
                    return [
                        {
                            "currencies": [name],
                            "cost": prices.price_of(pool.resolve_lever(name)),
                            "chance": weight / sum(w for _, w in eligible),
                            "goal": "提升稀有度，以下按示例词缀继续",
                            "removed": "",
                            "added": mod.mod_id,
                            "example": mod_label(mod),
                            "loss": 0,
                        },
                        *tail,
                    ]
        return None

    return walk(state)


def calculate(request):
    with WorkshopPool() as pool:
        base = pool.bases().get(request["base"])
        ilvl = int(request["ilvl"])
        if not base or not 1 <= ilvl <= 100:
            raise ValueError("请从列表选择基底，物品等级范围为 1–100。")
        options = pool.options(base, ilvl)
        mode = request.get("mode")
        sets = {}
        for key in (("initial",) if mode == "initial_upgrade" else ("initial", "target")):
            slots = request[key]
            if len(slots) != 6:
                raise ValueError("每组需要三个前缀栏与三个后缀栏。")
            selected = []
            for i, value in enumerate(slots):
                if not value:
                    continue
                side = AffixSide.PREFIX if i < 3 else AffixSide.SUFFIX
                cap = base.max_prefixes if i < 3 else base.max_suffixes
                mod = options.get(value)
                if not mod or mod.affix_side != side or i % 3 >= cap:
                    raise ValueError("词缀与当前基底、物品等级或前后缀栏不匹配。")
                selected.append(mod)
            pool.compatible(base, selected)
            sets[key] = selected
        fractured = request.get("fractured")
        if fractured and fractured not in request["initial"]:
            raise ValueError("请选择已有词缀再标记破裂。")
        desecrated = request.get("desecrated") if preview_enabled() else None
        if desecrated and desecrated not in request["initial"]:
            raise ValueError("请选择已有词缀再标记亵渎。")
        state = CraftingState(
            base,
            ilvl,
            mods=[
                CraftingMod.from_entry(
                    m,
                    fractured=m.mod_id == fractured,
                    is_desecrated=True if m.mod_id == desecrated else None,
                )
                for m in sets["initial"]
            ],
        )
        if sum(m.is_desecrated for m in state.mods) > 1:
            raise ValueError("装备最多容纳一条亵渎词缀。")
        if any(m.is_desecrated and m.fractured for m in state.mods) and preview_enabled():
            raise ValueError("同一条词缀不能同时标为亵渎和破裂。")
        if request["rarity"] == "auto":
            if state.mods:
                state.rarity = (
                    ItemRarity.RARE
                    if fractured
                    or desecrated
                    or max(state.prefix_count, state.suffix_count) > 1
                    or any(m.source_pool != "normal" for m in sets["initial"])
                    else ItemRarity.MAGIC
                )
        elif request["rarity"] in ("normal", "magic", "rare"):
            state.rarity = ItemRarity(request["rarity"])
        else:
            raise ValueError("请选择普通、魔法或稀有物品。")
        caps = state.max_slots_for_rarity()
        if state.rarity != ItemRarity.RARE and (
            fractured or desecrated or any(m.source_pool != "normal" for m in sets["initial"])
        ):
            raise ValueError("破裂或特殊来源的初始词缀需要稀有物品。")
        if state.prefix_count > caps[0] or state.suffix_count > caps[1]:
            raise ValueError("初始词缀数量超过所选稀有度的上限。")
        if mode == "initial_upgrade":
            from poe2brain.crafting.initial_upgrade import recommend

            return recommend(pool, state, options, request.get("code"), request.get("objective"))

        specs = [workshop_target(pool, base, m, ilvl) for m in sets["target"]]
        result = {
            "base": tw_name(base.name),
            "ilvl": ilvl,
            "rarity": state.rarity.value,
            "targets": [s.label for s in specs],
            "matched": sum(s.is_satisfied_by(state) for s in specs),
            "initial": [mod_label(m) for m in sets["initial"]],
            "source": base.poe2db_slug,
            "satisfied": [s.label for s in specs if s.is_satisfied_by(state)],
            "estimated_weights": any(
                m.weight_confidence == "equal_unmeasured" for m in options.values()
            ),
            "site_data": bool(translations().get("mods", {}).get(base.poe2db_slug)),
            "mechanics_version": translations().get("mechanics", {}).get("version"),
        }
        if preview_enabled():
            result["weight_patch"] = POE2_PATCH
            if mode == "odds":
                ids = {mid for spec in specs for mid in spec.matching_mod_ids}
                fracture = pool.evaluate_action(state, ids, "Fracturing Orb")
                result["fracture"] = {
                    "usable": state.can_fracture,
                    "already_fractured": state.has_fractured,
                    "candidates": [result["initial"][i] for i in state.fracturable_indices],
                    "hits": fracture.target_weight,
                    "chance": fracture.hit_probability if specs and state.can_fracture else None,
                }
        if result["matched"] == len(specs):
            return {**result, "steps": [], "complete": True, "expected_chaos": 0.0, "routes": []}
        try:
            market = load_market(request.get("league", ""))
        except Exception as exc:
            market = {
                "league": request.get("league") or "自动",
                "prices": {},
                "ex_per_chaos": None,
                "error": f"未能取得赛季行情。{exc}",
            }
        result["market"] = {k: v for k, v in market.items() if k != "prices"}
        quotes = market["prices"]
        rate = market["ex_per_chaos"]
        # Unit weights are for structural feasibility only. Every price displayed or
        # used in a budget below must have a corresponding API quote.
        structural = {lv.name: 1.0 for lv in pool.list_levers()}
        prices = PriceBook.build(structural, use_fallback_prices=False)
        if request.get("mode") == "odds":
            actions = CraftingPlanner(pool).evaluate_step(
                base.name,
                ilvl,
                specs,
                starting_state=state,
                protect_existing_targets=False,
                currency_prices_ex=structural,
                use_fallback_prices=False,
            )
            odds = [
                a.model_dump()
                for a in actions
                if a.hit_probability > 0
                and a.lever_id != "fracturing_orb"
                and len(pool.forced[base.poe2db_slug].get(a.action_label.split(" + ")[0], {})) <= 1
            ]
            for a in odds:
                currencies = a["action_label"].split(" + ")
                cost = (
                    sum(quotes[n] for n in currencies)
                    if all(n in quotes for n in currencies)
                    else None
                )
                a["step_cost_exalted"] = cost
                a["step_cost_chaos"] = cost / rate if cost is not None and rate else None
                a["expected_cost_to_hit_exalted"] = (
                    cost / a["hit_probability"] if cost is not None else None
                )
            unknown = set()
            protected = {
                m.mod_id for m in state.mods if any(m.mod_id in s.matching_mod_ids for s in specs)
            }
            for s in specs:
                if s.is_satisfied_by(state):
                    continue
                for name, entries in pool.forced[base.poe2db_slug].items():
                    if (
                        len(entries) > 1
                        and s.matching_mod_ids.intersection(entries)
                        and next(
                            variant_transitions(pool, state, s, protected, prices, name, entries),
                            None,
                        )
                    ):
                        unknown.add(name)
            odds.sort(
                key=lambda a: (
                    a["expected_cost_to_hit_exalted"] is None,
                    a["expected_cost_to_hit_exalted"] or 0.0,
                )
            )
            names = {n for a in odds for n in a["action_label"].split(" + ")} | unknown
            return {
                **result,
                "odds": odds,
                "unknown_odds": sorted(unknown),
                "effects": currency_effects(pool, names),
                "unit_prices_chaos": {n: quotes[n] / rate for n in names & quotes.keys()}
                if rate
                else {},
            }
        solver = PolicyCosts(pool, state, specs, market) if rate else None
        routes = solver.ranked(quantiles=request.get("budget", False)) if solver else []
        if routes and request.get("budget"):
            if solver.quantiles:
                result["quantiles"] = solver.quantiles
            else:
                result["quantile_note"] = (
                    "此路线的长尾模拟未收敛，分位数暂缺。期望总成本由状态转移单独计算。"
                )
        if solver:
            result["unranked"] = sorted(
                n
                for n, variants in pool.forced[base.poe2db_slug].items()
                if len(variants) > 1
                and (state.rarity != ItemRarity.RARE or pool.resolve_lever(n).category != "essence")
                and any(
                    not s.is_satisfied_by(state) and s.matching_mod_ids.intersection(variants)
                    for s in specs
                )
            )
        names = set()
        for candidate in routes:
            for rule in candidate["policy"]:
                names.update(rule["currencies"])
            for step in candidate["steps"]:
                step["cost_chaos"] = step["cost"] / rate
                names.update(step["currencies"])
            for currencies in candidate["recovery"]:
                names.update(currencies)
        if routes:
            steps = routes[0]["steps"]
        else:
            steps = route(pool, state, specs, prices)
            if solver and steps and "Orb of Annulment" in solver.missing_prices:
                names.add("Orb of Annulment")
            for step in steps or ():
                if step["removed"] in options:
                    step["removed"] = mod_label(options[step["removed"]])
                currencies = step["currencies"]
                names.update(currencies)
                step["cost"] = (
                    sum(quotes[n] for n in currencies)
                    if all(n in quotes for n in currencies)
                    else None
                )
                step["cost_chaos"] = (
                    step["cost"] / rate if step["cost"] is not None and rate else None
                )
        return {
            **result,
            "steps": steps or [],
            "complete": steps is not None,
            "routes": routes,
            "expected_chaos": routes[0]["expected_chaos"] if routes else None,
            "missing_quotes": sorted(names - quotes.keys()),
            "unit_prices_chaos": {n: quotes[n] / rate for n in sorted(names & quotes.keys())}
            if rate
            else {},
            "effects": currency_effects(pool, names),
        }


def currency_effects(pool, names):
    cards = translations().get("effects", {})
    effects = {}
    for name in sorted(names):
        lever = pool.resolve_lever(name)
        text = cards.get(name) or lever.description
        if lever.min_mod_level_floor and lever.min_mod_level_floor > 1:
            text += f"（詞綴等級下限 {lever.min_mod_level_floor}）"
        if lever.max_item_level:
            text += f"（物品等級上限 {lever.max_item_level}）"
        effects[name] = text
    return effects
