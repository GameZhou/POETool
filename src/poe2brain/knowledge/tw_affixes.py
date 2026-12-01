# SPDX-License-Identifier: GPL-3.0-only
"""Offline Traditional Chinese affix localization with rolled-number preservation."""

from __future__ import annotations

import re
import sqlite3
from functools import lru_cache

from poe2brain.crafting.workshop import translations
from poe2brain.knowledge.db import GamedataDB
from poe2brain.knowledge.tw_names import tw_name

_NUMBER = r"\d+(?:\.\d+)?"
_SLOT = re.compile(rf"\([+-]?{_NUMBER}\s*[-–—]\s*[+-]?{_NUMBER}\)|{_NUMBER}|#")
_NUM = rf"[+-]?{_NUMBER}"
STAT_TW = {
    "Maximum Quality": "最大品質",
    "Armour, Evasion and Energy Shield": "護甲、閃避與能量護盾",
    "Global Armour, Evasion and Energy Shield": "全域護甲、閃避與能量護盾",
    "Effect of Suffixes": "後綴效果",
    "Energy Shield from Equipped Body Armour": "來自所裝備胸甲的能量護盾",
    "Mana Regeneration Rate": "魔力回復率",
    "Ignite Magnitude": "點燃幅度",
    "Ignite Duration on Enemies": "敵人點燃持續時間",
    "maximum Life": "最大生命",
    "maximum Mana": "最大魔力",
    "maximum Energy Shield": "最大能量護盾",
    "Energy Shield": "能量護盾",
    "Armour": "護甲",
    "Evasion Rating": "閃避值",
    "Deflection Rating": "偏斜值",
    "Spirit": "精魂",
    "Critical Hit Chance": "暴擊率",
    "Critical Hit Chance for Attacks": "攻擊暴擊率",
    "Projectile Damage": "投射物傷害",
    "Rarity of Items found": "物品稀有度",
    "Fire Resistance": "火焰抗性",
    "Cold Resistance": "冰冷抗性",
    "Lightning Resistance": "閃電抗性",
    "Chaos Resistance": "混沌抗性",
}

KNOWN_LINES = {
    "Cannot be Light Stunned by Deflected Hits": "無法被偏斜的擊中輕微暈眩",
    "Can roll Marksman modifiers": "可出現神射手詞綴",
    "Immune to Freeze": "免疫冰凍",
    "Legacy of Gold": "黃金之遺",
    "Legacy of Jade": "翠玉之遺",
    "Legacy of Quicksilver": "水銀之遺",
    "Legacy of Stibnite": "迷霧之遺",
    "Upgrades Radius to Very Large": "將範圍擴大至非常大",
    "Used when you are affected by a Slow": "當你受到減速影響時使用",
    "Used when you become Frozen": "當你被冰凍時使用",
    "Used when you kill a Rare or Unique enemy": "當你擊殺稀有或傳奇敵人時使用",
    "Your speed is unaffected by Slows": "你的速度不受減速影響",
    "Increases and Reductions to Projectile Speed also apply to Damage with Bows": (
        "投射物速度的增加與減少也套用至弓傷害"
    ),
    "Energy Shield Recharge starts on use": "使用時開始能量護盾充能",
    "Ignite you inflict deals Chaos Damage instead of Fire Damage": (
        "你施加的點燃造成混沌傷害而非火焰傷害"
    ),
    "Withered you inflict also increases Fire Damage taken": (
        "你施加的凋零同時增加受到的火焰傷害"
    ),
    "Withered does not expire on Enemies Ignited by you": (
        "被你點燃的敵人身上的凋零不會失效"
    ),
    "Reflects opposite Ring": "複製對側戒指效果",
    "Bow Attacks fire an additional Arrow": "弓攻擊額外發射 1 支箭矢",
}


def _shape(text):
    return " ".join(_SLOT.sub("#", text).casefold().split())


def _bounds(text):
    return [token.replace("—", "-").replace("–", "-") for token in _SLOT.findall(text)]


@lru_cache(maxsize=1)
def _tier_index():
    # Pair patch-specific tier IDs and clauses. A changed or reordered range is
    # insufficient evidence that each translated number still refers to the same stat.
    variants = {}
    localized = translations().get("normal_by_id", {})
    if not localized:
        return {}
    try:
        db = GamedataDB(auto_sync=False)
        try:
            rows = db.query_all("SELECT DISTINCT mod_id, stat_text FROM mod_tiers")
        finally:
            db.close()
    except (sqlite3.Error, OSError):
        return {}
    for key, english in rows:
        chinese = localized.get(key, {}).get("text", "")
        left, right = english.splitlines(), chinese.split(" / ")
        if len(left) != len(right) or not chinese:
            continue
        for en, tw in zip(left, right, strict=True):
            if _bounds(en) == _bounds(tw) and re.search(r"[\u3400-\u9fff]", tw):
                variants.setdefault(_shape(en), set()).add(tuple(_SLOT.split(tw)))
    return {shape: parts.pop() for shape, parts in variants.items() if len(parts) == 1}


def invalidate_affix_cache():
    _tier_index.cache_clear()


