# SPDX-License-Identifier: GPL-3.0-only
"""Side-by-side rows for the active equipment, skill groups and PoB calculations."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from math import prod

from poe2brain.desktop_config_tw import OPTION_LABELS, OPTION_VALUES
from poe2brain.desktop_results import _affix, _slot_name, term
from poe2brain.desktop_skill_report import ELEMENTS, FORMULA
from poe2brain.knowledge.tw_passives import mark_untranslated


@dataclass
class Row:
    label: str
    left: str
    right: str
    difference: str
    relative: str = ""


@dataclass
class Group:
    label: str
    left: str = ""
    right: str = ""
    rows: list[Row] = field(default_factory=list)
    slot: str | None = None


def _show(value):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value)


def _text(label, a, b):
    state = "" if a == b else "僅參考" if a is None else "僅目前" if b is None else "不同"
    return Row(label, _show(a), _show(b), state)


def _num(value, signed=False):
    precision = 4 if 0 < abs(value) < 1 else 2
    return format(value, f"{'+' if signed else ''},.{precision}f").rstrip("0").rstrip(".")


def number_row(label, a, b, unit=""):
    def show(v):
        return _num(v) + unit if v is not None else "—"

    if a is None or b is None:
        return _text(label, show(a) if a is not None else None, show(b) if b is not None else None)
    delta = b - a
    if abs(delta) < 1e-8:
        return Row(label, show(a), show(b), "")
    suffix = " 個百分點" if unit == "%" else unit
    relative = f"{delta / a:+.2%}" if unit != "%" and a > 0 else ""
    return Row(label, show(a), show(b), _num(delta, True) + suffix, relative)


def _pairs(left, right, key, signature):
    """Reserve exact copies first, then match remaining occurrences with the same identity."""
    available = list(range(len(right)))
    matched = {}
    for exact in (True, False):
        for i, a in enumerate(left):
            if i in matched:
                continue
            for j in available:
                b = right[j]
                if key(a) == key(b) and (not exact or signature(a) == signature(b)):
                    matched[i] = j
                    available.remove(j)
                    break
    return [(a, right[matched[i]] if i in matched else None) for i, a in enumerate(left)] + [
        (None, right[j]) for j in available
    ]


def _item_name(item):
    if not item:
        return "—"
    base = term(item["baseName"])
    title = item.get("title")
    if not title:
        return base
    return f"{term(title) if item['rarity'] == 'UNIQUE' else title} · {base}"


MOD_KIND = {
    "rune": "符文詞綴",
    "enchant": "附魔",
    "implicit": "固定詞綴",
    "explicit": "顯性詞綴",
    "buff": "效果",
    "requirement": "需求",
}


def _mod_key(m):
    return m["kind"], re.sub(r"\d+(?:\.\d+)?", "#", m["text"])


def _mod_value(m):
    if m is None:
        return None
    tags = [
        label
        for key, label in (("fractured", "破裂"), ("desecrated", "褻瀆"), ("unparsed", "未解析"))
        if m.get(key)
    ]
    if m.get("side") in ("prefix", "suffix"):
        tags.insert(0, "前綴" if m["side"] == "prefix" else "後綴")
    return " · ".join([*tags, _affix(m["text"])])


def equipment_groups(left, right):
    sides = [{item["slot"]: item for item in s["items"]} for s in (left, right)]
    groups = []
    for slot in dict.fromkeys([*sides[0], *sides[1]]):
        a, b = (side.get(slot, {}) for side in sides)
        group = Group(_slot_name(slot), _item_name(a), _item_name(b), slot=slot)
        group.rows.append(_text("物品", _item_name(a) if a else None, _item_name(b) if b else None))
        rarities = {
            "NORMAL": "普通",
            "MAGIC": "魔法",
            "RARE": "稀有",
            "UNIQUE": "傳奇",
            "RELIC": "聖物",
        }
        group.rows.append(
            _text("稀有度", *(rarities.get(i.get("rarity"), i.get("rarity")) for i in (a, b)))
        )
        for k, label, unit in (
            ("itemLevel", "物品等級", ""),
            ("quality", "品質", "%"),
            ("runeSockets", "符文插槽", ""),
        ):
            group.rows.append(number_row(label, a.get(k), b.get(k), unit))
        for key, label in (
            ("corrupted", "已汙染"),
            ("mirrored", "已複製"),
            ("sanctified", "已聖化"),
            ("desecrated", "已褻瀆"),
            ("active", "勾選生效"),
        ):
            if a.get(key) or b.get(key):
                group.rows.append(_text(label, a.get(key), b.get(key)))
        for key, label in (("Armour", "護甲"), ("Evasion", "閃避值"), ("EnergyShield", "能量護盾")):
            v, w = (i.get("defences", {}).get(key) for i in (a, b))
            if v is not None or w is not None:
                group.rows.append(number_row(label, v, w))
        for key, label, unit in (
            ("AttackRate", "武器每秒攻擊次數", " 次/秒"),
            ("CritChance", "武器暴擊率", "%"),
            ("TotalDPS", "武器總 DPS", ""),
            ("PhysicalDPS", "武器物理 DPS", ""),
            ("ElementalDPS", "武器元素 DPS", ""),
            ("ChaosDPS", "武器混沌 DPS", ""),
        ):
            v, w = (i.get("weapon", {}).get(key) for i in (a, b))
            if v is not None or w is not None:
                group.rows.append(number_row(label, v, w, unit))
        runes = ["、".join(term(r) for r in sorted(i.get("runes", ()))) or None for i in (a, b)]
        if any(runes):
            group.rows.append(_text("鑲嵌", *runes))
        for m, n in _pairs(a.get("mods", []), b.get("mods", []), _mod_key, lambda mod: mod):
            kind = (m or n)["kind"]
            group.rows.append(_text(MOD_KIND.get(kind, kind), _mod_value(m), _mod_value(n)))
        groups.append(group)
    return groups


def _skill_name(g):
    return g.get("mainActiveSkillName") or next(
        (gem["name"] for gem in g["gems"] if not gem["isSupport"]), g.get("label") or "未命名技能組"
    )


def _gem_key(g):
    return g["isSupport"], g.get("gameId") or g.get("gemId") or g.get("skillId") or g["name"]


def _gem_signature(g):
    return _gem_key(g), g["level"], g["quality"], g["enabled"]


def _group_signature(g):
    return (
        g.get("slot"),
        g.get("enabled"),
        g.get("isMainSkill"),
        sorted(_gem_signature(gem) for gem in g["gems"]),
    )


def _gem_text(g):
    if g is None:
        return None
    return f"{term(g['name'])}　Lv.{g['level']}　{g['quality']}%" + (
        "" if g["enabled"] else " · 停用"
    )


def skill_groups(left, right):
    a, b = (s["skills"]["socketGroups"] for s in (left, right))
    damage = [{row["index"]: row["dps"] for row in s.get("skillStats", [])} for s in (left, right)]
    pairs = _pairs(a, b, _skill_name, _group_signature)
    pairs.sort(key=lambda pair: not any(g and g.get("isMainSkill") for g in pair))
    groups = []
    for current, reference in pairs:
        label = term(_skill_name(current or reference))

        def caption(g):
            return (
                f"第 {g['index']} 組" + (" · 主技能" if g.get("isMainSkill") else "") if g else "—"
            )

        group = Group(label, caption(current), caption(reference))
        a, b = current or {}, reference or {}
        for key, title in (
            ("enabled", "啟用"),
            ("isMainSkill", "主技能"),
            ("includeInFullDPS", "計入完整 DPS"),
            ("label", "自訂名稱"),
            ("slot", "部位"),
        ):
            v, w = a.get(key), b.get(key)
            if key == "slot":
                v, w = (_slot_name(x) if x else None for x in (v, w))
            if v is not None or w is not None:
                group.rows.append(_text(title, v, w))
        v, w = damage[0].get(a.get("index")), damage[1].get(b.get("index"))
        if v is not None or w is not None:
            group.rows.append(number_row("技能組 DPS", v, w))
        for m, n in _pairs(a.get("gems", []), b.get("gems", []), _gem_key, _gem_signature):
            group.rows.append(
                _text(
                    "輔助寶石" if (m or n)["isSupport"] else "主動寶石", _gem_text(m), _gem_text(n)
                )
            )
        groups.append(group)
    return groups


# PoB stores chances as percentages and critical/movement multipliers as factors.
OFFENCE = (
    ("CombinedDPS", "主技能綜合 DPS", ""),
    ("TotalDPS", "命中 DPS", ""),
    ("TotalDotDPS", "持續傷害 DPS", ""),
    ("FullDPS", "完整 DPS", ""),
    ("AverageDamage", "平均每擊傷害", ""),
    ("Speed", "動作頻率", " 次/秒"),
    ("HitChance", "命中率", "%"),
    ("CritChance", "暴擊率", "%"),
    ("CritMultiplier", "暴擊倍率", " 倍"),
    ("Cooldown", "冷卻時間", " 秒"),
    ("TotalIgniteDPS", "點燃 DPS", ""),
    ("TotalBleedDPS", "流血 DPS", ""),
    ("TotalPoisonDPS", "中毒 DPS", ""),
    ("AverageHit", "平均命中傷害", ""),
    ("AverageBurstDamage", "平均爆發傷害", ""),
    ("AccuracyHitChance", "命中值對應命中率", "%"),
    ("ChannelTime", "引導時間", " 秒"),
    ("WithBleedDPS", "含流血 DPS", ""),
    ("WithIgniteDPS", "含點燃 DPS", ""),
    ("WithPoisonDPS", "含中毒 DPS", ""),
    ("TotalDot", "技能本身的持續傷害 DPS", ""),
    ("IgniteDPS", "單次點燃 DPS", ""),
    ("BleedDPS", "單次流血 DPS", ""),
    ("PoisonDPS", "單層中毒 DPS", ""),
    ("ImpaleDPS", "穿刺 DPS", ""),
)
DEFENCE = (
    ("TotalEHP", "有效生命", ""),
    ("Life", "生命", ""),
    ("EnergyShield", "能量護盾", ""),
    ("Armour", "護甲", ""),
    ("PhysicalDamageReduction", "物理減傷", "%"),
    ("Evasion", "閃避值", ""),
    ("EvadeChance", "閃避率", "%"),
    ("EffectiveBlockChance", "有效格擋率", "%"),
    ("EffectiveSpellBlockChance", "有效法術格擋率", "%"),
    ("DeflectChance", "偏斜率", "%"),
    ("StunThreshold", "暈眩門檻", ""),
    ("AilmentThreshold", "異常狀態門檻", ""),
    ("Ward", "守護", ""),
    ("DeflectionRating", "偏斜值", ""),
    ("DeflectEffect", "偏斜效果", "%"),
    ("BlockChance", "格擋率", "%"),
    ("BlockChanceMax", "格擋率上限", "%"),
    ("BlockChanceOverCap", "超出上限的格擋率", "%"),
    ("SpellBlockChance", "法術格擋率", "%"),
    ("SpellBlockChanceMax", "法術格擋率上限", "%"),
    ("ProjectileBlockChance", "投射物格擋率", "%"),
    ("EffectiveProjectileBlockChance", "有效投射物格擋率", "%"),
    ("MeleeEvadeChance", "近戰閃避率", "%"),
    ("ProjectileEvadeChance", "投射物閃避率", "%"),
    ("SpellEvadeChance", "法術閃避率", "%"),
    ("NumberOfDamagingHits", "可承受傷害擊中次數", ""),
    ("ElementalMaximumHitTaken", "元素最大單次承傷（最低值）", ""),
    ("totalTakenHit", "承受擊中總傷害", ""),
)
RESOURCES = (
    ("Mana", "魔力", ""),
    ("ManaUnreserved", "可用魔力", ""),
    ("ManaCost", "每次耗魔", ""),
    ("ManaPerSecondCost", "每秒耗魔", ""),
    ("ManaRegenRecovery", "每秒回魔", ""),
    ("ManaLeechGainRate", "每秒魔力偷取", ""),
    ("LifeRegenRecovery", "每秒生命回復", ""),
    ("EnergyShieldRecharge", "每秒能量護盾充能", ""),
    ("Spirit", "精魂", ""),
    ("SpiritReserved", "已保留精魂", ""),
    ("SpiritUnreserved", "可用精魂", ""),
    ("ManaReserved", "保留魔力", ""),
    ("ManaReservedPercent", "魔力保留比例", "%"),
    ("ManaUnreservedPercent", "可用魔力比例", "%"),
    ("ManaPercentCost", "單次魔力消耗比例", "%"),
    ("ManaPercentPerSecondCost", "每秒魔力消耗比例", "%"),
    ("ManaOnHitRate", "擊中時每秒取得魔力", ""),
    ("LifeUnreserved", "可用生命", ""),
    ("LifeReserved", "保留生命", ""),
    ("LifeReservedPercent", "生命保留比例", "%"),
    ("LifeUnreservedPercent", "可用生命比例", "%"),
    ("LifeLeechGainRate", "每秒生命偷取", ""),
    ("LifeCost", "每次生命消耗", ""),
    ("LifePerSecondCost", "每秒生命消耗", ""),
    ("ESCost", "每次能量護盾消耗", ""),
    ("ESPerSecondCost", "每秒能量護盾消耗", ""),
    ("EnergyShieldRechargeDelay", "能量護盾充能延遲", " 秒"),
    ("EnergyShieldRegenRecovery", "每秒能量護盾回復", ""),
    ("EnergyShieldLeechGainRate", "每秒能量護盾偷取", ""),
    ("EnergyShieldOnHitRate", "擊中時每秒取得能量護盾", ""),
    ("SpiritReservedPercent", "精魂保留比例", "%"),
    ("SpiritUnreservedPercent", "可用精魂比例", "%"),
    ("RageCost", "盛怒消耗", ""),
)
ATTRIBUTES = (
    ("Str", "力量", ""),
    ("Dex", "敏捷", ""),
    ("Int", "智慧", ""),
    ("ReqStr", "力量需求", ""),
    ("ReqDex", "敏捷需求", ""),
    ("ReqInt", "智慧需求", ""),
    ("EffectiveMovementSpeedMod", "移動速度倍率", " 倍"),
    ("TotalAttr", "屬性總和", ""),
    ("MovementSpeedWhileUsingSkill", "施放技能時移動速度倍率", " 倍"),
    ("MovementSpeedMod", "移動速度修正倍率", " 倍"),
    ("EffectiveLootRarityMod", "物品稀有度倍率", " 倍"),
)


def _stat_group(title, specs, sides):
    group = Group(title)
    for key, label, unit in specs:
        vals = [s.get(key) for s in sides]
        if any(v is not None for v in vals):
            group.rows.append(number_row(label, *vals, unit))
    return group


def _formula_values(side):
    values = {}
    for block in side.get("formula", ()):
        key = block["key"]
        if key not in ("TotalDPS", "Speed"):
            continue
        for line in block.get("lines", ()):
            m = re.fullmatch(r"(x )?([+-]?[\d.]+) \((.+)\)", line)
            if m:
                values[key, m[3], bool(m[1])] = float(m[2])
    return values


def _component_value(row, key):
    if row is None:
        return None
    val = row.get(key) or ("x 1" if key in ("inc", "more") else "")
    return str(val).replace(" to ", " – ").replace("x ", "× ") or None


def _damage_groups(left, right, field):
    groups = []
    for key in dict.fromkeys([*left, *right]):
        a, b = left.get(key, {}), right.get(key, {})
        if not any(p.get(k) for p in (a, b) for k in ("hit", "crit", "rows")):
            continue
        label = key.replace("MainHand", "主手 · ").replace("OffHand", "副手 · ")
        for en, zh in ELEMENTS.items():
            label = label.replace(en, zh)
        group = Group(f"{field} · {label}")
        for k, name in (("hit", "普通命中平均傷害"), ("crit", "暴擊平均傷害")):
            group.rows.append(number_row(name, a.get(k), b.get(k)))

        # Each PoB conversion component has its own base, increased and more factors.
        def component(row):
            return row.get("source"), row.get("convSrc")

        for m, n in _pairs(a.get("rows", []), b.get("rows", []), component, lambda r: r):
            source = (m or n).get("source", "")
            prefix = ELEMENTS.get(source, source) or ""
            for k, name in (
                ("base", "基礎範圍"),
                ("inc", "增加／減少"),
                ("more", "更多／更少"),
                ("total", "傷害範圍"),
            ):
                title = f"{prefix} · {name}"
                vals = [_component_value(row, k) for row in (m, n)]
                if k in ("inc", "more") and all(
                    v is None or re.fullmatch(r"× [+-]?\d+(?:\.\d+)?", v) for v in vals
                ):
                    group.rows.append(
                        number_row(title, *(float(v[2:]) if v else None for v in vals), " 倍")
                    )
                else:
                    group.rows.append(_text(title, *vals))
        groups.append(group)
    return groups


def calculation_groups(left, right):
    stats = [s["stats"] for s in (left, right)]
    offence = _stat_group("主技能輸出", OFFENCE, stats)
    full_dps = []
    for side in (left, right):
        value = side["stats"].get("FullDPS")
        included = any(
            g["enabled"] and g["includeInFullDPS"] for g in side["skills"]["socketGroups"]
        )
        full_dps.append(value if included or value else "未勾選")
    if "未勾選" in full_dps:
        row = _text(
            "完整 DPS", *(v if isinstance(v, str) or v is None else _num(v) for v in full_dps)
        )
        index = next(
            (i for i, r in enumerate(offence.rows) if r.label == row.label), len(offence.rows)
        )
        offence.rows[index : index + 1] = [row]
    elements = tuple(
        (k + "Resist", v + "抗性", "%") for k, v in ELEMENTS.items() if k != "Physical"
    )
    max_hits = tuple((k + "MaximumHitTaken", v + "最大單次承傷", "") for k, v in ELEMENTS.items())
    overcap = tuple(
        (k + "ResistOverCap", v + "超額抗性", "%") for k, v in ELEMENTS.items() if k != "Physical"
    )
    taken = tuple((k + "TakenHit", v + "承受擊中傷害", "") for k, v in ELEMENTS.items())
    incoming = tuple((k + "TakenDamage", v + "減傷前承傷", "") for k, v in ELEMENTS.items())
    groups = [
        offence,
        _stat_group("生存", DEFENCE, stats),
        _stat_group("抗性與最大承傷", elements + max_hits + overcap + incoming + taken, stats),
        _stat_group("資源與回復", RESOURCES, stats),
        _stat_group("屬性與移動", ATTRIBUTES, stats),
    ]
    mins = [s.get("Minion") or {} for s in stats]
    if any(mins):
        groups.append(_stat_group("召喚物輸出", OFFENCE, mins))
        groups.append(_stat_group("召喚物生存", DEFENCE + elements + max_hits, mins))
    a, b = _formula_values(left), _formula_values(right)
    formula = Group("PoB 傷害算式")
    labels = {
        **FORMULA,
        "base": "基礎",
        "increased/reduced": "增加／減少",
        "more/less": "更多／更少",
    }
    for key in dict.fromkeys([*a, *b]):
        stat, part, multiplier = key
        name = "命中 DPS" if stat == "TotalDPS" else "動作頻率"
        formula.rows.append(
            number_row(
                f"{name} · {labels.get(part) or mark_untranslated(part)}",
                a.get(key),
                b.get(key),
                " 次/秒"
                if part.endswith(" rate") or (stat == "Speed" and part == "base")
                else " 倍"
                if multiplier
                else "",
            )
        )
    if formula.rows:
        groups.append(formula)
    for key, name in (("damageParts", "命中傷害構成"), ("minionParts", "召喚物傷害構成")):
        groups.extend(_damage_groups(left.get(key, {}), right.get(key, {}), name))
    errors = Group("PoB 未能取得的明細")
    for key, name in (
        ("damageParts", "命中傷害構成"),
        ("minionParts", "召喚物傷害構成"),
        ("formula", "傷害算式"),
    ):
        messages = [s.get("detailErrors", {}).get(key) for s in (left, right)]
        if any(messages):
            errors.rows.append(_text(name, *messages))
    if errors.rows:
        groups.append(errors)
    return groups


SOURCE_QUERIES = {
    "dps": "傷害",
    "crit": "暴擊",
    "speed": "速度",
    "life": "生命",
    "es": "能量護盾",
    "evasion": "閃避",
    "armour": "護甲",
    "spirit": "精魂",
    "fireresist": "火焰抗性",
    "coldresist": "冰冷抗性",
    "lightningresist": "閃電抗性",
    "chaosresist": "混沌抗性",
}


def inspect_sources(service, slot, side, group):
    from poe2brain.desktop_character import _scenario
    from poe2brain.pob.bridge import Pob2BridgeError

    side["sources"] = {}
    for query in SOURCE_QUERIES:
        params = {"query": query, "slot": slot, "aliasOnly": True}
        if group and query in ("dps", "crit", "speed"):
            params["skillGroup"] = group
        try:
            side["sources"][query] = service.bridge.call("calc_breakdown", params)
        except Pob2BridgeError as exc:
            side.setdefault("detailErrors", {})[query] = str(exc)
    scenario_slot = f"{slot}_scenario"
    try:
        service.clone_slot(slot, scenario_slot, activate=False)
        service.audit_build(slot=scenario_slot, apply_dewater=True)
        side["scenarios"] = {}
        for mode in ("boss", "mapping"):
            if mode == "mapping":
                service.bridge.call(
                    "set_config",
                    {
                        "slot": scenario_slot,
                        "values": {"enemyIsBoss": "None", "presetBossSkills": "None"},
                        "resetKeys": ["conditionKilledRecently", "conditionCritRecently"],
                    },
                )
            snapshot = service.bridge.call("get_character_snapshot", {"slot": scenario_slot})
            side["scenarios"][mode] = _scenario(snapshot)
    except Pob2BridgeError as exc:
        side.setdefault("detailErrors", {})["scenarios"] = str(exc)


def _source_identity(mod, side):
    from poe2brain.desktop_skill_sources import _item_display, _match_item, _passive_label

    kind = mod.get("sourceType")
    label = mod.get("sourceLabel") or kind or ""
    if kind == "Item":
        # Local defence rows identify the slot before the item name.
        prefix, _, remainder = label.partition(": ")
        names = {item["slot"] for item in side.get("items", [])}
        matched, title, base, slot = _match_item(
            side.get("items", []), remainder if prefix in names else label
        )
        slot = (matched or {}).get("slot") or slot or prefix
        _, display = _item_display(matched, title, base, slot)
        if "Jewel" in slot:
            return "珠寶插槽", display
        if "Weapon" in slot or "Quiver" in slot:
            return "主副手武器", display
        return "防具與飾品", display
    if kind == "Tree":
        return "天賦樹與昇華", _passive_label(label, side.get("treeVersion", "0_5"))
    modules = {
        "Skill": "技能與輔助寶石",
        "Base": "角色基礎值",
        "Config": "計算設定",
        "Strength": "力量加成",
        "Intelligence": "智慧加成",
        "Dexterity": "敏捷加成",
        "Quest": "章節獎勵",
    }
    module = modules.get(kind, "符文與其他")
    return module, module if kind == label and kind in modules else term(label)


def provenance_comparison(left, right):
    """Compare like stats and scopes only. Multiply independent MORE modifiers."""
    from poe2brain.desktop_skill_sources import OP_MAP, STAT_MAP

    stat_labels = dict((key, label) for key, label, _ in DEFENCE + RESOURCES)
    stat_labels.update({k + "Resist": v + "抗性" for k, v in ELEMENTS.items()})
    stat_labels.update(
        {
            "Defences": "防禦",
            "Armour (Local Defence)": "裝備基底護甲",
            "Evasion (Local Defence)": "裝備基底閃避",
            "EnergyShield (Local Defence)": "裝備基底能量護盾",
        }
    )
    result = {}
    for query, title in SOURCE_QUERIES.items():
        buckets = []
        counts = []
        for side in (left, right):
            calc = side.get("sources", {}).get(query, {})
            mods = calc.get("modifiers") or []
            counts.append([len(mods), calc.get("modifierCountTotal")])
            cells = defaultdict(list)
            for mod in mods:
                op = mod.get("modType")
                value = mod.get("value")
                if op not in ("BASE", "INC", "MORE") or not isinstance(value, (int, float)):
                    continue
                module, label = _source_identity(mod, side)
                key = module, mod["statName"], op, str(mod.get("flags") or "")
                cells[key].append((label, value))
            buckets.append(cells)
        rows = []
        for key in sorted(buckets[0].keys() | buckets[1].keys()):
            module, stat, op, flags = key
            totals, details = [], []
            for cells, (listed, expected) in zip(buckets, counts, strict=True):
                parts = cells.get(key, [])
                if op == "MORE":
                    total = (prod(1 + v / 100 for _, v in parts) - 1) * 100
                else:
                    total = sum(v for _, v in parts)
                totals.append(total if parts or expected == listed else None)
                details.append([[label, v] for label, v in parts])
            name = stat_labels.get(stat) or STAT_MAP.get(stat, (None,))[0] or term(stat)
            row = number_row(name, *totals, "%" if op in ("INC", "MORE") else "")
            rows.append(
                dict(
                    module=module,
                    stat=name,
                    operation=OP_MAP[op],
                    flags=flags,
                    left=row.left,
                    right=row.right,
                    difference=row.difference,
                    details=details,
                )
            )
        result[query] = dict(title=title, rows=rows, counts=counts)
    return result


CONFIG_LABELS = {
    "enemyIsBoss": "敵人階級",
    "presetBossSkills": "首領技能預設",
    "enemySizePreset": "敵人體型",
    "conditionEnemyBlinded": "敵人被致盲",
    "conditionEnemyChilled": "敵人被冰緩",
    "conditionEnemyFrozen": "敵人被冰凍",
    "conditionEnemyIgnited": "敵人被點燃",
    "conditionEnemyBleeding": "敵人正在流血",
    "conditionEnemyShocked": "敵人被感電",
    "conditionMoving": "角色正在移動",
    "conditionCritRecently": "近期造成暴擊",
    "conditionBeenHitRecently": "近期被擊中",
    "multiplierRage": "盛怒層數",
    "multiplierNearbyEnemies": "附近敵人數",
    "multiplierNearbyRareOrUniqueEnemies": "附近稀有或傳奇敵人數",
    "companionInPresence": "夥伴在場",
    "multiplierCurrentManaPercentage": "目前魔力百分比",
}


# PoB may strip whitespace between lines when it reads XML attribute entities.
_CONFIG_VALUES = {"".join(value.split()): label for value, label in OPTION_VALUES.items()}


def _config_value(value):
    if isinstance(value, str):
        return _CONFIG_VALUES.get("".join(value.split())) or _affix(value)
    return _show(value)


def config_groups(left, right):
    sides = (left, right)
    setup = Group("存檔配置")
    setup.rows.append(_text("武器組", left.get("weaponSet"), right.get("weaponSet")))
    config = [s["config"] for s in sides]
    setup.rows.append(_text("自訂詞綴", *(c.get("customMods") or None for c in config)))
    options = [c.get("input") or {} for c in config]
    group = Group("PoB 計算條件")
    for key in sorted(options[0].keys() | options[1].keys()):
        values = [o.get(key) for o in options]
        label = CONFIG_LABELS.get(key) or OPTION_LABELS.get(key) or mark_untranslated(key)
        row = _text(label, *values)
        row.left, row.right = map(_config_value, values)
        group.rows.append(row)
    return [setup, group]
