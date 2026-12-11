# SPDX-License-Identifier: GPL-3.0-only
"""Target predicates and outcomes for equipment, socketables and gem currencies."""

import json
import re
from dataclasses import replace
from functools import cache

from poe2brain.config import POE2_PATCH, REPO_ROOT, get_pob2_paths
from poe2brain.crafting.pool import _strip_numbers_to_pattern
from poe2brain.crafting.workshop import WorkshopPool, can_add
from poe2brain.desktop_results import _affix
from poe2brain.desktop_rules import preview_enabled
from poe2brain.models.items import ItemRarity as R
from poe2brain.models.items import ParsedItem, ParsedMod
from poe2brain.simulation_item import EXPLICIT, Workpiece
from poe2brain.toolbox_regex import divine_roll

FLUX = {
    "Blazing Flux": "Fire",
    "Chilling Flux": "Cold",
    "Crackling Flux": "Lightning",
    "Void Flux": "Chaos",
}
INFUSERS = {
    "Vaal Blacksmith's Infuser": "Blacksmith's Whetstone",
    "Vaal Arcanist's Infuser": "Arcanist's Etcher",
    "Vaal Armourer's Infuser": "Armourer's Scrap",
    "Vaal Catalysing Infuser": "catalyst",
}
GEM_SOCKETS = {"Lesser Jeweller's Orb": 3, "Greater Jeweller's Orb": 4, "Perfect Jeweller's Orb": 5}
SPECIAL_ACTIONS = {
    "Orb of Chance": "chance",
    "Orb of Extraction": "extract",
    "Perfect Flux": "skill_level",
    "Scroll of Wisdom": "identify",
    "Vaal Cultivation Orb": "cultivate",
    "Hinekora's Lock": "lock",
    "Gemcutter's Prism": "gem_quality",
    "Core Destabiliser": "destabilise",
    "Crystallised Corruption": "gem_corruption",
    "Ancient Infuser": "tablet",
}

UNPUBLISHED = "此分支的遊戲權重未公開，演練從可用結果中抽樣。"


def extended_operation(lever):
    n = lever.name
    if n in FLUX:
        return "flux"
    if n in INFUSERS:
        return "infuse"
    if n in GEM_SOCKETS:
        return "gem_socket"
    if n.startswith("Thaumaturgic Flux (Level "):
        return "gem_level"
    if n.endswith("Orb of Sacrifice"):
        return "sacrifice"
    if lever.category == "liquid_emotion" and n != "Liquid Verisium":
        return "emotion"
    return SPECIAL_ACTIONS.get(n)


def external_use(lever):
    n = lever.name
    if n.endswith("Saga"):
        return "在探險日誌揭示區域時觸發。"
    if n.endswith("Starlit Ore") or n in ("Verisium", "Exceptional Verisium"):
        return "維里西姆鐵砧的配方材料，須在鐵砧投入配方。"
    if n.endswith("Artifact") or n == "Exotic Coinage":
        return "在探險商人的交易或刷新介面使用。"
    if "Crest of the" in n:
        return "探險徽記，可作為維里西姆鐵砧的指定配方材料。"
    if n == "Shattered Triskelion":
        return "用於探險工藝配方。"
    if n == "Liquid Verisium":
        return "用來開啟符文遺跡遭遇。"
    if n == "Rogue's Marker":
        return "用於盜賊港灣及劫盜服務。"
    if n == "Albino Rhoa Feather":
        return "收藏物，沒有裝備製作效果。"
    if n == "Omen of Bartering":
        return "向商人出售物品時觸發。"
    if n == "Omen of Gambling":
        return "向商人賭博購物時觸發。"
    if n in ("Omen of Secret Compartments", "Omen of Answered Prayers"):
        return "開啟保險箱或點擊神殿時觸發。"
    return "角色在戰鬥或遭遇中觸發的預兆。"


@cache
def data():
    meta = json.loads((REPO_ROOT / "data" / f"simulation-uniques-{POE2_PATCH}.json").read_bytes())
    with WorkshopPool() as pool:
        bases = {b.name: b for b in pool.bases().values()}
        uniques = {
            r["name"]: dict(r)
            for r in pool._conn.execute("SELECT * FROM uniques WHERE is_live_poe2=1")
        }
        augments = {
            r["name"]: dict(r)
            for r in pool._conn.execute("SELECT * FROM augments WHERE is_live_poe2=1")
        }
        gems = {
            r[0].casefold(): r[1]
            for r in pool._conn.execute("SELECT name,gem_kind FROM gems WHERE is_live_poe2=1")
        }
        kalguur = set()
        for row in pool._conn.execute(
            "SELECT inputs_json FROM runeforge_recipes WHERE category='kalguuran_remnant_recipe'"
        ):
            for x in json.loads(row[0])["items_meta"]:
                if x["cat"] == "Gems" and gems.get(x["reward"].casefold()) in (
                    "active",
                    "spirit",
                    "meta",
                ):
                    kalguur.add(x["reward"].casefold())
    return meta, bases, uniques, augments, gems, kalguur


