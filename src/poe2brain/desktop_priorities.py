# SPDX-License-Identifier: GPL-3.0-only
"""Budgeted next actions from an isolated copy of the current character."""

import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field

from poe2brain.desktop_progress import report_stage
from poe2brain.desktop_results import _slot_name, term
from poe2brain.knowledge.tw_names import tw_name
from poe2brain.pob.bridge import Pob2Bridge
from poe2brain.pob.service import BuildService, _classify_topoff_slot_profile


@dataclass
class Upgrade:
    title: str
    detail: str
    score: float
    cost: float
    group: str
    points: int = 0
    nodes: tuple = ()
    materials: Counter = field(default_factory=Counter)


def shortlist(options, budget, points):
    ranked = sorted(
        (r for r in options if r.score > 0 and r.cost <= budget and r.points <= points),
        key=lambda r: (-r.score, r.cost, r.points, r.title),
    )
    best, best_key = (), (0, 0, 0)

    def choose(start, picks, groups, used, score, cost, spent):
        nonlocal best, best_key
        key = (score, -cost, -spent)
        if key > best_key:
            best, best_key = picks, key
        if len(picks) == 3:
            return
        for i in range(start, len(ranked)):
            r = ranked[i]
            if score + (3 - len(picks)) * r.score < best_key[0]:
                break
            if r.group in groups or used.intersection(r.nodes):
                continue
            if cost + r.cost <= budget and spent + r.points <= points:
                choose(
                    i + 1,
                    (*picks, r),
                    groups | {r.group},
                    used.union(r.nodes),
                    score + r.score,
                    cost + r.cost,
                    spent + r.points,
                )

    choose(0, (), set(), set(), 0, 0, 0)
    return list(best)


def independent_options(options, budget, points, limit=15):
    ranked = sorted(
        (r for r in options if r.score > 0 and r.cost <= budget and r.points <= points),
        key=lambda r: (-r.score, r.points, r.cost, r.title),
    )
    picked, seen = [], set()
    for r in ranked:
        if r.points and r.nodes:
            key = ("node", r.nodes[-1])
        elif r.group == "辅助":
            key = ("support", r.title)
        else:
            key = (
                "generic",
                r.title,
                r.detail,
                r.group,
                r.points,
                tuple(sorted(r.materials.items())),
            )
        if key in seen:
            continue
        seen.add(key)
        picked.append(r)
        if len(picked) >= limit:
            break
    return picked


def _fix_spirit(service, snapshot, rows):
    stats = snapshot["stats"]
    if stats["SpiritUnreserved"] >= 0:
        return snapshot
    groups = snapshot["skills"]["socketGroups"]
    candidates = service.bridge.call("probe_character_reservations", {"slot": "main"})["candidates"]
    best = max(
        (r for r in candidates if r["stats"]["SpiritUnreserved"] >= 0),
        key=lambda r: r["stats"]["CombinedDPS"],
        default=None,
    )
    if not best:
        rows.append(
            Upgrade(
                f"調整持續技能組合 · 目前缺 {abs(stats['SpiritUnreserved']):g} 點精魂",
                "目前啟用的技能組無法同時維持。請調整精魂保留後重新計算。",
                1e9,
                0,
                "配置",
            )
        )
        return None
    idx = best["index"]
    root = ET.fromstring(service.export_build(fmt="xml"))
    skills = root.find("Skills")
    skillset = skills.find(f"SkillSet[@id='{skills.get('activeSkillSet', '1')}']")
    xml_group = (skillset if skillset is not None else skills).findall("Skill")[idx - 1]
    xml_group.set("enabled", "false")
    service.load_build(ET.tostring(root, encoding="unicode"))
    updated = service.bridge.call("get_character_snapshot", {"slot": "main"})
    after = updated["stats"]
    if after["SpiritUnreserved"] < 0:
        raise ValueError("調整後的 PoB2 技能組仍有精魂缺口，請核對存檔。")
    group = next(g for g in groups if g["index"] == idx)
    names = "、".join(
        tw_name(g["name"]) for g in group["gems"] if g["enabled"] and not g["isSupport"]
    )
    rows.append(
        Upgrade(
            f"停用技能組 · 第 {idx} 組 {names}",
            f"精魂 {stats['SpiritUnreserved']:+g} → {after['SpiritUnreserved']:+g}，"
            f"主技能 DPS {stats['CombinedDPS']:,.0f} → {after['CombinedDPS']:,.0f}。"
            "後續候選已按此狀態重算。",
            1e9,
            0,
            "配置",
        )
    )
    return updated


