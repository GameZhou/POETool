# SPDX-License-Identifier: GPL-3.0-only
"""Readable result sections; the UI also exposes the engine's complete JSON."""

import math
from collections import Counter

from poe2brain.desktop_character import DAMAGE_TYPES, SCENARIOS
from poe2brain.knowledge.tw_names import keyword_text, tw_name
from poe2brain.knowledge.tw_passives import display_term, mark_untranslated, passive_text

LABELS = {
    "patch": "游戏数据版本",
    "default_league": "默认赛季",
    "version": "引擎版本",
    "cache_dir": "缓存目录",
    "gamedata_db_ready": "离线数据库就绪",
    "pob2_runtime_ready": "PoB2 运行库就绪",
    "license": "许可证",
    "attribution": "原作者",
    "class_name": "职业",
    "ascendancy_name": "升华",
    "main_skill": "主技能",
    "full_dps": "完整 DPS",
    "total_dps": "总 DPS",
    "total_ehp": "有效生命",
    "level": "等级",
    "life": "生命",
    "energy_shield": "能量护盾",
    "mana": "魔力",
    "slot": "构筑槽位",
    "name": "名称",
    "rarity": "稀有度",
    "item_class": "物品类别",
    "base_type": "物品基底",
    "item_level": "物品等级",
    "mods": "词缀",
    "filter_path": "过滤器文件",
    "strictness": "严格度",
    "filter_name": "过滤器名称",
    "valid": "校验通过",
    "error_count": "错误数",
    "warning_count": "警告数",
    "total_blocks": "规则块数",
    "validation": "校验",
    "diagnostics": "诊断",
    "league": "赛季",
    "price_exalted": "崇高石报价",
    "estimated_exalted": "估值（崇高石）",
    "price_source": "价格来源",
    "trade_url": "交易链接",
    "status": "状态",
    "index_updated_at": "索引更新时间",
    "total_store_builds": "已缓存构筑",
    "theme_count": "配色主题数",
    "sound_style_count": "音效风格数",
    "visual_themes": "配色主题",
    "sound_styles": "音效风格",
    "notes": "说明",
    "targets": "目标词缀",
    "ilvl": "物品等级",
    "exalted": "折合崇高石",
    "chaos": "折合混沌石",
    "divine": "折合神聖石",
    "source": "数据来源",
    "change_7d_pct": "七天变动（%）",
    "facts": "机制规则",
    "poe2_live_rule": "当前规则",
    "formula_expr": "公式",
    "poe1_trap": "一代机制差异",
    "summary": "摘要",
    "slot_a": "基准槽位",
    "slot_b": "对比槽位",
    "effective_dps_before": "原有效 DPS",
    "effective_dps_after": "新有效 DPS",
    "effective_dps_pct": "有效 DPS 变化（%）",
}
KINDS = {
    "gem": "寶石",
    "base_item": "基底",
    "keyword": "關鍵字",
    "unique": "傳奇",
    "mechanic": "机制",
    "augment": "增幅",
    "crafting_lever": "工藝通貨",
    "runeforge_recipe": "符文鍛造配方",
    "ascendancy": "昇華職業",
}

NAME_FIELDS = {
    "name",
    "term",
    "class_name",
    "ascendancy_name",
    "main_skill",
    "base_type",
    "source_base",
    "suggested_bases",
    "matching_bases",
    "added_uniques",
    "removed_uniques",
    "unique_items",
    "active_skills",
    "support_gems",
    "keystones",
    "tags",
    "notables",
    "notable_names",
    "added_skills",
    "removed_skills",
    "added_keystones",
    "removed_keystones",
    "added_notables",
    "removed_notables",
    "granted_skills",
    "replaces_ascendancy",
    "replaced_by_ascendancy",
}


def term(value):
    return display_term(value) if isinstance(value, str) else display(value)


def class_label(value):
    from poe2brain.filters.grammar import to_filter_class

    return term(to_filter_class(value) or value)


def display(value):
    if value is None:
        return "暂无"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    return str(value)


GEAR_SLOTS = {
    "Weapon": "武器",
    "Weapon 1": "主手武器",
    "Weapon 2": "副手裝備",
    "Helmet": "頭部",
    "Body Armour": "胸甲",
    "Gloves": "手套",
    "Boots": "鞋子",
    "Amulet": "護身符",
    "Ring": "戒指",
    "Belt": "腰帶",
    "Charm": "護符",
    "Flask": "藥劑",
    "Jewel": "珠寶",
}
DAMAGE_LABELS = dict(zip(DAMAGE_TYPES, ("物理", "火焰", "冰冷", "閃電", "混沌"), strict=True))
AFFIX_STATS = {
    **{k + " Resistance": v + "抗性" for k, v in DAMAGE_LABELS.items() if k != "Physical"},
    "maximum Energy Shield": "最大能量護盾",
    "Energy Shield": "能量護盾",
    "maximum Mana": "最大魔力",
    "maximum Life": "最大生命",
    "Spirit": "精魂",
    "Mana Regeneration Rate": "魔力回復率",
    "Ignite Magnitude": "點燃幅度",
    "Armour, Evasion and Energy Shield": "護甲、閃避和能量護盾",
    "Ignite Duration on Enemies": "敵人點燃持續時間",
}


def _slot_name(key):
    if key in GEAR_SLOTS:
        return GEAR_SLOTS[key]
    if key.endswith(" Swap"):
        return _slot_name(key.removesuffix(" Swap")) + "（副武器組）"
    if " Jewel Socket " in key:
        item, index = key.rsplit(" Jewel Socket ", 1)
        return f"{_slot_name(item)} · 珠寶插槽 {index}"
    prefix, separator, number = key.partition(" ")
    return GEAR_SLOTS.get(prefix, prefix) + separator + number


def _affix(text):
    from poe2brain.knowledge.tw_affixes import rolled_affix

    return mark_untranslated(rolled_affix(text))


def _character_equipment(report):
    items = report.get("items") or []
    if not items:
        yield "body", "PoB2 尚未提供可顯示的裝備。"
        return
    yield "heading", f"目前裝備配置 · {len(items)} 件"
    suggestions = report.get("suggestions") or {}
    upgrades = {r["slot"]: r for r in suggestions.get("affixes", [])}
    kinds = {
        "implicit": "固定詞綴",
        "explicit": "顯性詞綴",
        "enchant": "附魔",
        "rune": "插槽效果",
        "buff": "效果",
        "requirement": "需求",
    }
    for item in items:
        slot = _slot_name(item["slot"])
        base = term(item["baseName"])
        title = item["title"]
        if title:
            title = term(title) if item["rarity"] == "UNIQUE" else title
            base = f"{title} · {base}"
        yield "title", f"{slot}    {base}"
        stats = []
        if item.get("itemLevel"):
            stats.append(f"物品等級 {item['itemLevel']}")
        if item.get("quality"):
            stats.append(f"品質 {item['quality']}%")
        if item["corrupted"]:
            stats.append("已汙染")
        defences = item.get("defences") or {}
        for key in ("Armour", "Evasion", "EnergyShield"):
            if defences.get(key):
                stat = {"Armour": "護甲", "Evasion": "閃避", "EnergyShield": "能量護盾"}[key]
                stats.append(f"{stat} {defences[key]}")
        if stats:
            yield "body", "     ".join(stats)
        if item["slot"].startswith(("Flask ", "Charm ")):
            yield "body", "PoB2 勾选生效" if item["active"] else "PoB2 未勾选生效"
        if item.get("runes"):
            yield "body", "鑲嵌    " + "、".join(term(rune) for rune in item["runes"])
        upgrade = upgrades.get(item["slot"])
        if upgrade and upgrade["mods"]:
            goal = "输出" if upgrade["metric"] == "FullDPS" else "有效生命"
            yield "body", f"换装优先词缀 · {goal}"
            for n, mod in enumerate(upgrade["mods"], 1):
                localized = suggestions.get("affix_names", {}).get(mod)
                yield "body", f"    {n}. {localized or _affix(mod)}"
        for mod in item.get("mods") or []:
            fractured = "破裂 · " if mod["fractured"] else ""
            state = " 〔PoB2 未解析〕" if mod["unparsed"] else ""
            yield "body", f"  {fractured}{kinds[mod['kind']]}    {_affix(mod['text'])}{state}"


def _number(value, suffix=""):
    if value is None:
        return "—"
    if value == float("inf"):
        return "∞"
    return f"{value:,.2f}".rstrip("0").rstrip(".") + suffix


def slot_dps_metric(data):
    groups = (data.get("skills") or {}).get("socketGroups", ())
    if data.get("full_dps") or any(g.get("enabled") and g.get("includeInFullDPS") for g in groups):
        return "完整 DPS", "full_dps"
    return (
        ("主技能綜合 DPS", "combined_dps") if "combined_dps" in data else ("命中 DPS", "total_dps")
    )


