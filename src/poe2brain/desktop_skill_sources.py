# SPDX-License-Identifier: GPL-3.0-only
"""Traditional Chinese labels for PoB2 modifier provenance and measured support effects."""

import re

from poe2brain.knowledge.tw_names import tw_name
from poe2brain.knowledge.tw_passives import display_term, mark_untranslated, passive_text

STAT_MAP = {
    "Damage": ("傷害", True),
    "BaseDamage": ("基礎傷害", False),
    "PhysicalDamage": ("物理傷害", True),
    "ColdDamage": ("冰冷傷害", True),
    "LightningDamage": ("閃電傷害", True),
    "FireDamage": ("火焰傷害", True),
    "ChaosDamage": ("混沌傷害", True),
    "SpellDamage": ("法術傷害", True),
    "CritChance": ("暴擊機率", True),
    "CritChanceCap": ("暴擊機率上限", True),
    "CritMultiplier": ("暴擊傷害加成", True),
    "Speed": ("速度", True),
}

OP_MAP = {
    "INC": "增加／減少",
    "MORE": "更多／更少",
    "BASE": "基礎",
    "OVERRIDE": "覆寫",
    "FLAG": "條件",
}

PASSIVE_NAMES = {
    "Accuracy and Attack Speed": "命中和攻擊速度",
    "Accuracy and Critical Chance": "命中和暴擊率",
    "Attack Critical Chance": "攻擊暴擊率",
    "Attack Critical Damage": "攻擊暴擊傷害",
    "Attack Damage": "攻擊傷害",
    "Attack and Cast Speed on Critical": "暴擊時攻擊和施法速度",
    "Coming Calamity": "災難臨頭",
    "Critical Chance": "暴擊機率",
    "Critical Damage": "暴擊傷害",
    "Heartbreaking": "裂心",
    "Herald Damage": "捷光環傷害",
    "Jewel Socket": "珠寶插槽",
    "Melee and Projectile Damage": "近戰和投射物傷害",
    "Primal Instinct": "野性直覺",
}

SLOT_MAP = {
    "Weapon 1": "主手",
    "Weapon 2": "副手",
    "Offhand": "副手",
    "Quiver": "副手",
    "Helmet": "頭盔",
    "Body Armour": "護甲",
    "Gloves": "手套",
    "Boots": "鞋子",
    "Belt": "腰帶",
    "Amulet": "項鍊",
    "Ring 1": "戒指",
    "Ring 2": "戒指",
}

FLAG_MAP = {
    "Projectile": "投射物",
    "Attack": "攻擊",
    "Bow": "弓",
    "Hit": "擊中",
    "Spell": "法術",
    "Melee": "近戰",
    "Minion": "召喚物",
    "Area": "範圍",
    "Ailment": "異常狀態",
    "Critical": "暴擊",
    "Totem": "圖騰",
    "Trap": "陷阱",
    "Mine": "地雷",
    "Channeling": "引導",
}


def _fmt_num(value):
    try:
        v = float(value)
    except Exception:
        return str(value)
    if v.is_integer():
        return str(int(v))
    return f"{v:g}"


def _fmt_value(stat_name, mod_type, value):
    if mod_type == "FLAG":
        txt = str(value).strip().lower()
        enabled = txt not in ("", "0", "false", "no", "off", "none")
        return "啟用" if enabled else "未啟用"

    try:
        v = float(value)
    except Exception:
        return str(value)

    sign = "+" if v > 0 else ""
    text = f"{sign}{_fmt_num(v)}"
    if mod_type in ("INC", "MORE") or stat_name in (
        "CritMultiplier",
        "CritChance",
        "CritChanceCap",
    ):
        return text + "%"
    return text


def _split_item_label(source_label):
    label = (source_label or "").strip()
    slot = ""
    m_slot = re.search(r"\(([^()]*)\)\s*$", label)
    if m_slot:
        slot = m_slot.group(1).strip()
        label = label[: m_slot.start()].strip()
    if label.endswith(","):
        label = label[:-1].strip()

    title = ""
    base = ""
    if "," in label:
        title, base = [x.strip() for x in label.split(",", 1)]
    else:
        title = label.strip()
    return title, base, slot