COVERAGE = re.compile(
    r"fork|chain|pierce|multiple projectiles|scattershot|magnified effect|"
    r"area of effect|nova|ricochet",
    re.I,
)


def uses_ailments(groups):
    return any(
        g["name"].startswith(("Herald of Ice", "Herald of Thunder", "Ice Bite", "Cast on Ailment"))
        for sg in groups
        if sg["enabled"]
        for g in sg["gems"]
        if g["enabled"]
    )


def _supports(service, snapshot, mapping, rows):
    stats = snapshot["stats"]
    idx = snapshot["skills"]["mainSocketGroup"]
    if not idx:
        return
    groups = snapshot["skills"]["socketGroups"]
    group = next(g for g in groups if g["index"] == idx)
    support = [g for g in group["gems"] if g["isSupport"]]
    needs_ailments = uses_ailments(groups)
    keep = mapping and any(COVERAGE.search(g["name"]) for g in support)
    slots = (
        [i for i, g in enumerate(support, 1) if not COVERAGE.search(g["name"])]
        if keep and len(support) >= 5
        else [None]
    )
    for slot in slots:
        rank = service.rank_support_gems(
            group_index=idx,
            replace_gem_slot=slot,
            best_swap=slot is None,
            include_lineage=False,
            exclude_lineage_conflicts=True,
            top_n=0,
        )
        families = {
            c.name: c.gem_family or re.sub(r" [IVX]+$", "", c.name)
            for c in rank.candidates
            if c.already_socketed
        }
        for c in rank.candidates:
            family = c.gem_family or re.sub(r" [IVX]+$", "", c.name)
            if (
                c.already_socketed
                or any(f == family and name != c.replaces_gem for name, f in families.items())
                or not c.attributes_met_after
                or c.spirit_overflow
                or c.is_lineage
                or c.lineage_conflict_skill
                or c.costs_life_or_es
                or c.dps_pct <= 0
                or (mapping and COVERAGE.search(c.replaces_gem or ""))
                or (mapping and c.name.startswith(("Concentrated Effect", "Deliberation")))
                or (needs_ailments and c.name.startswith("Elemental Focus"))
            ):
                continue
            if not c.support_tier:
                continue
            need_tier = c.support_tier
            mats = Counter({f"未切割的輔助寶石（{need_tier}阶或以上）": 1})
            mana = c.mana_per_second_after
            if (
                mana is not None
                and not c.mana_sustainable_after
                and mana > stats["ManaPerSecondCost"] + 0.01
            ):
                continue
            detail = f"主技能 DPS {c.dps_before:,.0f} → {c.dps_after:,.0f}（+{c.dps_pct:.1f}%）。"
            if c.name == "Deliberation":
                detail += "使用技能时移动会变慢。"
            if c.name.startswith("Close Combat"):
                detail += "离敌人越近，增伤越高。远距离清图时收益会降低。"
            if not mapping and COVERAGE.search(c.replaces_gem or ""):
                detail += "此替换会牺牲清怪覆盖。"
            if mana is not None:
                detail += f"每秒耗魔 {mana:.1f}，回魔 {c.mana_regen_after or 0:.1f}。"
            action = f"{tw_name(c.replaces_gem)} → " if c.replaces_gem else "空孔装入 "
            rows.append(
                Upgrade(
                    action + term(c.name),
                    detail + f" 需要 {need_tier} 阶或以上未切割的輔助寶石。",
                    c.dps_pct,
                    0,
                    "辅助",
                    materials=mats,
                )
            )