def _slot_sections(data, view):
    from poe2brain.desktop_tree import geometry

    groups = data["skills"]["socketGroups"]
    tree = data["tree"]
    ids = tree["allocatedNodeIds"]
    if view == "裝備":
        yield from _character_equipment(data)
        return
    if view == "技能":
        main = data["skills"]["mainSocketGroup"]
        for group in sorted(groups, key=lambda g: (g["index"] != main, g["index"])):
            name = group.get("mainActiveSkillName") or group.get("label") or ""
            state = " · 主技能" if group["index"] == main else ""
            if not group["enabled"]:
                state += " · 停用"
            yield "title", f"第 {group['index']} 組　{term(name)}{state}"
            for g in group["gems"]:
                kind = "輔助" if g["isSupport"] else "技能"
                yield (
                    "body",
                    (
                        f"{kind}　{term(g['name'])}　等級 {g['level']}　品質 {g['quality']}%"
                        + ("" if g["enabled"] else " · 停用")
                    ),
                )
        return
    if view == "天賦":
        version = tree["treeVersion"]
        yield "heading", f"已配置 {len(ids)} 個節點 · 天賦樹 {version.replace('_', '.')}"
        try:
            nodes = geometry(version)[0]
        except (ValueError, OSError):
            nodes = {}
            yield "body", "本機缺少此版本圖資，以下列出存檔內的節點 ID。"
        for nid in ids:
            node = nodes.get(nid, {})
            name, effects = passive_text(version, nid, node.get("name", ""), node.get("stats", ()))
            yield "title", f"{name}　#{nid}"
            if effects:
                yield "body", "　".join(effects)
        return
    role = term(data.get("ascendancy_name") or data.get("class_name"))
    yield "heading", f"等級 {data['level']}　{role}　·　{term(data.get('main_skill'))}"
    yield (
        "body",
        (
            f"槽位 {data['slot']}　·　{len(groups)} 組技能　"
            f"·　{len(data['items'])} 件裝備　·　{len(ids)} 個天賦節點"
        ),
    )
    yield "title", "傷害"
    label, key = slot_dps_metric(data)
    yield "body", f"{label}　{_number(data.get(key))}"
    yield "body", f"命中 DPS　{_number(data.get('total_dps'))}"
    if key != "full_dps":
        yield "body", "此構築未勾選計入完整 DPS 的技能組。"
    yield "title", "防禦與資源"
    for label, key in (
        ("有效生命", "total_ehp"),
        ("生命", "life"),
        ("能量護盾", "energy_shield"),
        ("閃避值", "evasion"),
        ("護甲", "armour"),
        ("魔力", "mana"),
        ("可用精魂", "spirit_unreserved"),
    ):
        yield "body", f"{label}　{_number(data.get(key))}"
    yield "title", "抗性"
    for label, key in (
        ("火焰", "fire_resist"),
        ("冰冷", "cold_resist"),
        ("閃電", "lightning_resist"),
        ("混沌", "chaos_resist"),
    ):
        yield "body", f"{label}　{_number(data.get(key), '%')}"


def _hit_parts(scenario):
    total = sum(scenario["hit_types"].values())
    return "    ".join(
        f"{DAMAGE_LABELS[kind]} {_number(value)}（{value / total:.1%}）"
        for kind, value in scenario["hit_types"].items()
        if value > 0 and total > 0
    )


def _character_offence(report):
    scenarios = report.get("scenarios") or {}
    if not scenarios:
        yield "body", "PoB2 暂未返回技能计算。"
        return
    skills = report.get("skills", {})
    group = next((g for g in skills.get("socketGroups", []) if g["isMainSkill"]), {})
    yield "heading", f"PoB2 所选主技能 · {term(group.get('mainActiveSkillName'))}"
    for gem in group.get("gems", []):
        label = "輔助" if gem["isSupport"] else "技能"
        state = "" if gem["enabled"] else " · 已禁用"
        yield (
            "body",
            f"{label}    {term(gem['name'])}    等級 {gem['level']}"
            f" · 品質 {gem['quality']}%{state}",
        )

    for key, label in SCENARIOS.items():
        if key not in scenarios:
            continue
        data = scenarios[key]
        damage = data["damage"]
        yield "title", f"{label}  ·  {data['actor']}"
        yield (
            "body",
            (
                f"平均單次命中 {_number(damage.get('AverageHit'))}    "
                f"命中 DPS {_number(damage.get('TotalDPS'))}    "
                f"綜合 DPS {_number(damage.get('CombinedDPS'))}"
            ),
        )
        parts = _hit_parts(data)
        if parts:
            yield "body", "平均命中構成（計入暴擊）    " + parts
        if damage.get("TotalDotDPS"):
            yield "body", f"持續傷害 DPS    {_number(damage['TotalDotDPS'])}"
        ailments = []
        for kind, local in (("Ignite", "點燃"), ("Bleed", "流血"), ("Poison", "中毒")):
            value = damage.get("Total" + kind + "DPS") or damage.get(kind + "DPS")
            if value:
                ailments.append(f"{local} {_number(value)}")
        if ailments:
            yield "body", "異常狀態 DPS（分項）    " + "    ".join(ailments)
        yield (
            "body",
            (
                f"暴擊率 {_number(damage.get('CritChance'), '%')}    "
                f"命中率 {_number(damage.get('HitChance'), '%')}    "
                f"計算頻率 {_number(damage.get('Speed'), ' 次/秒')}"
            ),
        )
        for k, label in (("Cooldown", "冷卻"), ("ChannelTime", "PoB2 引導時間")):
            if damage.get(k):
                yield "body", f"{label} {_number(damage[k], ' 秒')}"

    if any(i["title"] == "Blackflame" for i in report.get("items", [])):
        yield "body", f"{term('Blackflame')}使點燃造成混沌傷害，命中構成仍按命中本身顯示。"
    groups = report.get("skill_comparison", [])
    if groups:
        yield "title", "首领情境 · 已启用技能组单独比较"
        yield "body", "各技能组独立运行，触发条件、武器切换和技能循环由实际操作决定。"
        for row in groups:
            selected = "  ·  所选主技能" if row["index"] == group.get("index") else ""
            yield "body", f"{term(row['name'])}    {_number(row['dps'])} DPS{selected}"
    if leading := report.get("leading_skill"):
        damage = leading["damage"]
        yield "title", f"首领预设最高技能组 · {term(leading['name'])}"
        if parts := _hit_parts(leading):
            yield "body", "平均命中構成（計入暴擊）    " + parts
        yield (
            "body",
            (
                f"命中 DPS {_number(damage.get('TotalDPS'))}    "
                f"持續傷害 DPS {_number(damage.get('TotalDotDPS'))}"
            ),
        )


def _character_combat(report):
    yield "heading", "清图与首领模拟"
    yield "body", "清图使用普通敌人和稳定配置。首领使用 PoB2 首领预设，两种情境均按本地存档计算。"
    for key in ("mapping", "boss"):
        scenario = (report.get("scenarios") or {}).get(key)
        if not scenario:
            yield "body", f"{SCENARIOS[key]}未完成。"
            continue
        stats = scenario["stats"]
        damage = scenario["damage"]
        dps = damage.get("CombinedDPS", 0) or damage.get("TotalDPS", 0)
        preset = scenario["boss_preset"]
        presets = {"Pinnacle": "巔峰頭目", "Uber": "終極頭目", "None": "一般敵人"}
        preset = presets.get(preset, preset)
        yield (
            "title",
            f"{SCENARIOS[key]}  ·  {preset}" if key == "boss" else SCENARIOS[key],
        )
        yield (
            "body",
            (
                f"主技能 {_number(dps)} DPS    "
                f"有效生命 {_number(stats['TotalEHP'])}    "
                f"可用精魂 {_number(stats['SpiritUnreserved'])}"
            ),
        )
        if dps > 0:
            yield (
                "body",
                f"有效输出时间 70% ≈ {_number(dps * 0.7)} DPS    50% ≈ {_number(dps * 0.5)} DPS",
            )
        yield (
            "body",
            "单次承伤上限（满资源）    "
            + "    ".join(
                f"{label} {_number(stats.get(kind + 'MaximumHitTaken'))}"
                if kind != "Chaos" or not stats["ChaosInoculation"]
                else "混沌 免疫"
                for kind, label in DAMAGE_LABELS.items()
            ),
        )
        yield (
            "body",
            (
                f"預設敵人一擊減傷後 {_number(stats.get('totalTakenHit'))}    "
                f"護甲 {_number(stats['Armour'])}    "
                f"閃避率 {_number(stats['EvadeChance'], '%')}    "
                f"偏斜率 {_number(stats['DeflectChance'], '%')}    "
                f"格擋率 {_number(stats['EffectiveBlockChance'], '%')}"
            ),
        )
        incoming = [
            f"{label} {_number(stats[kind + 'TakenHit'])}"
            for kind, label in DAMAGE_LABELS.items()
            if stats.get(kind + "TakenHit", 0) > 0
        ]
        if incoming:
            yield "body", "該次命中承傷構成    " + "    ".join(incoming)
        yield (
            "body",
            (
                f"護盾充能 {_number(stats['EnergyShieldRecharge'])}/秒    "
                f"充能延遲 {_number(stats['EnergyShieldRechargeDelay'])} 秒    "
                f"護盾偷取 {_number(stats.get('EnergyShieldLeechGainRate'))}/秒"
            ),
        )
        cost = stats["ManaPerSecondCost"]
        regen = stats["ManaRegenRecovery"]
        if cost > 0:
            yield "body", f"施放時每秒耗魔 {_number(cost)}    每秒回魔 {_number(regen)}"
            if cost > regen:
                yield (
                    "body",
                    f"僅靠回魔可維持的施放時間占比約 {regen / cost:.0%}，"
                    "冷卻與走位會留出回魔時間。",
                )
    yield (
        "body",
        "输出占比是走位与停手的估算示例。可用同一首领的实际击杀时间对照，"
        "承伤也会随招式和地图词缀变化。",
    )