def _slot_zh(slot):
    return SLOT_MAP.get(slot, slot)


def _jewel_slot_num(slot):
    m = re.search(r"Jewel\s*(\d+)", slot or "", flags=re.IGNORECASE)
    return m.group(1) if m else ""


def _item_score(item, title, base, slot):
    score = 0
    it_title = (item.get("title") or "").strip()
    it_base = (item.get("baseName") or "").strip()
    it_name = (item.get("name") or "").strip()
    it_slot = (item.get("slot") or "").strip()

    if title and it_title == title:
        score += 5
    if base and it_base == base:
        score += 3
    if title and it_name == title:
        score += 2
    if slot and it_slot == slot:
        score += 4
    return score


def _match_item(items, source_label):
    title, base, slot = _split_item_label(source_label)
    if not items:
        return None, title, base, slot

    scored = []
    for it in items:
        s = _item_score(it, title, base, slot)
        if s > 0:
            scored.append((s, it))

    if not scored:
        return None, title, base, slot

    scored.sort(key=lambda x: x[0], reverse=True)
    best_score = scored[0][0]
    best = [it for s, it in scored if s == best_score]

    if len(best) == 1:
        return best[0], title, base, slot

    if slot:
        exact_slot = [it for it in best if (it.get("slot") or "").strip() == slot]
        if len(exact_slot) == 1:
            return exact_slot[0], title, base, slot
        if len(exact_slot) > 1:
            best = exact_slot

    if base:
        exact_base = [it for it in best if (it.get("baseName") or "").strip() == base]
        if len(exact_base) == 1:
            return exact_base[0], title, base, slot

    return None, title, base, slot


def _item_display(item, parsed_title="", parsed_base="", parsed_slot=""):
    if item is None:
        if parsed_slot.lower().startswith("jewel"):
            name = tw_name(parsed_base or parsed_title or "珠寶")
            num = _jewel_slot_num(parsed_slot)
            return "珠寶", f"{name}（插槽 {num}）" if num else name
        fallback = tw_name(parsed_title or parsed_base or "未知裝備")
        return "裝備", fallback

    slot = (item.get("slot") or "").strip()
    title = (item.get("title") or "").strip()
    base = (item.get("baseName") or "").strip()
    rarity = ((item.get("rarity") or "").strip()).lower()

    is_jewel = slot.lower().startswith("jewel")
    category = "珠寶" if is_jewel else "裝備"

    if is_jewel:
        base_zh = tw_name(base or title or "珠寶")
        if rarity == "unique" and title:
            base_zh = f"{tw_name(title)} · {base_zh}"
        num = _jewel_slot_num(slot)
        if num:
            return category, f"{base_zh}（插槽 {num}）"
        return category, base_zh

    if rarity == "rare":
        slot_name = _slot_zh(slot)
        base_zh = tw_name(base or title or "未知裝備")
        return category, f"{slot_name} · {base_zh}" if slot_name else base_zh

    if rarity == "unique":
        title_zh = tw_name(title or base or "未知傳奇")
        base_zh = tw_name(base) if base else ""
        if base_zh and base_zh != title_zh:
            return category, f"{title_zh}（{base_zh}）"
        return category, title_zh

    title_zh = tw_name(title or base or "未知裝備")
    return category, title_zh


def _passive_label(label, version="0_5"):
    text = (label or "").strip()
    m = re.match(r"^(.*?)\s*\(#(\d+)\)\s*$", text)
    if not m:
        t = tw_name(text)
        if t == text:
            t = PASSIVE_NAMES.get(text, text)
        return mark_untranslated(t)
    name, node_id = m.group(1).strip(), m.group(2)
    t, _ = passive_text(version, node_id, name)
    if "暫無翻譯" in t:
        t = PASSIVE_NAMES.get(name, t)
    return f"{t}（#{node_id}）"


