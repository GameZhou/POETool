# SPDX-License-Identifier: GPL-3.0-only
"""Adapt the active PoB2 runtime's Data/Rares.lua to the desktop crafting pool."""

import re
from collections import defaultdict

from poe2brain.config import get_pob2_paths
from poe2brain.crafting.workshop import WorkshopPool, mod_label, translations
from poe2brain.desktop_crafting import search_text
from poe2brain.desktop_results import class_label
from poe2brain.knowledge.tw_affixes import rolled_affix
from poe2brain.knowledge.tw_passives import MISSING, display_term, mark_untranslated

UNTRANSLATED = "（無法翻譯）"
STYLES = {
    "Armour": "護甲",
    "Evasion": "閃避",
    "Energy Shield": "能量護盾",
    "Movement Speed": "移動速度",
    "Spirit": "精魂",
    "Strength": "力量",
    "Dexterity": "敏捷",
    "Intelligence": "智慧",
    "Attribute": "能力值",
    "Mana": "魔力",
    "Resistance": "元素抗性",
    "Chaos Resistance": "混沌抗性",
    "Poison": "中毒",
    "Critical": "暴擊",
    "Minion": "召喚物",
    "Physical": "物理",
    "Elemental": "元素",
    "Chaos": "混沌",
    "Fire": "火焰",
    "Cold": "冰冷",
    "Lightning": "閃電",
    "Radius": "範圍",
    "Discipline": "紀律",
    "Malice": "絕滅恨惡",
    "Purity Aura": "淨化光環",
}
SLOTS = {
    "1H Mace": "單手錘",
    "2H Mace": "雙手錘",
    "Helmet": "頭盔",
    "Gloves": "手套",
    "Chest": "胸甲",
    "Boots": "鞋子",
    "Shield": "盾牌",
    "Amulet": "項鍊",
    "Ring": "戒指",
    "Belt": "腰帶",
    "Quiver": "箭袋",
    "Sceptre": "權杖",
    "Bow": "弓",
    "Crossbow": "十字弓",
    "Spear": "長矛",
    "Wand": "法杖",
    "Talisman": "魔符",
    "Jewel": "珠寶",
    "Staff": "長杖",
}
VARIANT_TAGS = {
    "Purity of Fire": "fire_implicit_skill",
    "Purity of Ice": "cold_implicit_skill",
    "Purity of Lightning": "lightning_implicit_skill",
}
# Removed PoB identifiers have no numeric definition in the bundled mod data.
OLD_MODS = {
    "LocalIncreasedBlockPercentage5": "增加格擋率（原模板缺少數值）",
    "LocalBaseArmourAndEnergyShield3_": "增加護甲與最大能量護盾（原模板缺少數值）",
}
IMPLICIT_PHRASES = {
    "% chance to Poison on Hit with Attacks": "攻擊擊中時有 {}% 機率造成中毒",
    "% increased Bolt Speed": "增加 {}% 弩箭速度",
    "% increased Stun Threshold": "增加 {}% 暈眩門檻",
    "% chance to Chain an additional time": "有 {}% 機率額外連鎖一次",
    "% increased Projectile Speed with this Weapon": "此武器的投射物速度增加 {}%",
    "% increased Melee Strike Range with this weapon": "此武器的近戰打擊範圍增加 {}%",
    "% to Block chance": "{}% 格擋率",
    "Bleeding you inflict deals Damage (10-20)% faster": "你造成的流血加速 (10–20)% 造成傷害",
    "Causes Enemies to Explode on Critical kill, for 10% of their Life as Physical Damage": (
        "暴擊擊殺的敵人會爆炸，造成等同其生命 10% 的物理傷害"
    ),
    "Flasks gain 0.17 charges per Second": "藥劑每秒獲得 0.17 充能",
    "Grants 1 additional Skill Slot": "額外獲得 1 個技能欄位",
    "Grenade Skills Fire an additional Projectile": "擲彈技能額外發射 1 個投射物",
    "Has (1-3) Charm Slot": "有 (1–3) 個護符欄位",
    "Loads an additional bolt": "額外裝填 1 支弩箭",
    "Strikes deal Splash Damage": "打擊造成擴散傷害",
}


def localized(value):
    return mark_untranslated(value).replace(MISSING, UNTRANSLATED)


def implicit_text(line):
    skill = re.fullmatch(r"Grants Skill: Level (\([\d-]+\)|\d+) (.+)", line)
    if skill:
        name = "骷髏戰士" if skill[2] == "Skeletal Warrior Minion" else display_term(skill[2])
        return f"賦予技能　等級 {skill[1]} {localized(name)}"
    if line in IMPLICIT_PHRASES:
        return IMPLICIT_PHRASES[line]
    magnitude = re.fullmatch(r"([+\d()\-]+)(% .+)", line)
    if magnitude and magnitude[2] in IMPLICIT_PHRASES:
        return IMPLICIT_PHRASES[magnitude[2]].format(magnitude[1])
    return localized(rolled_affix(line))


def base_implicits(directory):
    # PoB uses the final definition when a base name is assigned more than once.
    result = {}
    for path in directory.glob("*.lua"):
        blocks = re.findall(
            r'^itemBases\["([^"]+)"\] = \{\n(.*?)^\}', path.read_text(encoding="utf-8"), re.S | re.M
        )
        for name, block in blocks:
            match = re.search(r'^\s*implicit = "([^"]*)"', block, re.M)
            result[name] = match[1].split(r"\n") if match else []
    return result