def _quality(service, report, rows, mapping, weapon_set):
    root = ET.fromstring(service.export_build(fmt="xml"))
    for item in report["items"]:
        slot = item["slot"]
        if slot.startswith("Weapon") and slot.endswith(" Swap") != (weapon_set == 2):
            continue
        if item.get("corrupted") or item.get("mirrored") or item.get("sanctified"):
            continue
        _, currency, _ = _classify_topoff_slot_profile(slot, item["baseName"])
        q = item.get("quality") or 0
        if not currency or q >= 20 or item["rarity"] not in ("RARE", "UNIQUE"):
            continue
        raw = root.findtext(f"./Items/Item[@id='{item['itemId']}']") or ""
        if re.search(r"(?m)^Quality: \+?\d+", raw):
            upgraded = re.sub(r"(?m)^Quality: \+?\d+", "Quality: 20", raw)
        elif q == 0 and "Implicits: " in raw:
            upgraded = raw.replace("Implicits: ", "Quality: 20\nImplicits: ", 1)
        else:
            continue
        diff = service.diff_item(upgraded, target_slot=slot)
        score = max(diff.full_dps_pct, diff.total_ehp_pct * (0.6 if mapping else 0.8))
        rows.append(
            Upgrade(
                f"{_slot_name(slot)} · 品质 {q}% → 20%",
                f"{term(currency)} × {20 - q}。完整 DPS {diff.full_dps_pct:+.2f}%，"
                f"有效生命 {diff.total_ehp_pct:+.2f}%。",
                score,
                0,
                slot,
                materials=Counter({term(currency): 20 - q}),
            )
        )


def _anoint(service, report, rows, stats):
    amulet = next((i for i in report["items"] if i["slot"] == "Amulet"), None)
    if not amulet or any(amulet.get(flag) for flag in ("corrupted", "mirrored", "sanctified")):
        return
    root = ET.fromstring(service.export_build(fmt="xml"))
    raw = (root.findtext(f"./Items/Item[@id='{amulet['itemId']}']") or "").strip()
    allocation = re.compile(r"(?m)^\{enchant\}Allocates [^\r\n]+")
    if len(allocation.findall(raw)) > 1 or not re.search(r"(?m)^Implicits: \d+", raw):
        return
    for n in service.rank_passive_upgrades(mode="anoint", stat="FullDPS", top_n=18):
        oils = n.anoint_emotions
        if len(oils) != 3:
            continue
        oil_counts = Counter(tw_name(o) for o in oils)
        line = "{enchant}Allocates " + n.name
        if allocation.search(raw):
            candidate = allocation.sub(lambda _, addition=line: addition, raw, count=1)
        else:
            candidate = re.sub(
                r"(?m)^Implicits: (\d+)",
                lambda m, addition=line: f"Implicits: {int(m[1]) + 1}\n{addition}",
                raw,
                count=1,
            )
        d = service.diff_item(candidate, target_slot="Amulet")
        if (
            d.full_dps_pct > 0
            and d.total_ehp_pct >= 0
            and stats["SpiritUnreserved"] + d.spirit_unreserved_delta >= 0
            and all(x >= 0 for x in d.resist_deltas.values())
        ):
            rows.append(
                Upgrade(
                    f"项链灌注 · {term(n.name)}",
                    "依序使用 "
                    + " → ".join(map(tw_name, oils))
                    + f"。含替换原灌注后完整 DPS {d.full_dps_pct:+.2f}%。",
                    d.full_dps_pct,
                    0,
                    "Amulet",
                    nodes=(n.node_id,),
                    materials=oil_counts,
                )
            )


