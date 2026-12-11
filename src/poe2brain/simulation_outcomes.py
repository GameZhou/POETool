# SPDX-License-Identifier: GPL-3.0-only
"""Apply individual currency effects to detached copies of a workpiece."""

import re
from dataclasses import replace
from decimal import ROUND_CEILING, Decimal

from poe2brain.crafting.pool import CraftingMod
from poe2brain.desktop_rules import preview_enabled
from poe2brain.models.items import ItemRarity as R
from poe2brain.models.items import ParsedMod
from poe2brain.simulation_currency import (
    EXPLICIT,
    FLUX,
    GEM_SOCKETS,
    SKILL,
    UNPUBLISHED,
    data,
    emotion_outcomes,
    fluxes,
    gem_level,
    is_gem,
    recipes,
    sacrifice_options,
    unique_names,
    unique_piece,
)
from poe2brain.toolbox_regex import divine_roll


def scaled(line, rng):
    factor = Decimal(rng.randint(78, 122)) / 100

    def number(m):
        n = Decimal(m[0])
        return format(
            (n * factor).quantize(Decimal(1).scaleb(n.as_tuple().exponent), rounding=ROUND_CEILING),
            "f",
        )

    return re.sub(r"-?\d+(?:\.\d+)?", number, line)


def random_affixes(sim, pool, state, count, exclude=""):
    while len(state.mods) < count:
        rows = [
            (m, w) for m, w in pool.eligible_pool(state) if not exclude or exclude not in m.mod_tags
        ]
        if not rows:
            break
        state.mods.append(sim.rolled(sim.pick(rows)))
    return state


def gem_corrupt(sim, p, twice=False):
    i = p.item
    rng = sim.rng
    outcomes = ["destroy", "level", "quality"] if twice else ["mark", "level", "quality", "socket"]
    if sim.omen == "omen_of_corruption" and "mark" in outcomes:
        outcomes.remove("mark")
    a = rng.choice(outcomes)
    if a == "destroy":
        return replace(p, destroyed=True)
    i.corrupted = True
    i.twice_corrupted = twice
    if a == "level":
        i.gem_level = max(1, min(22, (i.gem_level or 1) + rng.choice([-1, 1])))
    if a == "quality":
        i.quality = max(
            0, min(26 if twice else 23, i.quality + rng.choice([-1, 1]) * rng.randint(1, 10))
        )
    if a == "socket":
        i.gem_sockets = max(2, min(5, (i.gem_sockets or 2) + rng.choice([-1, 1])))
    return replace(p, result_note=UNPUBLISHED)