def _character_upgrades(report):
    yield "heading", "提升方案"
    suggestions = report.get("suggestions") or {}
    if not suggestions:
        yield "body", report.get("calculation_error") or "PoB2 尚未返回可用的模拟结果。"
        return
    yield "body", "以下改动分别使用当前 BD 的首领配置计算。多项改动的收益需重新模拟。"
    boss = (report.get("scenarios") or {}).get("boss", {}).get("stats", {})
    if boss.get("SpiritUnreserved", 0) < 0:
        missing = abs(boss["SpiritUnreserved"])
        yield "title", f"先解决精魂缺口 · 缺 {missing} 点"
        groups = {g["index"]: g for g in (report.get("skills") or {}).get("socketGroups", [])}
        for row in suggestions.get("reservation", [])[:3]:
            group = groups.get(row["index"], {})
            removed = "、".join(
                term(g["name"])
                for g in group.get("gems", [])
                if not g["isSupport"] and g["name"] != row["name"]
            )
            status = f"，同组的 {removed} 也会关闭" if removed else ""
            after = row["stats"]
            yield "body", f"停用 {term(row['name'])}{status}。"
            yield (
                "body",
                (
                    f"可用精魂 −{missing} → {after['SpiritUnreserved']:+g}    "
                    f"主技能綜合 DPS {_number(boss.get('CombinedDPS'))}"
                    f" → {_number(after['CombinedDPS'])}"
                ),
            )
        yield "body", f"若要保留全部持续技能，先补足 {missing} 点可用精魂，再重新分析。"
    if boss and boss["ManaPerSecondCost"] > boss["ManaRegenRecovery"]:
        gap = boss["ManaPerSecondCost"] - boss["ManaRegenRecovery"]
        yield "title", "稳定魔力循环"
        yield "body", f"连续施放时每秒差 {_number(gap)} 魔力。"
        efficient = suggestions.get("efficient_support")
        if efficient:
            action = (
                f"换掉 {term(efficient['replaces_gem'])}"
                if efficient["replaces_gem"]
                else "装入空位"
            )
            yield "body", f"{term(efficient['name'])} {action}"
            yield (
                "body",
                f"每秒耗魔 {_number(boss['ManaPerSecondCost'])}"
                f" → {_number(efficient['mana_per_second_after'])}    "
                f"DPS {_number(efficient['dps_before'])} → {_number(efficient['dps_after'])}",
            )
        else:
            yield "body", "可比较减耗辅助和魔力回復率装备，换装后核对每秒消耗、回復与输出。"
    shield = suggestions.get("shield")
    if shield:
        yield "title", f"提高物理承伤 · {_slot_name(shield['slot'])} {term(shield['base'])}"
        yield "body", f"{_affix(shield['from'])} → {_affix(shield['to'])}"
        yield (
            "body",
            (
                f"能量護盾 {_number(shield['es_before'])} → {_number(shield['es_after'])}    "
                f"物理單次承傷 {_number(shield['phys_before'])} → {_number(shield['phys_after'])}"
            ),
        )
        yield "body", "这是保留其余词缀的换装模拟，可用作看装目标。"
    supports = suggestions.get("supports") or []
    if supports:
        yield "title", "提升主技能输出 · PoB2 单颗輔助寶石模拟"
        for row in supports:
            action = f"换掉 {term(row['replaces_gem'])}" if row["replaces_gem"] else "装入空位"
            yield (
                "body",
                (
                    f"{term(row['name'])} {action}    "
                    f"DPS {_number(row['dps_before'])} → {_number(row['dps_after'])}"
                    f"（+{row['dps_pct']:.1f}%）"
                ),
            )
            if row.get("mana_per_second_after") is not None:
                yield (
                    "body",
                    (
                        f"每秒耗魔 {_number(row['mana_per_second_after'])}    "
                        f"每秒回魔 {_number(row['mana_regen_after'])}"
                        f"    可用精魂 {row['spirit_unreserved_after']:+d}"
                    ),
                )
        yield "body", "请优先确认精魂与魔力循环。每条模拟单独应用，改动多项后可重新分析。"
    elif "supports" not in report.get("detail_errors", {}):
        yield "title", "主技能輔助寶石"
        yield "body", "当前技能组未找到满足筛选条件且提高 DPS 的替换。可在 PoB2 核对主技能。"

    yield "title", "换装时优先看的词缀"
    affixes = [row for row in suggestions.get("affixes", []) if row["mods"]]
    if affixes:
        yield "body", "每个部位列出 PoB2 排在首位的替换装备词缀。其余候选见「装备与词缀」。"
        for row in affixes:
            target = "输出" if row["metric"] == "FullDPS" else "有效生命"
            mod = row["mods"][0]
            name = suggestions.get("affix_names", {}).get(mod) or _affix(mod)
            yield "body", f"{_slot_name(row['slot'])} · {target}    {name}"
    else:
        yield "body", "本次未取得可排序的装备词缀。"

    yield "title", "下一步天赋 · 五点内可达"
    for metric, target in (("FullDPS", "输出 DPS"), ("TotalEHP", "有效生命")):
        rows = suggestions.get("passives", {}).get(metric, [])
        for row in rows:
            name, effects = passive_text(
                report.get("tree_version", "0_5"),
                row.get("node_id"),
                row["name"],
                row.get("stats") or (),
            )
            yield (
                "body",
                f"{target} · {name}    {row['path_dist']} 點（含過路點）"
                f"    整条路径 +{row['full_path_pct']:.1f}%"
                f"    平均每点 +{row['per_point_pct']:.1f}%",
            )
            if effects:
                yield "body", "　".join(effects)
        if not rows:
            yield "body", f"{target} · 本次没有可展示的正收益路径。"
    errors = report.get("detail_errors") or {}
    if errors:
        labels = {
            "supports": "輔助寶石",
            "FullDPS": "输出天赋",
            "TotalEHP": "生存天赋",
            "mapping": "清图",
            "reservation": "精魂",
            "shield": "護盾词缀",
        }
        yield "body", "未完成的模拟：" + "、".join(labels.get(k, _slot_name(k)) for k in errors)


def equipped_label(item):
    name = item.get("title") or ""
    if item["rarity"] == "UNIQUE":
        name = term(name)
    return " · ".join(filter(None, (_slot_name(item["slot"]), name, term(item["baseName"]))))


def _materials(names):
    currency, *omens = names
    if omens:
        active = "、".join(f"{term(n)} × 1" for n in omens)
        return f"先启用 {active}，再用 {term(currency)} × 1"
    return f"{term(currency)} × 1"


def finish_lines(choices):
    for option in choices:
        yield (
            "body",
            (
                f"可选精修　{_materials(option['currencies'])}。可移除「"
                + "、".join(option["removes"])
                + f"」，单次补中末词 {option['chance']:.2%}。"
            ),
        )


def _gate_conditions(gate):
    if gate["accept"]:
        yield "body", "以下任一條達到所列階級或更高即可。"
        for label in gate["accept"]:
            yield "body", label
    if gate["room"]:
        slots = "、".join(
            f"{n} 个{side}"
            for key, side in (("prefix", "前缀位"), ("suffix", "后缀位"))
            if (n := gate["slots"][key])
        )
        yield (
            "body",
            f"升阶也可继续　出了杂词，只要仍为未中目标留足 {slots}，且没有占用同组或封锁生成即可。",
        )


def _gate_alternatives(gate):
    for choice in gate.get("bone_choices", []):
        yield (
            "body",
            (
                f"同一件半成品的另一种揭露方式　{_materials(choice['currencies'])}，"
                f"单次命中 {choice['chance']:.2%}。"
            ),
        )
    if other := gate.get("basic"):
        yield (
            "body",
            (
                f"也可使用 {term(other['currency'])}，單次過線率為 {other['chance']:.2%}。"
                "每次操作消耗一顆。"
            ),
        )
        if other["accept"] != gate["accept"]:
            yield "body", "普通石可留　" + "、".join(other["accept"])


def gate_lines(gate):
    yield from _gate_conditions(gate)
    yield "body", f"本次过线概率 {gate['chance']:.2%}。"
    yield from _gate_alternatives(gate)


