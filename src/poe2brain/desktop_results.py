# SPDX-License-Identifier: GPL-3.0-only
"""Readable result sections; the UI also exposes the engine's complete JSON."""

import math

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


def _equipped_budget(row, new_base, price_text, league):
    budget = row.get("budget") or {}
    if not budget or "unavailable" in budget:
        yield "body", budget.get("unavailable", "此路线的失败重试预算尚未计算。")
        return

    def amount(value):
        return f"{value:.3g}" if 0 < value < 0.01 else _number(value)

    success = budget["success"]
    yield (
        "body",
        (
            f"单件做到目标的概率 {amount(success * 100)}%    "
            f"做到一件平均需要 {amount(1 / success)} 件同起点装备"
        ),
    )
    units = "、".join(f"{term(k)} × {amount(n)}" for k, n in budget["units"].items())
    yield "body", "做到一件的平均通货用量（含失敗重試）    " + units
    count = budget["replacements"] + int(new_base)
    if "expected_chaos" not in budget:
        yield "body", f"另需同起點底材（平均）    {amount(count)} 件"
    else:
        total = budget["expected_chaos"]
        if total is not None:
            yield "body", f"{league} · 平均通货费 {amount(total)} 混沌石等值"
            if count:
                try:
                    price = float(price_text)
                    valid = (
                        price >= 0 and math.isfinite(price) and math.isfinite(total + count * price)
                    )
                except (ValueError, TypeError):
                    valid = False
                if valid:
                    yield "body", f"含补件的平均总花费    {amount(total + count * price)} 混沌石"
                else:
                    yield (
                        "body",
                        (
                            f"总预算另加 {amount(count)} × 同起点装备单价。"
                            "上方可填每件的混沌石价格。"
                            if not price_text
                            else "补件单价请输入大于或等于零的有限数值。"
                        ),
                    )
        elif budget["missing_quotes"]:
            yield (
                "body",
                "缺少报价，暂无法折算总价：" + "、".join(map(term, budget["missing_quotes"])),
            )
        elif budget.get("expected_ex") is not None:
            yield "body", f"平均通货费 {amount(budget['expected_ex'])} 崇高石，混沌石汇率暂缺。"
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
            ("其余偏离所列移除或命中条件的结果，停止并换同起点装备重做。平均用量已包含重試。"),
        )