def extended_roll(sim, pool, lever, a, Choice):
    i = sim.current.item.model_copy(deep=True)
    s = sim.current.state.clone() if sim.current.state else None
    p = replace(sim.current, item=i, state=s, result_note="")
    rng = sim.rng
    name = lever.name
    branches = []
    label = ""
    if a == "extract":
        augments = data()[3]
        returned = [
            n for n in i.socketed_runes if n in augments and not augments[n]["is_socket_bound"]
        ]
        p = replace(
            p,
            destroyed=True,
            returned=tuple(returned),
            result_note="複製文字未列出增幅物名稱。" if not i.socketed_runes else "",
        )
    elif a == "sacrifice":
        idx, entry = rng.choice(sacrifice_options(sim))
        fixed = list(p.fixed)
        fixed[idx] = ("腐化", divine_roll(entry.stat_text, rng))
        s.mods.pop(rng.choice([k for k, m in enumerate(s.mods) if not m.fractured]))
        p = replace(p, fixed=fixed, sacrificed=p.sacrificed | {idx})
    elif a == "infuse":
        cap = sim.quality_cap()
        # Community sample of 1,734 uses: +2 on about 20%, corruption grows above cap.
        if rng.random() < max(0, i.quality - cap) * 0.05:
            i.corrupted = True
        else:
            i.quality = min(cap + 10, i.quality + (2 if rng.random() < 0.2 else 1))
        if s:
            s.quality = i.quality
        p = replace(p, result_note="灌注器依社群實測機率抽樣。")
    elif a == "gem_level":
        i.gem_level = gem_level(lever)
    elif a == "gem_socket":
        i.gem_sockets = GEM_SOCKETS[name]
    elif a == "gem_quality":
        i.quality = min(20, i.quality + 5)
    elif a == "gem_corruption" or a == "vaal" and is_gem(p):
        p = gem_corrupt(sim, p, a == "gem_corruption")
    elif a == "vaal":
        i.corrupted = True
        change = rng.choice([-1, 1]) * rng.randint(1, 10)
        i.quality = max(0, min(23, i.quality + change))
        if s:
            s.quality = i.quality
        p = replace(p, result_note="演練腐化品質分支。")
    elif a == "flux":
        candidates = fluxes(sim, lever)
        if preview_enabled():
            candidates = [rng.choice(candidates)]
        for idx, entry in candidates:
            old = s.mods[idx]
            dest = FLUX[name]
            text = divine_roll(entry.stat_text, rng)
            if dest != "Chaos":
                text = re.sub(r"Fire|Cold|Lightning", dest, old.stat_text)
            s.mods[idx] = replace(
                CraftingMod.from_entry(entry, is_desecrated=old.is_desecrated), stat_text=text
            )
    elif a == "skill_level":

        def upgrade(text):
            return SKILL.sub(lambda m: m[1] + "20" if int(m[2]) < 20 else m[0], text)

        p = replace(p, fixed=[(k, upgrade(v)) for k, v in p.fixed])
        i.granted_skills = [upgrade(v) for v in i.granted_skills]
        for mod in i.mods:
            mod.raw_text = upgrade(mod.raw_text)
        if s:
            s.mods = [replace(m, stat_text=upgrade(m.stat_text)) for m in s.mods]
    elif a == "emotion":
        if p.base.item_class == "Amulet":
            passive = recipes()[(*sim.emotions, name)]
            fixed = [(k, v) for k, v in p.fixed if not v.startswith("Allocates ")]
            p = replace(p, fixed=[*fixed, ("附魔", "Allocates " + passive)])
        else:
            state, mod = rng.choice(emotion_outcomes(sim, name))
            state.mods.append(sim.rolled(mod))
            p = replace(p, state=state, crafted=mod.mod_id)
    elif a == "chance":
        names = unique_names(p.base, sim.omen == "omen_of_the_ancients", True)
        success = unique_piece(rng.choice(names), i.item_level, rng)
        if sim.omen == "omen_of_the_ancients":
            p = replace(success, result_note=UNPUBLISHED)
        else:
            fail = p if sim.omen == "omen_of_chance" else replace(p, destroyed=True)
            branches = [
                Choice("unique", "升級傳奇", success),
                Choice("miss", "保留原件" if not fail.destroyed else "摧毀物品", fail),
            ]
            label = "機會石 · 選擇要演練的結果（各基底機率未公開）"
    elif a == "cultivate":
        if i.corrupted:
            mods = data()[0]["cultivated"][i.name]
            indices = [j for j, m in enumerate(i.mods) if m.domain in EXPLICIT]
            n = rng.randint(1, min(2, len(indices), len(mods)))
            for j, line in zip(rng.sample(indices, n), rng.sample(mods, n), strict=True):
                i.mods[j] = ParsedMod(raw_text=divine_roll(line, rng))
            p = replace(p, cultivated=True, result_note=UNPUBLISHED)
        else:
            names = unique_names(p.base, True, False)
            p = replace(
                unique_piece(rng.choice(names), i.item_level, rng, corrupted=True),
                result_note=UNPUBLISHED,
            )
    elif a == "identify":
        i.identified = True
        if i.rarity == R.UNIQUE and (not i.name or i.name == i.base_type or not i.mods) and p.base:
            names = (i.name,) if i.name in data()[2] else unique_names(p.base, False, False)
            if not names:
                raise ValueError("這個基底沒有傳奇鑑定結果。")
            revealed = unique_piece(rng.choice(names), i.item_level, rng, corrupted=i.corrupted)
            revealed.item.quality = i.quality
            revealed.item.rune_sockets = i.rune_sockets
            revealed.item.socketed_runes = list(i.socketed_runes)
            p = revealed
        elif s and not s.mods and s.rarity in (R.MAGIC, R.RARE):
            limit = sum(s.max_slots_for_rarity())
            random_affixes(
                sim, pool, s, rng.randint(min(1 if s.rarity == R.MAGIC else 4, limit), limit)
            )
        p = replace(p, result_note="模擬鑑定結果，遊戲物品的隱藏詞綴未隨剪貼簿提供。")
    elif a == "destabilise":
        cores = data()[3]
        old = cores[i.base_type]
        regular = [
            n
            for n, v in cores.items()
            if v["augment_type"] == "Soul Core"
            and n != i.base_type
            and v["required_level"] == old["required_level"]
            and "Thesis" not in n
        ]
        ancient = [
            n for n, v in cores.items() if v["augment_type"] == "Soul Core" and "Thesis" in n
        ]
        branches = [
            Choice("double", "獲得兩顆相同核心", replace(p, returned=(i.base_type,))),
            Choice("destroy", "摧毀核心", replace(p, destroyed=True)),
        ]
        for id, title, names in (
            ("same", "轉為同階核心", regular),
            ("ancient", "轉為遠古核心", ancient),
        ):
            if names:
                base = rng.choice(names)
                other = i.model_copy(update={"base_type": base, "name": None})
                branches.append(Choice(id, title, replace(p, item=other)))
        label = "核心不穩定器 · 選擇演練分支"
    elif a == "tablet":
        marked = replace(p, item=i.model_copy(update={"corrupted": True}))
        branches = [Choice("destroy", "摧毀碑牌", replace(marked, destroyed=True))]
        if s:
            changed = s.clone()
            changed.rarity = R.RARE
            changed.base = replace(
                s.base, max_suffixes=s.base.max_suffixes + 1, max_prefixes=s.base.max_prefixes + 1
            )
            random_affixes(sim, pool, changed, len(s.mods) + 1)
            changed.base = s.base
            if len(changed.mods) > len(s.mods):
                branches.append(Choice("mod", "新增詞綴", replace(marked, state=changed)))
            others = [
                b for b in data()[1].values() if b.item_class == "TowerAugmentation" and b != s.base
            ]
            if others:
                base = rng.choice(others)
                rerolled = replace(s, base=base, mods=[])
                random_affixes(sim, pool, rerolled, len(s.mods))
                fixed = [("固定詞綴", divine_roll(v, rng)) for v in base.implicits]
                other = replace(
                    marked,
                    item=marked.item.model_copy(update={"name": None, "base_type": base.name}),
                    base=base,
                    state=rerolled,
                    fixed=fixed,
                )
                branches.append(Choice("type", "變換碑牌類型並重擲詞綴", other))
        uses = rng.randint(1, 10)
        branches.append(
            Choice(
                "uses",
                f"碑牌增加 {uses} 次使用次數",
                replace(marked, extra=[*p.extra, ("碑牌", f"額外使用 {uses} 次")]),
            )
        )
        label = "遠古灌注器 · 選擇演練分支"
    else:
        raise AssertionError(a)
    return p, branches, label