def _checkpoint_notes(row, index, gate):
    gates = row["checkpoints"]
    count = row["stop_count"]
    if len(gate["matched"]) >= count:
        yield "body", f"已中 {len(gate['matched'])} 條且保留詞仍在，可收手試裝。"
    if index == 1 and gate["rarity"] == "normal" and gate["chance"] > 0:
        yield (
            "body",
            f"从白底筛到这里，平均 {1 / gate['chance']:.2f} 件底材。首次未过线就放弃这件。",
        )
        if len(row.get("opening_branches", [])) > 1:
            for branch in row["opening_branches"]:
                if second := branch["next"]:
                    goal = "、".join(second["accept"]) or "保留目标词位"
                    action = _materials(second["currencies"])
                    yield (
                        "body",
                        (
                            f"　若出「{branch['hit']}」，下一步为{action}。"
                            f"留「{goal}」，单次过线 {second['chance']:.2%}。"
                        ),
                    )
                else:
                    yield "body", f"　若出「{branch['hit']}」，先收手。"
    elif gate["chance"] < 1:
        if gate["rarity"] == "magic" and not gate["room"]:
            yield "body", "未过线就停止投入这件。"
        else:
            yield "body", "未过线先停。把实物贴入「逐步跟做」核对剩余词位及精修条件。"
    if index == 2 and row.get("magic_pair") is not None:
        pair = row["magic_pair"]
        yield (
            "body",
            f"固定使用上述蜕变石、增幅石各至多一颗，白底做出两条合格蓝词的概率为 {pair:.2%}。",
        )
        if pair > 0:
            first, second = (term(g["currencies"][0]) for g in gates[:2])
            yield (
                "body",
                (
                    f"筛到一件双词蓝底，平均用 {first} × {1 / pair:.2f}、"
                    f"{second} × {gates[0]['chance'] / pair:.2f}。"
                ),
            )
            yield "body", "已有同物等、同基底的合格双词蓝装，可跳过这两步。"
    if gate["bone"] and 0 < gate["chance"] < 1:
        p = gate["chance"]
        yield (
            "body",
            (
                "揭露落空可以收手。若只新增了一条错的褻瀆词，"
                f"{_materials(['Orb of Annulment', 'Omen of Light'])}定向移除。"
                f"恢复后重试至命中，平均需 {1 / p:.2f} 次揭露、"
                f"{(1 - p) / p:.2f} 套移除材料。"
            ),
        )
        yield "body", "左旋、右旋与切削可控制混沌石移除的词。褻瀆专属目标需通过揭露取得。"
    elif (
        index == len(gates) and not gate["finish"] and not gate["bone"] and gate["rarity"] == "rare"
    ):
        yield (
            "body",
            "若最后补词落空，可保留现状。贴入实物后，跟做会比较左旋去前缀、右旋去后缀与切削最低需求等级词的单次用量和命中率。",
        )
    yield from finish_lines(gate["finish"])
    if index < len(gates) and gate["accept"]:
        yield "body", f"下步示例按「{gate['example']}」计算。其他合格结果可贴入跟做重算。"


def _equipped_budget(row):
    budget = row.get("budget") or {}
    if not budget or "unavailable" in budget:
        yield "body", budget.get("unavailable", "此路線的重試用量尚未計算。")
        return

    def amount(value):
        return f"{value:.3g}" if 0 < value < 0.01 else _number(value)

    success = budget["success"]
    yield "body", f"从这件起步，在停手前做齐本档目标的概率 {amount(success * 100)}%。"
    units = "、".join(f"{term(k)} × {amount(n)}" for k, n in budget["per_attempt"].items())
    yield "body", "本件从开工到收手的平均用量　" + units
    if budget["policy"] == "chaos":
        locked = "、".join(budget["protected"])
        if locked:
            yield "body", "停手条件    保留 " + locked + "。误删其中任何一条就停手。"
        yield (
            "body",
            (
                "洗错后    保留词缀都在且目标未齐，继续用同一种混沌石；目标任意顺序集齐即停。"
                f"首击误删保留词缀的概率 {amount(budget['first_stop'] * 100)}%。"
            ),
        )
        clicks = sum(budget["per_attempt"].values())
        yield "body", f"在手头这一件上，平均用 {amount(clicks)} 颗就会达标或触发停手。"
    else:
        for stage, names in budget["repairs"].items():
            tools = " + ".join(map(term, names))
            yield "body", f"第 {stage} 步未命中    用 {tools} 去掉新增错词缀，恢复后重试该步。"
        yield (
            "body",
            "其余结果偏离指定移除或命中条件时，先停手并核对实物。",
        )


def equipped_sections(item, plan, names, price_text=""):
    yield "heading", equipped_label(item)
    yield "body", f"物品等级 {item.get('itemLevel') or '未知'}"
    search = plan.get("search")
    if search is not None and plan.get("reason"):
        yield "body", f"身上的{term(item['baseName'])}{plan['reason']}，另选同部位底材制作。"
    elif plan.get("reason"):
        yield "title", "制作另一件同基底装备"
        yield (
            "body",
            f"开工底子　{term(item['baseName'])}，物品等级 {item['itemLevel']}，可制作的白装。"
            f"另做一件的原因是{plan['reason']}。",
        )
        yield "body", "达成目标后，把候选装放入 PoB2 比较整件 DPS、抗性与生存，再决定是否换装。"
    elif "caps" in plan and search is None:
        p, s = plan["caps"]
        rarity = {"NORMAL": "白装", "MAGIC": "蓝装", "RARE": "黄装"}.get(
            item["rarity"], item["rarity"]
        )
        yield (
            "body",
            f"开工底子　身上的{term(item['baseName'])}，物品等级 {item['itemLevel']}，{rarity}。"
            f"前缀 {plan['prefix']}/{p}，后缀 {plan['suffix']}/{s}。",
        )
    for m in item.get("mods") or []:
        if m["kind"] == "explicit":
            yield "body", ("破裂 · " if m.get("fractured") else "") + _affix(m["text"])
    if dirs := plan["directions"]:
        metric = "首领输出" if plan["metric"] == "FullDPS" else "首领有效生命"
        yield "title", f"PoB2 针对当前 BD 的词缀优先级 · {metric}"
        yield "body", " → ".join((names.get(d) or _affix(d)) for d in dirs)
    if plan.get("note"):
        yield "body", plan["note"]
        return
    metric_key = "full_dps_delta" if plan["metric"] == "FullDPS" else "total_ehp_delta"
    tiers = ("简单", "中等", "复杂")
    if search is not None:
        yield (
            "body",
            (
                f"按当前物等筛过同类底材 {search['bases']} 种，"
                f"对入围底材完成 {search['combinations']} 个底子与目标词组合的换装试算。"
            ),
        )
    routes = list(zip(tiers, plan["plans"], strict=True))
    if alt := plan.get("alternative"):
        routes.insert(alt["level"], ("提高成品收益", alt))
    tested = [(tier, row["diff"]) for tier, row in routes if row.get("diff")]
    if tested:
        best, change = max(tested, key=lambda t: t[1][metric_key])
        yield (
            "title",
            (
                f"已试算路线中，「{best}」的目标指标提升最大"
                if change[metric_key] > 0
                else "建议保留身上这件，已试算的成品未提高目标指标"
            ),
        )
    if search is not None:
        if slower := search.get("slower_boots"):
            yield (
                "body",
                (
                    f"有一组鞋子试装后有效生命 {slower['total_ehp_delta']:+,.0f}，"
                    f"移动速度却下降 {abs(slower['movement_speed_delta']):g} 个百分点，已排除。"
                ),
            )
        if risk := search.get("risk"):
            label = "DPS" if metric_key == "full_dps_delta" else "有效生命"
            yield (
                "body",
                (
                    f"直接洗身上这件虽可能提升 {label} {risk['gain']:+,.0f}，"
                    f"这条路线的达标率仅 {risk['success']:.2%}，"
                    f"误删保留词的风险达 {risk['loss']:.2%}，建议跳过。"
                ),
            )
        if not tested:
            yield "title", "保留现装"
            yield (
                "body",
                "已核算的路线没有同时通过换装收益和制作风险筛选。"
                "工坊同时检查 DPS、有效生命、穿戴需求、精魂与鞋子的移动速度。",
            )
            return
        yield (
            "body",
            (
                "PoB2 用目标阶级的区间起点试装，替代底材按零品质、空符文槽计算。"
                "固定词采用开工指定值，未特别指定时取区间起点。升阶时顺带出的词不计收益。"
            ),
        )
        yield "body", "每檔優先保住已有目標詞，再比較做成一件平均需要幾個材料、幾件底材。"
    else:
        yield "body", "可按愿意投入的通货选择其中一档。"
    for title, row in routes:
        yield "title", title
        if search is not None and not row["steps"]:
            yield "body", "此档没有通过整件换装试算的制作方案，保留现装。"
            continue
        if row.get("base_name"):
            origin = "可制作的白装" if row["replacement"] else "身上这件"
            yield "body", f"开工底子　{term(row['base_name'])}，物等 {row['ilvl']}，{origin}。"
            if allowed := row.get("allowed_implicits"):
                metric = "DPS" if metric_key == "full_dps_delta" else "有效生命"
                gains = row["implicit_gains"]
                yield (
                    "body",
                    "挑底时核对固定词　"
                    + "；".join(
                        f"{_affix(stat)} → {metric} {gains[stat]:+,.0f}" for stat in allowed
                    ),
                )
            else:
                for implicit in row.get("required_implicits", []):
                    yield (
                        "body",
                        "挑底时核对固定词　" + "、".join(_affix(s) for s in implicit.splitlines()),
                    )
        if row["targets"]:
            yield "body", "目标    " + "；".join(row["targets"])
        if not row["steps"]:
            yield (
                "body",
                (
                    "建议停手。此档未找到保留指定词缀的可行步骤。"
                    if row["targets"]
                    else "建议停手。此档未找到能保留关键词缀并达成新目标的路线。"
                ),
            )
            continue
        if diff := row.get("diff"):
            required = row.get("required_implicits") or []
            if row.get("allowed_implicits") and required:
                yield (
                    "body",
                    "以下成品和半成品按固定词 " + "、".join(map(_affix, required)) + " 试算。",
                )
            yield (
                "body",
                (
                    f"成品试算    DPS {diff['full_dps_delta']:+,.0f}    "
                    f"有效生命 {diff['total_ehp_delta']:+,.0f}    "
                    f"物理单次承伤 {diff['phys_max_hit_delta']:+,.0f}    "
                    f"可用精魂 {diff['spirit_unreserved_delta']:+d}"
                ),
            )
            labels = {"fire": "火", "cold": "冰", "lightning": "电", "chaos": "混沌"}
            resist = [f"{labels[k]}抗 {v:+g}%" for k, v in diff["resist_deltas"].items() if v]
            if resist:
                yield "body", "    " + "    ".join(resist)
            for warning in diff.get("warnings", []):
                if warning.startswith("Insufficient Spirit"):
                    amount = warning.partition("= ")[2].rstrip(")")
                    yield "body", f"换装后可用精魂为 {amount}。收益按存档中已启用的技能试算。"
        else:
            yield "body", "这条路线尚无可核实的整件换装数值，请在 PoB2 试装后决定。"
        if row["keep"]:
            yield "body", "希望保留    " + "；".join(row["keep"])
        usage = row.get("fixed_order_usage") or row.get("budget") or {}
        if opening := row.get("opening_cost"):
            usage = {
                "units": Counter(opening["units"]) + Counter(opening["finish_units"]),
                "bases": opening["bases"],
            }
            yield "body", "下列平均值按開頭每次加入任一缺少目標、雜詞換底計算。"
        elif row.get("fixed_order_usage"):
            yield "body", "下列平均值按示例順序命中、可復原時重試計算。改走其他順序時用量會不同。"
        yield from _material_summary({**usage, "steps": row["steps"], "once": row.get("basket")})
        if opening := row.get("opening_cost"):
            end = "可接揭露的底材" if opening["before_bone"] else "目标成品"
            units = "、".join(f"{term(k)} × {n:.2f}" for k, n in opening["units"].items())
            yield (
                "body",
                (
                    f"若开头每颗只留新目标词，任意合法顺序都算，杂词就停，筛出一件{end}的概率为 "
                    f"{opening['chance']:.2%}。平均用合格白底 {opening['bases']:.2f} 件、"
                    f"{units}。"
                ),
            )
            if opening["before_bone"]:
                yield (
                    "body",
                    "已有对应黄底可直接跳到揭露，省去上面列出的筛底材料。",
                )
                units = "、".join(
                    f"{term(k)} × {n:.2f}" for k, n in opening["finish_units"].items()
                )
                yield "body", f"从合格黄底继续，若每次揭露落空均定向移除再试，平均另用　{units}。"
        if prepared := row.get("prepared"):
            if prepared.get("minimum") != prepared["mods"]:
                yield "body", "挑半成品的词阶门槛　" + "；".join(prepared["minimum"])
            yield (
                "body",
                (
                    f"也可以从物等 {row['ilvl']} 的{term(row['base_name'])}黄装接做。"
                    f"示例半成品有 {prepared['prefix']} 前缀、{prepared['suffix']} 后缀："
                    + "；".join(prepared["mods"])
                    + "。"
                ),
            )
            if partial := row.get("before_finish_diff"):
                yield (
                    "body",
                    (
                        "按所列半成品的词阶取区间起点，"
                        f"最后一步之前已是 DPS {partial['full_dps_delta']:+,.0f}、"
                        f"有效生命 {partial['total_ehp_delta']:+,.0f}。"
                    ),
                )
                if row.get("can_stop_before_finish"):
                    yield "body", "這件半成品已通過換裝試算，可以在這裡收手。"
        if row.get("checkpoints"):
            if diff and diff[metric_key] <= 0:
                yield "body", "这条示例成品没有提高当前角色的目标指标，为了换装建议在开工前收手。"
            yield (
                "body",
                f"命中 {row['stop_count']}/{len(row['targets'])} 條且保留詞仍在，可收手試裝。",
            )
        else:
            yield from _equipped_budget(row)
        yield from route_steps(row["steps"], row=row)