def template_title(title, category):
    if title == "+2 Energy Shield":
        return "+2 法術技能等級・能量護盾法器"
    for end, slot in SLOTS.items():
        if title == end:
            return slot
        if not title.endswith(" " + end):
            continue
        level, _, style = title.removesuffix(" " + end).rpartition(" ")
        if not level.startswith("+"):
            level, style = "", title.removesuffix(" " + end)
        if end == "Staff":
            slot = category
        parts = [STYLES.get(word) for word in style.split("/")]
        if all(parts):
            return (level + " " if level else "") + "／".join(parts) + slot
    return localized(title)


def resolve_bases(candidates, variants):
    if variants:
        return [
            [b.id, localized(display_term(skill))]
            for skill in variants
            for b in candidates
            if VARIANT_TAGS.get(skill) in b.tags
        ]
    if len(candidates) == 1:
        return [[candidates[0].id, ""]]
    # This name is assigned twice in PoB's helmet.lua. The final entry is the Karui base.
    return [
        [b.id, ""]
        for b in candidates
        if b.name == "Runeforged Gladiatorial Helm" and "karui_basetype" in b.tags
    ]


def template_affixes(pool, base, fields, level):
    options = pool.options(base, 100) if base else {}
    targets = [None] * 6
    selected, lines, skipped = [], [], []
    for side, offset, caption in (("Prefix", 0, "前綴"), ("Suffix", 3, "後綴")):
        for raw in fields[side]:
            key = re.sub(r"^\{range:[\d.]+\}", "", raw)
            mod = options.get(key)
            if mod and mod.affix_side.value == side.lower():
                label = localized(mod_label(mod))
                count = sum(t is not None for t in targets[offset : offset + 3])
                cap = base.max_prefixes if offset == 0 else base.max_suffixes
                if mod.required_level > level:
                    problem = f"需要物等 {mod.required_level}"
                elif count >= min(cap, 3):
                    problem = f"{caption}已滿"
                else:
                    try:
                        pool.compatible(base, [*selected, mod])
                    except ValueError:
                        problem = "與其他目標詞綴互斥"
                    else:
                        targets[offset + count] = key
                        selected.append(mod)
                        problem = ""
            else:
                source = translations().get("normal_by_id", {}).get(key, {})
                label = localized(source.get("text") or OLD_MODS.get(key) or key)
                problem = "此基底的製作詞池未收錄"
            line = f"{caption}　{label}"
            if problem:
                skipped.append(f"{label}（{problem}）")
                line += f"　·　{problem}"
            lines.append(line)
    return targets, lines, skipped


def craft_templates(params):
    level = int(params.get("ilvl", 82))
    if not 1 <= level <= 100:
        raise ValueError("物品等級須介於 1 至 100。")
    path = get_pob2_paths().src_dir / "Data" / "Rares.lua"
    if not path.is_file():
        raise ValueError("找不到本機 PoB 2 的裝備模板資料，請檢查工坊執行環境。")
    blocks = re.findall(r"\[\[(.*?)\]\]", path.read_text(encoding="utf-8"), re.S)
    implicits = base_implicits(path.parent / "Bases")
    rows = []
    with WorkshopPool() as pool:
        bases = pool.bases()
        by_name = defaultdict(list)
        for base in bases.values():
            by_name[base.name].append(base)
        for block in blocks:
            title, name, *lines = [s.strip() for s in block.strip().splitlines()]
            fields = defaultdict(list)
            rolls = []
            for line in lines:
                key, sep, value = line.partition(": ")
                if sep:
                    fields[key].append(value.strip())
                elif line:
                    rolls.append(localized(rolled_affix(line)))
            magic = title == "Rarity: MAGIC"
            if magic:
                title = name
                name = max(
                    (b for b in by_name if f" {b} of " in f" {title} "), key=len, default=name
                )
            choices = resolve_bases(by_name[name], fields["Variant"])
            base = bases[choices[0][0]] if choices else None
            category = localized(class_label(base.item_class)) if base else "其他"
            label = template_title(title, category)
            if magic and title.startswith(("Seething ", "Potent ")):
                label = ("瞬回充能" if title.startswith("Seething ") else "增量省充能") + category
            base_name = localized(display_term(name))
            targets, affixes, skipped = template_affixes(pool, base, fields, level)
            details = []
            if fields["Quality"]:
                details.append(f"品質 +{fields['Quality'][0]}%")
            if fields["LevelReq"]:
                details.append(f"需求等級 {fields['LevelReq'][0]}")
            if fields["Radius"]:
                radius = fields["Radius"][0]
                details.append("珠寶範圍　" + ("小" if radius == "Small" else localized(radius)))
            if fields["Variant"]:
                details.append("固定技能擇一　" + "／".join(v for _, v in choices))
            else:
                details.extend(
                    "固定詞綴　" + implicit_text(line) for line in implicits.get(name, [])
                )
            if not affixes:
                details.append("基底模板，可自行選擇目標詞綴。")
            details.extend("模板數值　" + line for line in rolls)
            rows.append(
                dict(
                    name=label,
                    baseName=base_name,
                    category=category,
                    bases=choices,
                    target=targets,
                    details=details + affixes,
                    skipped=skipped,
                    search=" ".join((title, name, search_text(label + " " + base_name))),
                )
            )
    return sorted(rows, key=lambda r: r["search"].casefold())