@cache
def instils(tree):
    from poe2brain.pob.service import _resolve_anoint_emotions

    records = json.loads(tree.read_bytes())["nodes"].values()
    return {
        tuple(names): node["name"]
        for node in records
        if node.get("recipe") and len(names := _resolve_anoint_emotions(node["recipe"])[0]) == 3
    }


def recipes():
    tree = get_pob2_paths().src_dir / "TreeData" / "0_5" / "tree.json"
    return instils(tree) if tree.is_file() else {}


def is_gem(piece):
    return piece.item.rarity == R.GEM and data()[4].get(piece.item.base_type.casefold()) in (
        "active",
        "spirit",
        "meta",
    )


def kind(piece):
    return piece.base.item_class if piece.base else piece.item.item_class or ""


def gem_level(lever):
    return int(lever.name.split()[-1].strip(")"))


@cache
def unique_names(base, by_class, chanceable):
    meta, bases, rows, *_ = data()
    return tuple(
        name
        for name in (meta["chanceable"] if chanceable else rows)
        if name in rows
        and (b := bases.get(rows[name]["base_type"]))
        and (b.item_class == base.item_class if by_class else b.name == base.name)
    )


def unique_piece(name, level, rng, *, corrupted=False):
    _, bases, uniques, *_ = data()
    row = uniques[name]
    base = bases[row["base_type"]]
    fixed = [("固定詞綴", divine_roll(line, rng)) for line in json.loads(row["implicits_json"])]
    mods = [
        ParsedMod(raw_text=divine_roll(line, rng)) for line in json.loads(row["explicits_json"])
    ]
    item = ParsedItem(
        name=name,
        base_type=base.name,
        item_class=base.item_class,
        item_level=level,
        rarity=R.UNIQUE,
        mods=mods,
        corrupted=corrupted,
    )
    return Workpiece(item, base, None, fixed, [])


def fluxes(sim, lever):
    state = sim.current.state
    if not state:
        return []
    target = FLUX[lever.name]
    dest = [
        m for m in sim.tiers if m.source_pool == "normal" and m.mod_type == target + "Resistance"
    ]
    changes = []
    for i, m in enumerate(state.mods):
        if (
            m.fractured
            or not any(
                element in m.stat_text and "Resistance" in m.stat_text
                for element in ("Fire", "Cold", "Lightning")
                if element != target
            )
            or m.mod_type == target + "Resistance"
        ):
            continue
        if not re.fullmatch(
            r"\+?[\d.]+% to (?:Fire|Cold|Lightning)(?: and Chaos)? Resistances?", m.stat_text
        ):
            continue
        if not dest:
            continue
        options = [d for d in dest if d.affix_side == m.affix_side]
        if not options:
            continue
        entry = min(options, key=lambda d: abs(d.display_tier - m.display_tier))
        if preview_enabled() and any(
            j != i and set(x.families).intersection(entry.families)
            for j, x in enumerate(state.mods)
        ):
            continue
        changes.append((i, entry))
    return changes


def sacrifice_options(sim):
    upgrades = {m.mod_id: m for m in sim.tiers if m.source_pool == "corruption_upgrade"}
    shapes = {}
    for mod, _ in sim.corruption:
        upgraded = upgrades.get(mod.mod_id.replace("Corruption", "CorruptionUpgrade", 1))
        if not upgraded:
            continue
        for text in (mod.stat_text, _affix(mod.stat_text)):
            shapes[_strip_numbers_to_pattern(text)] = upgraded
    return [
        (i, shapes[key])
        for i, (k, line) in enumerate(sim.current.fixed)
        if i not in sim.current.sacrificed
        and k in ("腐化", "附魔")
        and (key := _strip_numbers_to_pattern(line)) in shapes
    ]


SKILL = re.compile(
    r"((?:Grants (?:Skill: )?Level |(?:賦予|授予)(?:技能[：:]?\s*)?等級\s*))(\d+)", re.I
)


def skill_rows(piece):
    return (
        [line for _, line in piece.fixed]
        + piece.item.granted_skills
        + [m.raw_text for m in piece.item.mods if m.domain in EXPLICIT]
    )