def _flag_to_zh(token):
    token = token.strip()
    if not token:
        return ""
    if ":" in token:
        k, v = token.split(":", 1)
        v = v.strip()
        if v in FLAG_MAP:
            return FLAG_MAP[v]
        tv = tw_name(v)
        if tv != v:
            return tv
        return f"{k.strip()}:{v}"

    if token in FLAG_MAP:
        return FLAG_MAP[token]
    t = tw_name(token)
    return t if t != token else token


def _flags_text(flags):
    if not flags:
        return ""
    if isinstance(flags, (list, tuple)):
        parts = [str(x).strip() for x in flags if str(x).strip()]
    else:
        parts = [p.strip() for p in str(flags).split(",") if p.strip()]
    mapped = [_flag_to_zh(p) for p in parts]
    mapped = [m for m in mapped if m]
    return "、".join(mapped)


def source_rows(calcs, items, removals, support_names=(), *, version="0_5"):
    rows = []
    seen = set()

    removal_names = set()
    for r in removals or []:
        if not r:
            continue
        name = str(r[0] or "").strip()
        if not name:
            continue
        removal_names.add(name)
        removal_names.add(tw_name(name))

    support_set = set()
    for n in support_names or ():
        s = str(n or "").strip()
        if not s:
            continue
        support_set.add(s)
        support_set.add(tw_name(s))

    for report in calcs or []:
        for mod in report.get("modifiers", []) or []:
            stat = str(mod.get("statName", "")).strip()
            if stat not in STAT_MAP:
                continue

            mod_type = str(mod.get("modType", "")).strip()
            if mod_type not in OP_MAP:
                continue

            source_type = str(mod.get("sourceType", "")).strip()
            source_label = str(mod.get("sourceLabel", "")).strip()

            category = "角色基礎值"
            local_name = tw_name(source_label) if source_label else "角色基礎值"

            if source_label == "Bifurcated Crit Damage Bonus":
                category = "技能機制"
                local_name = "分岔暴擊的暴擊傷害加成"
            elif source_type == "Tree":
                category = "天賦"
                local_name = _passive_label(source_label, version)
            elif source_type == "Item":
                matched, t, b, s = _match_item(items or [], source_label)
                category, local_name = _item_display(matched, t, b, s)
            elif source_type == "Skill":
                local_skill = display_term(source_label) if source_label else ""
                if (
                    local_skill in removal_names
                    or source_label in removal_names
                    or local_skill in support_set
                    or source_label in support_set
                ):
                    category = "輔助寶石"
                else:
                    category = "技能"
                local_name = local_skill or source_label or "技能"
            elif source_type == "Base":
                category = "角色基礎值"
                if source_label in ("", "Base"):
                    local_name = "角色基礎值"
                else:
                    local_name = tw_name(source_label)
            else:
                category = "設定" if source_type == "Config" else "其他來源"
                if source_label in ("", "Base"):
                    local_name = "角色基礎值"
                else:
                    local_name = tw_name(source_label)

            stat_zh, _ = STAT_MAP[stat]
            desc = f"{OP_MAP[mod_type]}：{stat_zh}"
            flags = _flags_text(mod.get("flags"))
            if flags:
                desc += f"（{flags}）"

            value_text = _fmt_value(stat, mod_type, mod.get("value"))
            tags = ["暴擊"] if "Crit" in stat else []
            tags.append(OP_MAP[mod_type])

            original_name = source_label or ""

            row = [
                category,
                mark_untranslated(local_name),
                mark_untranslated(desc),
                value_text,
                tags,
                original_name,
            ]
            key = tuple(row[:4] + [tuple(row[4]), row[5]])
            if key not in seen:
                seen.add(key)
                rows.append(row)

    for r in removals or []:
        if not r:
            continue
        name = str(r[0] or "").strip()
        delta = r[1] if len(r) > 1 else ""
        try:
            d = float(delta)
            sign = "+" if d > 0 else ""
            delta_text = f"{sign}{_fmt_num(d)}%"
        except Exception:
            delta_text = str(delta)

        local = display_term(name) if name else "未知輔助"
        row = ["輔助寶石", local, "移除輔助後差值", delta_text, ["輔助實測"], name]
        key = tuple(row[:4] + [tuple(row[4]), row[5]])
        if key not in seen:
            seen.add(key)
            rows.append(row)

    return rows