def _equipped_prompt(report):
    yield "body", "选择一件当前装备，查看制作方向与三档方案。"


CHARACTER_VIEWS = {
    "提升方案": _character_upgrades,
    "当前装备提升": _equipped_prompt,
    "装备与词缀": _character_equipment,
    "主力输出": _character_offence,
    "实战与承伤": _character_combat,
}


def _save_changes(before, after):
    yield "title", "本次保存的变化 · 同一存档的首领配置"
    metrics = (("完整 DPS", "full_dps"), ("综合 DPS", "combined_dps"), ("总 DPS", "total_dps"))
    damage = next((m for m in metrics if before.get(m[1]) or after.get(m[1])), metrics[-1])
    for label, key in (
        damage,
        ("有效生命", "total_ehp"),
        ("生命", "life"),
        ("能量護盾", "energy_shield"),
        ("物理单次承伤", "phys_max_hit"),
        ("可用精魂", "spirit_unreserved"),
    ):
        a, b = before.get(key), after.get(key)
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (a, b)):
            continue
        if a == b and key not in (damage[1], "total_ehp"):
            continue
        change = f"{b - a:+,.2f}".rstrip("0").rstrip(".") if a != b else "持平"
        if a > 0 and a != b:
            change += f"，{(b - a) / a:+.2%}"
        yield "body", f"{label}    {_number(a)} → {_number(b)}    （{change}）"


def _character_sections(report):
    from datetime import datetime

    audit = report.get("audit") or {}
    raw = audit.get("raw_stats", {})
    identity = raw or report.get("identity", {})
    role = identity.get("ascendancy_name") or identity.get("class_name")
    yield "heading", f"{report['name']}   ·   等級 {display(identity.get('level'))}   {term(role)}"
    if report.get("modified"):
        saved_at = datetime.fromisoformat(report["modified"]).strftime("%Y-%m-%d %H:%M")
        yield "body", f"存檔時間  {saved_at}"
    if raw.get("main_skill"):
        yield "body", f"计算所选主技能    {term(raw['main_skill'])}"
    if report.get("previous_stats") and audit:
        yield from _save_changes(report["previous_stats"], audit["sustainable_pinnacle_stats"])

    saved = report.get("saved", {})
    if report.get("engine_patch", "").startswith("1.0 預覽"):
        yield (
            "body",
            "1.0 預覽已套用閃電箭矢攻速、冰霜射擊碎片、暴擊弱點與凋零。其餘規則及天賦沿用 0.5.5。",
        )
        if not raw:
            yield "error", report.get("calculation_error") or "1.0 預覽重算失敗。"
            return
        saved = {}
    yield "title", "PoB2 存档面板" if saved else f"工坊重算面板 · {report['engine_patch']}"

    def stat(saved_key, engine_key):
        value = saved.get(saved_key) if saved else raw.get(engine_key)
        return float(value) if value is not None else None

    def number(value, unit=""):
        if value == float("inf"):
            return "∞"
        return f"{value:,.2f}".rstrip("0").rstrip(".") + unit if value is not None else "—"

    metrics = (
        ("完整 DPS", "FullDPS", "full_dps"),
        ("综合 DPS", "CombinedDPS", "combined_dps"),
        ("总 DPS", "TotalDPS", "total_dps"),
    )
    chosen = next((m for m in metrics if (stat(*m[1:]) or 0) > 0), metrics[-1])
    ehp = number(stat("TotalEHP", "total_ehp"))
    yield "body", f"{chosen[0]}    {number(stat(*chosen[1:]))}      有效生命    {ehp}"
    for fields, suffix in (
        (
            (
                ("生命", "Life", "life"),
                ("能量護盾", "EnergyShield", "energy_shield"),
                ("魔力", "Mana", "mana"),
                ("可用精魂", "SpiritUnreserved", "spirit_unreserved"),
            ),
            "",
        ),
        (
            (
                ("火焰抗性", "FireResist", "fire_resist"),
                ("冰冷抗性", "ColdResist", "cold_resist"),
                ("閃電抗性", "LightningResist", "lightning_resist"),
                ("混沌抗性", "ChaosResist", "chaos_resist"),
            ),
            "%",
        ),
    ):
        yield (
            "body",
            "      ".join(f"{label}  {number(stat(sk, ek), suffix)}" for label, sk, ek in fields),
        )

    if not audit:
        yield "error", "首领情境计算未完成"
        yield "body", report.get("calculation_error") or "PoB2 引擎未返回结果。"
        return
    boss = audit["sustainable_pinnacle_stats"]
    yield "title", f"首领情境估算 · 工坊 PoB2 {report['engine_patch']}"
    yield "body", "对照存档配置 → 可持续首领配置"
    measure, _, key = next((m for m in metrics if (raw.get(m[2]) or 0) > 0), metrics[-1])
    for label, k in ((measure, key), ("有效生命", "total_ehp")):
        yield "body", f"{label}    {number(raw.get(k))} → {number(boss.get(k))}"
    flags = audit["stripped_flags"]
    if flags:
        condition_labels = {
            "does enemy have open weakness": "敵人帶有開放弱點",
            "is the enemy blinded": "敵人受到致盲",
            "# of wind dancer stacks": "風魔舞者層數",
            "have you crit recently": "你近期造成暴擊",
        }
        reasons = (str(f.get("reason") or f["flag"]).strip() for f in flags)
        yield (
            "body",
            "移除的條件    "
            + "、".join(
                condition_labels.get(reason.rstrip("?:").casefold(), reason) for reason in reasons
            ),
        )
    yield "title", "生存与资源"
    yield (
        "body",
        "单次承伤上限    "
        + "    ".join(
            f"{label} {number(boss.get(key))}"
            if key != "chaos_max_hit" or not boss.get("chaos_immune")
            else "混沌 免疫"
            for label, key in (
                ("物理", "phys_max_hit"),
                ("火焰", "fire_max_hit"),
                ("冰冷", "cold_max_hit"),
                ("閃電", "lightning_max_hit"),
                ("混沌", "chaos_max_hit"),
            )
        ),
    )
    risks = {
        "low_pinnacle_phys_max_hit": "物理单次承伤上限偏低",
        "negative_spirit_reservation": "精魂保留量超过总量",
        "mana_sustain_deficit": "持续施放时魔力回复不足",
        "unpayable_mana_cost": "可用魔力不足以施放主技能",
        "unmet_attribute_requirements": "角色能力值低于装备或技能需求",
        "bleed_poison_es_bypass": "流血或中毒可能耗尽生命",
        "chaos_2x_es_vulnerability": "混沌伤害威胁能量護盾",
        "low_chaos_mitigation": "混沌伤害减免偏低",
        "passive_block_overcap": "格擋率超过上限",
        "uncapped_fire_resist": "火焰抗性未达上限",
        "uncapped_cold_resist": "冰冷抗性未达上限",
        "uncapped_lightning_resist": "閃電抗性未达上限",
    }
    severity = {"critical": "严重", "high": "高", "medium": "中", "info": "提示"}
    for risk in audit["hc_rip_risks"]:
        level = severity.get(risk["severity"], risk["severity"])
        kind = risk["risk_id"]
        detail = risks.get(kind, risk["title"])
        metric = risk.get("metric_value")
        target = risk.get("threshold_value")
        if kind == "negative_spirit_reservation" and metric is not None:
            detail += f"，缺少 {number(abs(metric))} 点精魂。检查已开启的持续技能。"
        elif kind == "mana_sustain_deficit":
            detail += f"，每秒回复 {number(metric)}，持续施放每秒消耗 {number(target)}。"
        elif kind == "low_pinnacle_phys_max_hit":
            detail += f"，可承受 {number(metric)}，引擎的首领重击参考值为 {number(target)}。"
        yield "body", f"〔{level}〕 {detail}"
    if not audit["hc_rip_risks"]:
        yield "body", "本次检查未标出风险。"