def extended_reason(sim, lever, a, quality_currency):
    p = sim.current
    i, s = p.item, p.state
    k = kind(p)
    r = s.rarity if s else i.rarity
    name = lever.name
    armed = sim.omen or ""
    if a == "extract":
        return (
            ""
            if (i.socketed_runes or any(t == "鑲嵌" for t, _ in p.fixed)) and not i.mirrored
            else "需要已鑲嵌增幅物、未鏡像的裝備。"
        )
    if a == "sacrifice":
        fits = {
            "Kamasa": k in ("Ring", "Amulet", "Belt"),
            "Kopec": p.base and "armour" in p.base.tags,
            "Yaomac": p.base
            and ("weapon" in p.base.tags or k in ("Wand", "Staff", "Sceptre", "Quiver")),
            "Yugul": k == "Jewel",
        }
        if (
            not fits.get(name.split("'")[0])
            or r != R.RARE
            or not i.corrupted
            or i.mirrored
            or i.sanctified
        ):
            return "需要指定類別、帶腐化附魔的已腐化稀有裝備。"
        return (
            ""
            if s and any(not m.fractured for m in s.mods) and sacrifice_options(sim)
            else "需要可升級的腐化附魔及可移除詞綴。"
        )
    if a == "gem_corruption":
        return (
            ""
            if is_gem(p) and i.corrupted and not i.twice_corrupted
            else "需要只腐化一次的技能寶石。"
        )
    if a == "cultivate" and i.corrupted:
        return (
            ""
            if not i.mirrored
            and not i.sanctified
            and i.name in data()[0]["cultivated"]
            and not p.cultivated
            and any(m.domain in EXPLICIT for m in i.mods)
            else "需要可培育的已腐化瓦爾傳奇。"
        )
    if a == "identify":
        if i.identified:
            return "物品已經鑑定。"
        if r in (R.RARE, R.MAGIC) and not s:
            return "鑑定這件裝備需要可辨識的基底及物品等級。"
        return (
            ""
            if r != R.UNIQUE or (p.base and unique_names(p.base, False, False))
            else "無法辨識這件傳奇的基底。"
        )
    if i.corrupted or i.mirrored or i.sanctified:
        return "此物品的腐化、鏡像或聖化狀態不允許這項操作。"
    if not i.identified:
        return "需要先鑑定。"
    if a == "gem_socket":
        if not (is_gem(p) or i.granted_skills or any(SKILL.search(t) for t in skill_rows(p))):
            return "需要技能寶石或自帶技能的物品。"
        return (
            ""
            if (i.gem_sockets or 2) < GEM_SOCKETS[name]
            else "目前輔助插槽已達到或超過此通貨的數量。"
        )
    if a in ("gem_level", "gem_quality"):
        if not is_gem(p):
            return "需要未腐化的已切割技能寶石。"
        if a == "gem_quality":
            return "" if i.quality < 20 else "已達 20% 品質。"

        return (
            ""
            if i.base_type.casefold() in data()[5] and (i.gem_level or 1) < gem_level(lever)
            else "需要低於指定等級的卡爾葛技能寶石。"
        )
    if a == "destabilise":
        return (
            ""
            if data()[3].get(i.base_type, {}).get("augment_type") == "Soul Core"
            else "需要一顆獨立的靈魂核心。"
        )
    if a == "tablet":
        return "" if k == "TowerAugmentation" else "需要未腐化的碑牌。"
    if a == "lock":
        return "" if p.base and not sim.locked else "需要尚未預見的可製作裝備。"
    if a == "chance":
        return (
            ""
            if r == R.NORMAL
            and p.base
            and unique_names(p.base, armed == "omen_of_the_ancients", True)
            else "需要可由機會石升級的普通基底。"
        )
    if a == "cultivate":
        return (
            ""
            if r == R.UNIQUE and p.base and unique_names(p.base, True, False)
            else "需要傳奇物品。"
        )
    if a == "flux":
        return "" if r in (R.RARE, R.MAGIC) and fluxes(sim, lever) else "需要可轉化的元素抗性詞綴。"
    if a == "skill_level":
        return (
            ""
            if any((m := SKILL.search(t)) and int(m[2]) < 20 for t in skill_rows(p))
            else "需要自帶低於 20 級技能的物品。"
        )
    if a == "infuse":
        match = (
            k in ("Amulet", "Ring") and i.quality > 0
            if INFUSERS[name] == "catalyst"
            else INFUSERS[name] == quality_currency
        )
        if not match:
            return "需要對應類型的裝備及品質。"
        cap = sim.quality_cap()
        return (
            "" if cap <= i.quality < cap + 10 else f"需要品質達到 {cap}%，且尚未達到 {cap + 10}%。"
        )
    if a == "emotion":
        if k == "Amulet" and not name.startswith("Ancient "):
            prefix = (*sim.emotions, name)
            return (
                ""
                if any(recipe[: len(prefix)] == prefix for recipe in recipes())
                else "這組液態情緒無對應灌注配方。"
            )
        if not s or r != R.RARE:
            return "需要稀有珠寶，或使用普通液態情緒灌注項鍊。"
        if k != "Jewel" or (p.base.name.startswith("Time-Lost ") != name.startswith("Ancient ")):
            return "需要對應的稀有基礎珠寶或時迭珠寶。"
        return "" if emotion_outcomes(sim, name) else "此珠寶沒有可替換的詞綴或對應的工藝結果。"
    raise AssertionError(a)


def emotion_outcomes(sim, name):
    p = sim.current
    result = []
    for idx, old in enumerate(p.state.mods):
        if old.fractured or (
            any(m.mod_id == p.crafted for m in p.state.mods) and old.mod_id != p.crafted
        ):
            continue
        state = replace(p.state, mods=[*p.state.mods[:idx], *p.state.mods[idx + 1 :]])
        for m in sim.tiers:
            if m.currency_name == name and m.source_pool == "liquid" and can_add(state, m):
                result.append((state, m))
    return result
