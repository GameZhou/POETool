# SPDX-License-Identifier: GPL-3.0-only
"""Present the values reported by PoB2 for one selected skill group."""

import re

from poe2brain.desktop_skill_sources import source_rows
from poe2brain.knowledge.tw_passives import display_term as tw_name
from poe2brain.knowledge.tw_passives import mark_untranslated

ELEMENTS = {
    "Physical": "物理",
    "Cold": "冰冷",
    "Fire": "火焰",
    "Lightning": "閃電",
    "Chaos": "混沌",
}
FORMULA = {
    "average damage": "平均每擊傷害",
    "average hit": "平均命中傷害",
    "attack rate": "每秒攻擊次數",
    "cast rate": "每秒施放次數",
    "hit rate": "每秒命中次數",
    "trigger rate": "每秒觸發次數",
    "DPS multiplier for this skill": "技能傷害係數",
    "effective DPS modifier": "敵人修正",
}


def number(n, digits=0):
    return "—" if n is None else f"{n:,.{digits}f}"


def changes(rows):
    return [
        [
            title,
            number(before),
            number(after),
            f"{after - before:+,.0f}",
            f"{(after / before - 1) * 100:+.2f}%" if before else "—",
        ]
        for title, before, after in rows
    ]


def present_skill(payload):
    s = payload.get("stats", {})
    calcs = payload.get("calcs", [])
    metrics, equation, factors, elements = [], [], [], []
    zones = {"基礎傷害": [], "增加／減少": [], "更多／更少": [], "暴擊與敵人修正": []}
    if s:
        for label, key, digits, unit in (
            ("命中每秒傷害", "TotalDPS", 0, ""),
            ("持續每秒傷害", "TotalDotDPS", 0, ""),
            ("平均每擊傷害", "AverageDamage", 0, ""),
            ("動作頻率", "Speed", 3, " 次／秒"),
            ("暴擊率", "CritChance", 2, "%"),
            ("命中率", "HitChance", 1, "%"),
        ):
            metrics.append(
                [label, number(s.get(key), digits) + (unit if s.get(key) is not None else "")]
            )
        for calc in calcs[:1]:
            for block in calc.get("formulaBreakdowns") or []:
                if block.get("key") != "TotalDPS":
                    continue
                for line in block.get("lines", []):
                    match = re.fullmatch(r"(.*?) \((.*)\)", line)
                    if match:
                        equation.append(
                            [
                                FORMULA.get(match[2]) or mark_untranslated(match[2]),
                                match[1].replace("x ", "× "),
                            ]
                        )
        if not equation:
            equation.extend(
                [
                    ["平均每擊傷害", number(s.get("AverageDamage"), 1)],
                    ["動作頻率", number(s.get("Speed"), 3)],
                ]
            )
        equation.append(["命中每秒傷害", number(s.get("TotalDPS"))])
        if s.get("TotalDotDPS"):
            equation.append(["持續每秒傷害", "＋ " + number(s["TotalDotDPS"])])
        equation.append(["綜合每秒傷害", number(s.get("CombinedDPS"))])
        if s.get("CritMultiplier") is not None:
            factors.append(["暴擊倍率", "× " + number(s["CritMultiplier"], 2)])
            zones["暴擊與敵人修正"].append(f"暴擊倍率 × {s['CritMultiplier']:.2f}")

    for key, part in (payload.get("parts") or {}).items():
        label = key.replace("MainHand", "主手 · ").replace("OffHand", "副手 · ")
        for en, zh in ELEMENTS.items():
            label = label.replace(en, zh)
        if not (part.get("hit") or part.get("crit") or part.get("rows")):
            continue
        elements.append([label, f"普通 {number(part.get('hit'))}　暴擊 {number(part.get('crit'))}"])
        for row in part.get("rows") or []:
            if not isinstance(row, dict) or not row.get("base"):
                continue
            base = str(row["base"]).replace(" to ", "–")
            base = re.sub(r"[0-9]+(?:\.[0-9]+)?", lambda m: number(float(m[0]), 1), base)
            inc = (row.get("inc") or "x 1").replace("x ", "×")
            more = (row.get("more") or "x 1").replace("x ", "×")
            factors.append([label, f"基礎 {base}　加算 {inc}　更多／更少 {more}"])
            for category, value in (("基礎傷害", base), ("增加／減少", inc), ("更多／更少", more)):
                zones[category].append(f"{label}　{value}")
        enemy = next(
            (
                line.split(" (")[0]
                for line in part.get("lines") or []
                if "(effective DPS modifier)" in line
            ),
            None,
        )
        if enemy:
            factors.append([label + " · 敵人修正", enemy.replace("x ", "×")])
            zones["暴擊與敵人修正"].append(label + "　" + enemy.replace("x ", "×"))

    control = payload.get("control")
    if control:
        for label, key in [
            (f"停用後 · {control['main_name']}", "damage"),
            ("可用精魂", "spirit"),
            ("有效生命", "ehp"),
        ]:
            b, a = control[key]
            factors.append([label, f"{number(b)} → {number(a)}"])
    removed = payload.get("removed", [])
    measured = [(name, (after / before - 1) * 100) for name, before, after in removed if before]

    return dict(
        hit_parts={
            k: v.get("hit") for k, v in (payload.get("parts") or {}).items() if v.get("hit")
        },
        zones=zones,
        metrics=metrics,
        equation=equation,
        factors=factors,
        elements=elements,
        sources=source_rows(
            calcs,
            payload.get("items", []),
            measured,
            payload.get("support_names", []),
            version=payload.get("version", "0_5"),
        ),
        upgrades=changes(payload.get("upgrades", [])),
        order=payload.get("order", []),
        reference=payload.get("reference", ""),
        removals=changes(
            [("停用 " + tw_name(name), b, a) for name, b, a in removed]
            + payload.get("group_changes", [])
        ),
        notes="　".join(payload.get("notes", [])),
    )