def _click(names, sequential=False):
    if sequential or any(not n.startswith("Omen of ") for n in names[1:]):
        return "先使用" + "，再使用".join(map(tw_name, names))
    currency, *omens = names
    if omens:
        return "先啟用" + "、".join(map(tw_name, omens)) + "，再使用" + tw_name(currency)
    return "使用" + tw_name(currency)


def _operation(step, detail):
    currency = step["currencies"][0]
    kind = detail.get("kind")
    click = _click(step["currencies"], step.get("sequential", False))
    if step.get("sequential"):
        return "做替換用的詞", click + "。第一下新增一條可被替換的詞，再用第二份材料換成目標詞。"
    if "Transmutation" in currency:
        return "篩第一條詞", click + "，將白底升為魔法，檢查新增的第一條詞。"
    if "Augmentation" in currency:
        return "補第二條藍詞", click + "，在這件魔法裝備的空位補一條詞。"
    if "Regal" in currency:
        return "升稀有、補詞", click + "升為稀有，保留現有詞綴並新增一條。"
    if kind == "bone" or any(k in currency for k in ("Clavicle", "Rib", "Jawbone", "Collarbone")):
        reveal = "加上未揭示詞，到靈魂之井查看選項，選到所需詞綴再確認。"
        if "Omen of Abyssal Echoes" in step["currencies"]:
            click = _click([n for n in step["currencies"] if n != "Omen of Abyssal Echoes"])
            reveal = (
                "加上未揭示詞，到靈魂之井揭示前啟用"
                + tw_name("Omen of Abyssal Echoes")
                + "。第一組沒有目標，再重投一次選項。"
            )
        return "揭示褻瀆詞", click + reveal
    if "Exalted" in currency:
        return "補空詞位", click + "，在稀有裝備的空位新增詞綴。"
    if "Chaos Orb" in currency:
        return "洗掉待換詞", click + "，移除一條可洗詞綴，再擲出一條新詞。"
    if "Annulment" in currency:
        return "騰出詞位", click + "，核對被移除的是哪一條，再決定是否補詞。"
    if kind in ("alloy", "perfect_or_corrupted_essence"):
        return "替換詞綴", click + "。先看可被替換的詞，合金或精髓可能頂掉想保留的詞。"
    if kind == "essence":
        return "精髓升稀有", click + "將藍裝升為稀有，核對新增詞綴。"
    return "製作目標詞", click + "。"


def _policy_branches(detail):
    repairs = {}
    for branch in detail.get("branches", []):
        if "hits" in branch:
            yield (
                "若改出「" + "、".join(branch["hits"]) + "」，接著" + _click(branch["next"]) + "。"
            )
            continue
        key = (tuple(branch["repair"]), tuple(branch["lost"]), branch["chaos"])
        repairs.setdefault(key, set()).add(branch["side"])
    for (names, lost, chaos), sides in repairs.items():
        side = "詞" if len(sides) == 2 else "前綴" if "prefix" in sides else "後綴"
        condition = "，同時失去「" + "、".join(lost) + "」" if lost else ""
        action = _click(names)
        if chaos:
            yield f"若新增雜{side}{condition}，只剩這一條可洗時，{action}重洗到命中。"
        else:
            yield f"若新增雜{side}{condition}，{action}移除。每點一次核對實物，誤刪好詞便重算。"


RECIPE_RARITY = {"normal": "普通", "magic": "魔法", "rare": "稀有"}


def _recipe_operations(step, detail):
    title, operation = _operation(step, detail)
    operations = [operation]
    if cleanup := step.get("cleanup"):
        side = "前綴" if cleanup["side"] == "prefix" else "後綴"
        action = _click(cleanup["currencies"])
        end = "重洗至命中目標。" if cleanup["chaos"] else "直到該條雜詞被移除，每次核對留下的詞。"
        operations.append(f"本列按新增雜{side}接做。{action}{end}")
    if removed := step.get("removed"):
        operations.append(f"這一步要移除「{removed}」。")
    if "Omen of Whittling" in step["currencies"]:
        operations.append("切削按詞綴需求等級挑選。最低等級若並列，先核對每條候選是否都能接受。")
    if step.get("loss"):
        operations.append(f"這次操作誤刪已達標或保留詞的機率 {step['loss']:.2%}。")
    return title, operations


def _recipe_conditions(step, detail, gate):
    if gate:
        return [text for _, text in _gate_conditions(gate)]
    elif detail.get("new"):
        threshold = (
            "」或同組更高階。"
            if any(
                label.startswith("T") and not label.startswith("T1 ·") for label in detail["new"]
            )
            else "」。"
        )
        return ["命中「" + "、".join(detail["new"]) + threshold]
    elif (removed := step.get("removed")) and not step.get("added") and not step.get("example"):
        return [f"確認「{removed}」已消失，其他要留的詞仍在。"]
    return [step.get("goal") or step.get("example") or "核對剩餘詞位。"]


def _recipe_branches(row, i, step, detail, gate):
    checks = []
    for opening in detail.get("openings", []):
        if following := opening["next"]:
            keep = "、".join(following["accept"])
            instruction = f"留「{keep}」" if keep else "核對剩餘詞位"
            checks.append(
                f"若這一步改出「{opening['hit']}」，{_click(following['currencies'])}，{instruction}。"
            )
    checks.extend(_policy_branches(detail))
    for side, repair in detail.get("safe_removals", {}).items():
        which = "前綴" if side == "prefix" else "後綴"
        if detail["before"] == detail["after"]:
            next_click = "回到本步重試。"
        else:
            next_click = "移除後仍是稀有，填回現有詞重新規劃補詞。"
        checks.append(
            f"若只新增一條雜{which}，想保住這件可{_click(repair['currencies'])}移除它。{next_click}"
        )
    for side, targets in detail.get("blocked", {}).items():
        which = "前綴" if side == "prefix" else "後綴"
        goals = "、".join(targets)
        checks.append(
            f"若出雜{which}，留給「{goals}」的詞位便不夠。先停手，定向移除也可能碰到同側已有詞。"
        )
    repairs = (row.get("budget") or {}).get("repairs", {})
    if gate:
        checks.extend(text for _, text in _checkpoint_notes(row, i, gate))
    elif tools := repairs.get(str(i), repairs.get(i)):
        checks.append("若只新增一條錯詞，" + _click(tools) + "。恢復本步開頭的詞位後重試。")
    elif not any(b.get("repair") for b in detail.get("branches", [])) and (
        step.get("chance") != 1 or step.get("loss")
    ):
        if detail.get("kind") == "bone" and detail.get("clean_bone"):
            checks.append(
                "沒有目標可以收手。若只新增一條錯的褻瀆詞，確認它後，"
                + _click(["Orb of Annulment", "Omen of Light"])
                + "移除，再從本步重新揭示。"
            )
            if (p := step.get("chance")) and detail.get("new"):
                checks.append(
                    f"若每次都清除錯詞再試，從這一步起平均揭示 {1 / p:.2f} 次，"
                    f"另用 {(1 - p) / p:.2f} 套移除材料。"
                )
        elif detail.get("before") == "normal" and i == 1:
            checks.append("未出可留的目標詞就放棄這件，換相同白底重新起手。")
        elif (row.get("budget") or {}).get("policy") == "chaos":
            checks.append("保留詞都在才繼續洗。誤刪保留詞就停手。")
        elif not detail.get("safe_removals") and not detail.get("blocked"):
            checks.append(
                "若詞階不足、洗掉好詞或占錯詞位，先停手。將實物詞綴填回初始欄，重算再投入。"
            )
    return checks