def priorities(report, mode, points=0, *, structured=False):
    if mode not in ("清图", "打首领") or not 0 <= points <= 125:
        raise ValueError("请输入 0–125 个可用天赋点。")
    rows, notes = [], []
    mapping = mode == "清图"
    baseline = ""
    stages = 5 if points else 4
    report_stage(0, stages, "載入構築與核對精魂")
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        service.load_build(report["equipment_build_code"])
        bridge = service.bridge
        # Older cached reports still contain both copies.
        merged = bridge.call("reconcile_amulet_mount", {"slot": "main"})["merged"]
        if mapping:
            bridge.call(
                "set_config",
                {
                    "slot": "main",
                    "values": {"enemyIsBoss": "None", "presetBossSkills": "None"},
                    "resetKeys": ["conditionKilledRecently", "conditionCritRecently"],
                },
            )
        snapshot = bridge.call("get_character_snapshot", {"slot": "main"})
        if merged or report.get("amulet_mount_reconciled"):
            spirit = snapshot["stats"]["SpiritUnreserved"]
            baseline = f"護身符的恐喙鳥坐騎與輔助已計入，重複技能組已合併。剩餘精魂 {spirit:+g}。"
        snapshot = _fix_spirit(service, snapshot, rows)
        if snapshot and points:
            report_stage(1, stages, "比較天賦")
            metrics = [("FullDPS", "输出", 1), ("TotalEHP", "有效生命", 0.6 if mapping else 0.8)]
            if mapping:
                metrics.append(("EffectiveMovementSpeedMod", "移动速度", 1))
            for metric, label, weight in metrics:
                for node in service.rank_passive_upgrades(
                    stat=metric, max_path_dist=min(8, points), top_n=24
                ):
                    if node.path_dist and node.full_path_pct > 0:
                        rows.append(
                            Upgrade(
                                f"点出 {term(node.name)}",
                                f"连通整段路径后，{label} +{node.full_path_pct:.2f}%。",
                                node.full_path_pct * weight,
                                0,
                                str(node.node_id),
                                node.path_dist,
                                tuple(node.path_node_ids) + (node.node_id,),
                            )
                        )
        if snapshot:
            weapon_set = snapshot.get("weaponSet", 1)
            comparisons = (
                ("輔助寶石", _supports, (service, snapshot, mapping, rows)),
                ("裝備品質", _quality, (service, report, rows, mapping, weapon_set)),
                ("項鏈灌注", _anoint, (service, report, rows, snapshot["stats"])),
            )
            for completed, (label, fn, args) in enumerate(comparisons, stages - len(comparisons)):
                report_stage(completed, stages, f"比較{label}")
                try:
                    fn(*args)
                except Exception as exc:
                    notes.append(f"{label}暂未完成比较：{str(exc)[:140]}")
    picked = independent_options(rows, 0, points, limit=15)
    has_spirit_prereq = bool(
        picked and picked[0].group == "配置" and picked[0].title.startswith("停用技能組 ·")
    )
    if structured:
        return {
            "options": [
                dict(
                    title=r.title,
                    detail=r.detail,
                    points=r.points,
                    materials=dict(r.materials),
                    score=r.score,
                )
                for r in picked
            ],
            "prerequisite": has_spirit_prereq,
            "baseline": baseline,
            "notes": notes,
        }
    lines = [
        ("heading", f"{mode} · 下一步可选提升（显示 {len(picked)} / 15 项）"),
    ]
    if baseline:
        lines.append(("body", baseline))
    if has_spirit_prereq and len(picked) > 1:
        lines.append(("body", "以下其余选项均以前置精魂修正为前提，并已在该状态下单独重算。"))

    def _fmt_mats(counter):
        if not counter:
            return "无需额外材料"
        return "、".join(f"{k} × {v}" for k, v in sorted(counter.items()))

    for i, r in enumerate(picked, 1):
        lines.extend(
            [
                ("title", f"{i}. {r.title}"),
                (
                    "body",
                    f"{r.detail}\n材料：{_fmt_mats(r.materials)}"
                    + (f"；需要 {r.points} 个天赋点" if r.points else ""),
                ),
            ]
        )
    if not picked:
        lines.append(("body", "目前可用點數下，找不到可执行改动。"))
    elif len(picked) < 15:
        lines.append(("body", f"目前可用點數下，僅找到 {len(picked)} 项独立可执行改动。"))
    lines.append(("body", "各项收益均为彼此独立单独模拟。改完保存后，可按新存档再排一次。"))
    return lines + [("body", n) for n in notes]