def equipped_sections(item, plan, names, price_text=""):
    yield "heading", equipped_label(item)
    yield "body", f"物品等级 {item.get('itemLevel') or '未知'}"
    if plan.get("reason"):
        yield "title", "制作另一件同基底装备"
        yield "body", f"{plan['reason']}。以下从同物等的普通白底开始，保留身上的装备。"
        yield "body", "达成目标后，把候选装放入 PoB2 比较整件 DPS、抗性与生存，再决定是否换装。"
    elif "caps" in plan:
        p, s = plan["caps"]
        yield "body", f"从身上这件开始    前缀 {plan['prefix']}/{p}    后缀 {plan['suffix']}/{s}"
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
    tested = [(tier, row["diff"]) for tier, row in zip(tiers, plan["plans"], strict=True)
              if row.get("diff")]
    if tested:
        best, change = max(tested, key=lambda t: t[1][metric_key])
        yield "title", (
            f"已试算路线中，{best}档的目标指标提升最大" if change[metric_key] > 0
            else "建议保留身上这件，已试算的成品未提高目标指标"
        )
        model = "替代基底按零品质、空符文槽估算。" if plan.get("reason") else ""
        yield "body", "PoB2 按所列成功分支、新词缀中间值与身上整件比较。" + model
    yield "body", "三檔獨立起算。每檔按各自的繼續與停手條件估算材料用量。"
    for title, row in zip(tiers, plan["plans"], strict=True):
        yield "title", title
        if row["targets"]:
            yield "body", "目标    " + "；".join(row["targets"])
        if not row["steps"]:
            yield "body", (
                "建议停手。此档未找到保留指定词缀的可行步骤。"
                if row["targets"] else "建议停手。此档未找到能保留关键词缀并达成新目标的路线。"
            )
            continue
        yield from _equipped_budget(row, bool(plan.get("reason")), price_text, plan.get("league"))
        if diff := row.get("diff"):
            yield "body", (
                f"成品试算    DPS {diff['full_dps_delta']:+,.0f}    "
                f"有效生命 {diff['total_ehp_delta']:+,.0f}    "
                f"物理单次承伤 {diff['phys_max_hit_delta']:+,.0f}    "
                f"可用精魂 {diff['spirit_unreserved_delta']:+d}"
            )
            labels = {"fire": "火", "cold": "冰", "lightning": "电", "chaos": "混沌"}
            resist = [f"{labels[k]}抗 {v:+g}%" for k, v in diff["resist_deltas"].items() if v]
            if resist:
                yield "body", "    " + "    ".join(resist)
        else:
            yield "body", "这条路线尚无可核实的整件换装数值，请在 PoB2 试装后决定。"
        if row["keep"]:
            yield "body", "希望保留    " + "；".join(row["keep"])
        if (row.get("budget") or {}).get("policy") == "chaos":
            yield "body", "一种达标顺序（预算也包含其他达标顺序及中间的错词缀）"
        for index, step in enumerate(row["steps"], 1):
            currency, *omens = step["currencies"]
            action = ("先启用" + "、".join(map(term, omens)) + "，再用") if omens else "用"
            yield "body", f"{index}. {action}{term(currency)}"
            if step["removed"]:
                yield "body", "    需要移除    " + step["removed"]
            if step["example"]:
                yield "body", "    命中后继续    " + step["example"]
            chance = step["chance"]
            odds = f"本步所列分支 {chance:.2%}" if chance is not None else "本步分支概率未知"
            risk = f"    误删保留词缀 {step['loss']:.1%}" if step["loss"] else ""
            yield "body", f"    {odds}{risk}"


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
        yield "body", "移除的條件    " + "、".join(
            condition_labels.get(reason.rstrip("?:").casefold(), reason) for reason in reasons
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


def chaos_amount(value):
    if value is None:
        return "待报价"
    if value == 0:
        return "0 混沌石"
    if abs(value) < 0.01:
        return f"{value:.3g} 混沌石"
    return f"{value:,.2f} 混沌石"


def route_steps(steps):
    for i, step in enumerate(steps, 1):
        action = (" → " if step.get("sequential") else " + ").join(
            tw_name(n) for n in step["currencies"]
        )
        rate = f"{step['chance']:.3%}" if step["chance"] is not None else "权重未公布"
        yield (
            "body",
            f"{i}. {action}　·　{chaos_amount(step.get('cost_chaos'))}　·　示例分支 {rate}",
        )
        yield "body", "　 " + step["goal"]
        if step["removed"]:
            yield "body", "　 移除  " + step["removed"]
        if step["example"] and step["example"] != step["goal"]:
            yield "body", "　 后续采用  " + step["example"]
        if step["loss"]:
            yield "body", f"　 本次操作损失已达标目标的概率  {step['loss']:.2%}"


def craft_sections(data):
    from datetime import datetime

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
        yield "title", "预计总花费  0 混沌石"
        yield "body", "当前物品已满足所有指定目标。"
        return
    market = data["market"]
    if market.get("error"):
        yield "error", market["error"]
    else:
        stamp = datetime.fromisoformat(market["fetched_at"]).astimezone().strftime("%m-%d %H:%M %Z")
        yield (
            "body",
            (
                f"{market['league']}  ·  {market['source']}  ·  {stamp}  ·  "
                f"1 混沌石 ≈ {market['ex_per_chaos']:.3g} 崇高石"
            ),
        )
        if market.get("missing_categories"):
            yield "body", "行情暂缺分类  " + "、".join(market["missing_categories"])
    if "odds" in data:
        yield "title", "下一次操作的命中率与市价"
        for a in data["odds"]:
            name = " + ".join(tw_name(n) for n in a["action_label"].split(" + "))
            yield (
                "body",
                f"{name}  ·  {a['hit_probability']:.3%}  ·  "
                f"单次 {chaos_amount(a['step_cost_chaos'])}",
            )
        for name in data.get("unknown_odds", ()):
            yield "body", f"{tw_name(name)}  ·  可产生目标，分支权重未公布"
        if not data["odds"] and not data.get("unknown_odds"):
            yield "body", "当前状态没有可直接命中目标的操作。"
    elif data.get("routes"):
        yield "heading", "最低预计总花费  " + chaos_amount(data["expected_chaos"])
        yield "body", "从这件装备开始，计入通货、预兆、失败后的补救和重做。已有装备按沉没成本处理。"
        yield "title", "候选路线 · 按期望总成本升序"
        for i, r in enumerate(data["routes"], 1):
            names = " + ".join(tw_name(n) for n in r["steps"][0]["currencies"])
            yield (
                "body",
                f"{i}. {chaos_amount(r['expected_chaos'])}　·　起手 {names}　·　{r['strategy']}",
            )
        if data.get("quantiles"):
            yield "title", "最低成本路线的预算分位数"
            yield (
                "body",
                "　".join(f"{k.upper()} {chaos_amount(v)}" for k, v in data["quantiles"].items()),
            )
        elif data.get("quantile_note"):
            yield "body", data["quantile_note"]
        for i, r in enumerate(data["routes"], 1):
            yield "title", f"路线 {i}　·　{chaos_amount(r['expected_chaos'])}"
            yield from route_steps(r["steps"])
            if miss := r.get("first_miss"):
                side = "前缀" if miss["side"] == "prefix" else "后缀"
                repair = " + ".join(map(tw_name, miss["repair"]))
                if miss.get("repeat_chaos"):
                    yield "body", f"起手出现非目标{side}时，用{repair}重掷至命中目标。"
                else:
                    yield "body", f"起手出现非目标{side}时，用{repair}移除这条词缀。"
                    if miss.get("then"):
                        following = " + ".join(map(tw_name, miss["then"]))
                        yield "body", f"若其余词缀完整保留，下一步用{following}。"
            if r["recovery"]:
                tools = [" + ".join(tw_name(n) for n in ns) for ns in r["recovery"]]
                yield "body", "补救可用  " + "、".join(tools)
        yield "body", "步骤列出一次可行的命中过程。期望总额已包含其他掷出结果，单件实际花费会波动。"
    elif data["complete"]:
        yield "title", "可行路线 · 预计总花费暂不可估"
        yield "body", "当前报价、分支权重或可计算的补救策略不足以估出整条路线的费用。"
        yield from route_steps(data["steps"])
    else:
        yield "title", "当前条件下未找到能满足全部目标的路线。"
    if data.get("unranked"):
        yield (
            "body",
            "另有分支权重未公布的操作，未参与排名  " + "、".join(map(tw_name, data["unranked"])),
        )
    if data.get("missing_quotes"):
        yield "body", "缺少市价  " + "、".join(map(tw_name, data["missing_quotes"]))
    yield "title", "目标核对"
    for goal in targets:
        yield "body", ("已满足  " if goal in data["satisfied"] else "待制作  ") + goal
    if data.get("effects"):
        yield "title", "本次涉及的通货与预兆"
        for name, effect in data["effects"].items():
            price = chaos_amount(data.get("unit_prices_chaos", {}).get(name))
            yield "body", f"{tw_name(name)}  ·  {price} / 个  ·  {effect}"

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
    yield "body", ("詞綴採階級中間值，品質為零、符文插槽為空。"
                   "僅比較可製作路線的成功分支。")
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
    yield "title", "製作步驟"
    for i, step in enumerate(data["steps"], 1):
        currency, *omens = step["currencies"]
        action = ("先啟用" + "、".join(map(term, omens)) + "，再使用") if omens else "使用"
        yield "body", f"{i}. {action}{term(currency)}"
        if step.get("removed"):
            yield "body", "　移除　" + step["removed"]
        if step.get("example"):
            yield "body", "　命中後繼續　" + step["example"]
        chance = step.get("chance")
        odds = "機率未知" if chance is None else f"{chance:.2%}"
        risk = f"　誤刪保留詞綴 {step['loss']:.1%}" if step.get("loss") else ""
        yield "body", f"　所列分支機率 {odds}{risk}"
    budget = data["budget"]
    if units := budget.get("units"):
        yield "title", "達成目標的平均用量"
        for name, count in units.items():
            yield "body", f"{term(name)} × {_number(count)}"
        if budget.get("replacements"):
            yield "body", f"另需相同起點的底材，平均 {_number(budget['replacements'])} 件。"
    else:
        yield "body", "平均通貨用量尚無法核實。" + str(budget.get("unavailable") or "")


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