def route_steps(steps, *, row=None):
    if not steps:
        return
    row = row or {}
    first = steps[0].get("guide", {})
    if not first and row.get("base") and row.get("rarity") in RECIPE_RARITY:
        first = {
            "base": row["base"],
            "ilvl": row["ilvl"],
            "before": row["rarity"],
            "start_mods": row.get("initial", []),
        }
    if first:
        mods = first["start_mods"]
        base = tw_name(first["base"])
        operation = (
            f"準備一件物品等級 {first['ilvl']} 的{RECIPE_RARITY[first['before']]}「{base}」。"
        )
        if row.get("replacement") is False:
            operation = (
                f"用身上這件物等 {first['ilvl']} 的{RECIPE_RARITY[first['before']]}「{base}」開工。"
            )
        checks = []
        if mods:
            checks.append("起始顯式詞應為「" + "、".join(mods) + "」。")
        else:
            checks.append("顯式詞應為 0 條，基底自帶的固定詞另計。")
        if row.get("required_implicits"):
            checks.append("固定詞須符合上方所列的試裝條件。")
        yield "recipe_step", "準備底材"
        yield "recipe_base", operation
        yield "recipe_check", "\n".join(checks)
    for i, step in enumerate(steps, 1):
        detail = step.get("guide", {})
        gate = row["checkpoints"][i - 1] if row.get("checkpoints") else None
        last = i == len(steps)
        optional = last and (len(steps) > 1 or first.get("start_mods"))
        title, operations = _recipe_operations(step, detail)
        chance = gate["chance"] if gate else step.get("chance")
        probability = "機率未知"
        if chance is not None:
            label = "過線率" if gate else "補救分支機率" if step.get("cleanup") else "結果機率"
            value = f"{chance:.2%}" if gate else f"{chance:.3%}"
            probability = f"{label} {value[:-1].rstrip('0').rstrip('.')}%"
        yield "recipe_step", f"{i:02d}　{title}\t{probability}"
        if optional:
            yield "recipe_stop", "目前數值已夠用就收手。要追最後一條才繼續。"
        yield "recipe_action", "\n".join(operations)
        if keep := detail.get("keep"):
            yield "recipe_keep", "、".join(keep)
        conditions = _recipe_conditions(step, detail, gate)
        if conditions:
            yield "recipe_pass", "\n".join(conditions)
        if detail:
            p, s = detail["counts"]
            pc, sc = detail["caps"]
            yield (
                "recipe_state",
                (
                    f"{RECIPE_RARITY[detail['after']]}   前綴 {p}/{pc}   後綴 {s}/{sc}"
                    f"   目標 {detail['matched']}/{detail['total']}"
                ),
            )
        branches = [text for _, text in _gate_alternatives(gate)] if gate else []
        branches.extend(_recipe_branches(row, i, step, detail, gate))
        if not gate and last:
            branches.extend(
                text for _, text in finish_lines(detail.get("finish", row.get("finish", [])))
            )
        if branches:
            yield "recipe_branch", "\n".join(branches)
        if chance is None:
            yield "recipe_note", "這個結果的權重未公布，無法估算重試次數。"
        if not gate and (sample := step.get("example")) and sample != step.get("goal"):
            yield "recipe_sample", sample
        if last:
            yield "recipe_done", "指定目標都達標就收手。"


def _unit_count(value):
    return f"{value:.3g}" if 0 < value < 0.01 else _number(value)


def _material_list(units):
    return "、".join(f"{tw_name(k)} × {_unit_count(v)}" for k, v in units.items())


def _material_summary(plan):
    once = plan.get("once")
    if once is None:
        once = Counter(n for step in plan["steps"] for n in step["currencies"])
    units = plan.get("units")
    names = list(dict.fromkeys([*once, *(units or {})]))
    if units is None:
        yield "title", f"示例用料 · {len(names)} 種"
        yield "body", "按所列步驟走通一次　" + _material_list(once)
        yield "body", plan.get("unavailable") or "這份路線沒有完整的重試用量，無法估算平均值。"
        return
    yield "title", f"通貨與預兆用量 · {len(names)} 種"
    yield "body", "一次為示例走通的用量，平均做成一件計入失敗與補救。"
    yield "material_head", "材料\t一次\t平均"
    for name in names:
        yield (
            "material_row",
            f"{tw_name(name)}\t{once.get(name, 0)}\t{_unit_count(units.get(name, 0))}",
        )
    if plan.get("bases"):
        yield "body", f"另計白底，平均 {_unit_count(plan['bases'])} 件（含起手那件）。"
    elif plan.get("replacements"):
        yield "body", f"另需相同起點的底材，平均 {_unit_count(plan['replacements'])} 件。"


def craft_sections(data):
    rarity = {"normal": "普通", "magic": "魔法", "rare": "稀有"}[data["rarity"]]
    yield "heading", f"{data['base']}  ·  物品等級 {data['ilvl']}  ·  {rarity}"
    targets = data["targets"]
    if "weight_patch" in data:
        yield "body", f"一般詞綴抽取權重沿用 {data['weight_patch']}。"
    if fracture := data.get("fracture"):
        yield "title", "1.0 預覽 · 破裂石"
        count = len(fracture["candidates"])
        if fracture["already_fractured"]:
            yield "body", "物品已有破裂詞綴，無法再使用破裂石。"
        elif not fracture["usable"]:
            yield "body", f"需要稀有物品且至少有 4 條可破裂詞綴。目前有 {count} 條。"
        else:
            if fracture["chance"] is not None:
                yield (
                    "body",
                    f"鎖定任一指定目標  {fracture['hits']}/{count}  ·  {fracture['chance']:.2%}",
                )
            yield "body", f"每條可破裂詞綴的機率  1/{count}  ·  {1 / count:.2%}"
            for candidate in fracture["candidates"]:
                yield "body", f"　{candidate}"
    if not targets and "fracture" in data:
        return
    yield "body", f"初始装备已满足 {data['matched']} / {len(targets)} 项指定目标。"
    if data["matched"] == len(targets):
        yield "title", "所需材料 · 0 種"
        yield "body", "目前裝備已滿足全部指定目標。"
        return
    if "odds" in data:
        yield "title", "下一次操作的命中率與材料"
        for action in data["odds"]:
            once = action.get("once") or Counter(action["action_label"].split(" + "))
            yield "body", f"{action['hit_probability']:.3%}　每次使用　{_material_list(once)}"
        for name in data.get("unknown_odds", ()):
            yield "body", f"{tw_name(name)} × 1　可產生目標，分支權重未公布。"
        if not data["odds"] and not data.get("unknown_odds"):
            yield "body", "當前狀態沒有可直接命中目標的操作。"
    elif data["complete"]:
        for plan in data.get("routes") or [data]:
            method = plan.get("method")
            if method == "screen":
                yield "heading", "篩選白底"
                yield (
                    "body",
                    "平均用量按下列固定通貨順序計算。每次加詞可命中任一缺少目標，出雜詞換底。",
                )
                if plan.get("reveal"):
                    yield "body", "揭示落空時會計入定向移除後重試的材料。"
                yield "body", "提前收手或改走其他分支時，用量會不同。"
            elif method == "same_item":
                yield "heading", "保留同一件底材製作"
                yield "body", "平均用量包含洗錯、移除及重新補回詞綴。"
            elif method == "staged":
                yield "heading", "按步驟製作"
                yield "body", "按所列命中順序及可復原的重試計算，其餘結果換同起點底材。"
            yield from _material_summary(plan)
            yield from route_steps(plan["steps"], row={**data, **plan, "budget": plan})
    else:
        yield "title", "当前条件下未找到能满足全部目标的路线。"
    yield "title", "目标核对"
    for goal in targets:
        yield "body", ("已满足  " if goal in data["satisfied"] else "待制作  ") + goal
    if data.get("effects"):
        yield "title", "本次涉及的通货与预兆"
        for name, effect in data["effects"].items():
            yield "body", f"{tw_name(name)}　·　{effect}"

    if data.get("estimated_weights"):
        yield "body", "此基底部分词缀缺少实测权重，相关概率采用等权估算。"
    if data.get("site_data"):
        yield "craft_link", "查看此基底的編年史詞綴資料  ↗"
        if data.get("mechanics_version"):
            yield "body", "互斥组数据  ·  RePoE " + data["mechanics_version"]
    else:
        yield "body", "此基底当前使用本地版本资料。"