def _simple_line(text: str) -> str | None:
    if text in KNOWN_LINES:
        return KNOWN_LINES[text]

    numeric = {
        "Projectiles deal #% increased Damage with Hits against Enemies within #m": (
            "投射物擊中 # 公尺內的敵人時增加 #% 傷害"
        ),
        "# to Level of all Skills": "# 全部技能等級",
        "#% to Lightning and Chaos Resistances": "#% 閃電與混沌抗性",
        "#% to Fire and Chaos Resistances": "#% 火焰與混沌抗性",
        "#% to Cold and Chaos Resistances": "#% 冰冷與混沌抗性",
        "#% of Flask Recovery applied Instantly": "#% 的藥劑回復立即生效",
        "-# Prefix Modifier allowed": "可用前綴數量 -#",
        "-# Suffix Modifier allowed": "可用後綴數量 -#",
        "Attacks have +#% to Critical Hit Chance": "攻擊暴擊率 +#%",
        "#% chance to gain an additional random Charge when you gain a Charge": (
            "獲得能量球時，有 #% 機率額外獲得一顆隨機能量球"
        ),
        "Gain #% of Damage as Extra Damage of all Elements": (
            "獲得等同傷害 #% 的所有元素額外傷害"
        ),
        "Has # Charm Slots": "擁有 # 個護符欄位",
        "#% Chance to gain a Charge when you kill an enemy": (
            "擊殺敵人時有 #% 機率獲得一個充能"
        ),
    }
    template = numeric.get(_SLOT.sub("#", text))
    if template:
        values = _SLOT.findall(text)
        if text.startswith("Projectiles deal "):
            values.reverse()
        chunks = template.split("#")
        return chunks[0] + "".join(v + tail for v, tail in zip(values, chunks[1:], strict=True))
    skill = re.fullmatch(r"([+]?[#\d]+) to Level of all (.+) Skills", text)
    if skill and (name := tw_name(skill[2])) != skill[2]:
        return f"{skill[1]} 全部{name}技能等級"

    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?%?) to (.+)", text)
    if m and m.group(2) in STAT_TW:
        return f"{m.group(1)} {STAT_TW[m.group(2)]}"

    m = re.fullmatch(r"((?:#|\d+(?:\.\d+)?)%) (increased|reduced) (.+)", text)
    if m and m.group(3) in STAT_TW:
        verb = "增加" if m.group(2) == "increased" else "減少"
        return f"{verb}{m.group(1)} {STAT_TW[m.group(3)]}"

    m = re.fullmatch(rf"Adds ({_NUM}) to ({_NUM}) (.+?) damage to (Attacks|Spells)", text, re.I)
    if m:
        target = "攻擊" if m.group(4).lower() == "attacks" else "法術"
        dmg = {
            "Physical": "物理",
            "Fire": "火焰",
            "Cold": "冰冷",
            "Lightning": "閃電",
            "Chaos": "混沌",
        }.get(m.group(3), m.group(3))
        return f"對{target}附加 {m.group(1)} 至 {m.group(2)} 點{dmg}傷害"

    m = re.fullmatch(r"Gains (\d+(?:\.\d+)?) Charges per Second", text)
    if m:
        return f"每秒獲得 {m.group(1)} 層充能"

    m = re.fullmatch(r"Gain Deflection Rating equal to (\d+(?:\.\d+)?%) of Evasion Rating", text)
    if m:
        return f"獲得相當於閃避值 {m.group(1)} 的偏斜值"

    m = re.fullmatch(
        r"All Mage's Legacies have (\d+(?:\.\d+)?%) increased effect "
        r"per duplicate Mage's Legacy you have",
        text,
    )
    if m:
        return f"你每擁有一個重複的魔遺，增加 {m.group(1)} 所有魔遺效果"

    m = re.fullmatch(r"Possessed by Spirit Of The Owl for (\d+) seconds on use", text)
    if m:
        return f"使用時被貓頭鷹之魂附身，持續 {m.group(1)} 秒"

    return None


def _prefixed(text: str) -> str | None:
    m = re.fullmatch(r"(Bonded|Allocates|Grants Skill):\s*(.+)", text)
    if not m:
        return None
    head, body = m.group(1), m.group(2).strip()

    if head == "Bonded":
        body_tw = rolled_affix(body)
        return f"連結：{body_tw}"

    if head == "Allocates":
        return f"配置：{tw_name(body)}"

    # Grants Skill
    lv = re.fullmatch(r"Level (\d+)\s+(.+)", body)
    if lv:
        return f"賦予技能：等級 {lv.group(1)} {tw_name(lv.group(2))}"
    return f"賦予技能：{tw_name(body)}"


def rolled_affix(text: str) -> str:
    """Translate a single affix line to Traditional Chinese, preserving exact rolled values."""
    if not isinstance(text, str):
        return text
    raw = text.strip()
    if not raw:
        return raw

    pref = _prefixed(raw)
    if pref:
        return pref

    shape = _shape(raw.removesuffix(" (Local)"))
    parts = _tier_index().get(shape)
    if parts is None and shape.startswith("#"):
        parts = _tier_index().get("+" + shape)
    if parts is not None:
        values = _SLOT.findall(raw)
        if len(parts) == len(values) + 1:
            return parts[0] + "".join(v + tail for v, tail in zip(values, parts[1:], strict=True))
    if raw.startswith("Allocates "):
        name = raw.removeprefix("Allocates ")
        return "配置 " + tw_name(name)

    simple = _simple_line(raw)
    if simple:
        return simple

    return raw