def initial_upgrade_sections(data):
    metric = "每秒傷害" if data["objective"] == "dps" else "有效生命"
    yield "heading", f"裝備更新 · {metric}優先"
    yield "body", f"{_slot_name(data['slot'])}　已比較 {data['compared']} 件可製作的候選成品"
    yield "body", ("詞綴採階級中間值，品質為零、符文插槽為空。僅比較可製作路線的成功分支。")
    for key, label in (("dps", "每秒傷害"), ("ehp", "有效生命")):
        before, after = data["before"][key], data["after"][key]
        gain = after - before
        change = f"{gain:+,.2f}" + (f"，{gain / before:+.1%}" if before else "")
        yield "body", f"{label}　{_number(before)} → {_number(after)}（{change}）"
    if worn := data.get("worn"):
        values = f"每秒傷害 {_number(worn['dps'])}　有效生命 {_number(worn['ehp'])}"
        yield "body", f"身上原裝備　{values}"
    if note := data.get("note"):
        yield "body", note
    yield "title", "初始詞綴"
    yield from (("body", label) for label in data["initial"])
    if not data["steps"]:
        return
    yield "title", "建議目標詞綴"
    yield from (("body", label) for label in data["targets"])
    yield from _material_summary({**data["budget"], "steps": data["steps"]})
    yield "title", "製作步驟"
    yield from route_steps(data["steps"], row=data)


def sections(command, data, view=None):
    """Yield tagged text chunks for the native read-only result viewer."""
    if command in ("craft plan", "craft odds") and data.get("initial_upgrade"):
        yield from initial_upgrade_sections(data)
        return
    if command in ("craft plan", "craft odds") and "matched" in data:
        yield from craft_sections(data)
        return
    if command == "wiki search":
        yield "heading", f"「{data['query']}」的搜索结果 · {data['count']} 条"
        for row in data["results"]:
            kind = KINDS.get(row["kind"], row["kind"])
            yield "title", f"{term(row['title'])}   ·   {kind}"
            meta = row.get("metadata") or {}
            if row["kind"] == "base_item" and meta.get("drop_level") is not None:
                yield (
                    "body",
                    f"{class_label(row['category'])}    ·    掉落等級 {meta['drop_level']}",
                )
            elif row["kind"] == "unique" and meta.get("base_type"):
                yield "body", f"物品基底    {term(meta['base_type'])}"
            elif row["kind"] == "keyword":
                yield "body", keyword_text(row["id"], row["summary"])
            elif row["kind"] == "gem" and meta.get("gem_kind") in ("active", "support"):
                gem_kind = "技能寶石" if meta["gem_kind"] == "active" else "輔助寶石"
                tier = meta.get("support_tier")
                yield "body", f"{gem_kind}    ·    階級 {tier}" if tier else gem_kind
            else:
                yield "body", row["summary"]
        if not data["results"]:
            yield "body", "没有匹配记录。可尝试英文名或缩短关键词。"
        return
    if command == "craft odds":
        yield "heading", f"{term(data['base_type'])}   ·   物品等級 {data['ilvl']}"
        yield "body", f"价格来源  {data['price_source']}"
        for row in data["evaluations"]:
            yield "title", term(row["action_label"])
            yield (
                "body",
                (
                    f"命中率  {row['hit_probability']:.3%}     "
                    f"单次成本  {display(row['step_cost_exalted'])} Ex     "
                    f"期望成本  {display(row['expected_cost_to_hit_exalted'])} Ex"
                ),
            )
        return
    if command == "craft plan":
        yield (
            "heading",
            f"{term(data['base_type'])}   ·   期望成本 {display(data['expected_cost_exalted'])} Ex",
        )
        yield "body", "目标  " + "、".join(data["target_descriptions"])
        for k in ("p50", "p80", "p95"):
            yield "body", f"{k.upper()} 成本    {display(data[k + '_cost_exalted'])} Ex"
        for step in data["policy_steps"]:
            yield "title", f"{step['step_index']}.  {term(step['recommended_action'])}"
            when = step["when_state"].replace(data["base_type"], tw_name(data["base_type"]))
            yield (
                "body",
                f"{when}    ·    单次 {display(step['step_cost_exalted'])} Ex",
            )
        return
    if command == "trade parse":
        name = data["name"]
        if name and data.get("rarity") == "unique":
            name = term(name)
        yield "heading", " · ".join(filter(None, (name, term(data["base_type"]))))
        yield from _fields(
            {key: data.get(key) for key in ("item_class", "item_level", "total_dps")}
        )
        yield "title", "物品詞綴"
        for mod in data["mods"]:
            yield "body", _affix(mod["raw_text"])
        return
    if command == "trade check":
        dist = data["distribution"]
        yield "heading", f"参考估值    {display(data['estimated_exalted'])} Ex"
        yield "body", f"{data['league']}   ·   匹配 {data['total_matches']} 条"
        yield "title", "一口价"
        yield (
            "body",
            (
                f"样本 {dist['count_securable']} 条    "
                f"中位数 {display(dist['securable_median_exalted'])} Ex"
            ),
        )
        yield "title", "全部报价"
        yield (
            "body",
            (
                f"密语样本 {dist['count_whisper']} 条    "
                f"去重中位数 {display(dist['median_exalted'])} Ex"
            ),
        )
        for warning in data["fixer_warnings"]:
            yield "body", warning
        if (data.get("trade_url") or "").startswith("https://www.pathofexile.com/trade2/"):
            yield "trade_link", "在官方交易站查看匹配结果  ↗"
        return
    if command == "pob audit":
        if "saved" in data:
            yield from CHARACTER_VIEWS.get(view, _character_sections)(data)
            return
        before, after = data["raw_stats"], data["sustainable_pinnacle_stats"]
        key = "total_dps" if before["full_dps"] <= 0 < before["total_dps"] else "full_dps"
        yield "heading", "原始配置 → 可持续首领配置"
        for stat in (key, "total_ehp"):
            yield "body", f"{LABELS[stat]}    {display(before[stat])} → {display(after[stat])}"
        for flag in data["stripped_flags"]:
            yield "title", flag["flag"]
            yield "body", flag["reason"]
        for note in data["warnings"] + data["bottlenecks"]:
            yield "body", note
        return
    if command == "ninja search":
        yield "heading", f"匹配 {data['matched_builds']} 个构筑 · 显示 {data['returned_builds']} 个"
        yield "body", f"索引时间  {display(data.get('index_updated_at'))}"
        for row in data["builds"]:
            yield (
                "title",
                f"{row['character']}   ·   {term(row.get('ascendancy_name') or row['class_name'])}",
            )
            yield (
                "body",
                (
                    f"主技能  {term(row.get('main_skill'))}     "
                    f"有效 DPS  {display(row['effective_dps'])}     "
                    f"有效生命  {display(row.get('total_ehp'))}"
                ),
            )
        return
    if command in ("pob load", "pob stats"):
        if "tree" in data and "skills" in data:
            yield from _slot_sections(data, view)
            return
        yield (
            "heading",
            f"等級 {data['level']}   {term(data.get('ascendancy_name') or data['class_name'])}",
        )
        for key in (
            "main_skill",
            "slot",
            "full_dps",
            "total_dps",
            "total_ehp",
            "life",
            "energy_shield",
            "mana",
        ):
            value = term(data.get(key)) if key == "main_skill" else display(data.get(key))
            yield "body", f"{LABELS[key]}    {value}"
        return
    if command == "filter generate":
        data = {
            key: data.get(key) for key in ("filter_name", "filter_path", "strictness", "validation")
        }
    yield from _fields(data, game_names=command.startswith(("wiki ", "econ ", "pob ")))


def _fields(data, depth=0, game_names=False):
    for key, value in data.items():
        if value is None or value == [] or value == {}:
            continue
        label = LABELS.get(key, key.replace("_", " "))
        if isinstance(value, (dict, list)):
            yield "title", label
            records = value if isinstance(value, list) else [value]
            for record in records[:12]:
                if isinstance(record, dict) and depth < 1:
                    yield from _fields(record, depth + 1, game_names)
                elif isinstance(record, dict):
                    summary = next(
                        (
                            record[k]
                            for k in ("raw_text", "name", "title", "summary", "message", "id")
                            if record.get(k)
                        ),
                        None,
                    )
                    if game_names and record.get("name") and summary == record["name"]:
                        summary = term(summary)
                    yield "body", str(summary or "详见原始 JSON")
                else:
                    yield (
                        "body",
                        term(record) if game_names and key in NAME_FIELDS else display(record),
                    )
            if len(records) > 12:
                yield "body", f"另有 {len(records) - 12} 项，可在原始 JSON 中查看。"
        else:
            if key == "item_class" and isinstance(value, str):
                text = class_label(value)
            elif key == "definition" and "id" in data and "term" in data:
                text = keyword_text(data["id"], value)
            else:
                text = term(value) if game_names and key in NAME_FIELDS else display(value)
            yield "body", f"{label}    {text}"
