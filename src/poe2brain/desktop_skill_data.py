# SPDX-License-Identifier: GPL-3.0-only
"""Per-skill PoB2 calculations on a private copy of the configured build."""

import re
import xml.etree.ElementTree as ET
from concurrent.futures import CancelledError

from poe2brain.desktop_skill_report import present_skill
from poe2brain.knowledge.tw_names import tw_name
from poe2brain.pob.bridge import Pob2Bridge
from poe2brain.pob.service import BuildService


def _name(group):
    return (
        group.get("mainActiveSkillName")
        or next((g["name"] for g in group.get("gems", ()) if not g.get("isSupport")), None)
        or group.get("label")
        or f"技能組 {group['index']}"
    )


def make_analysis(service, snapshot, identity):
    skills = snapshot["skills"]
    main = skills["mainSocketGroup"]
    ranking = {r["index"]: r["dps"] for r in snapshot.get("skillStats") or []}
    groups = []
    for group in skills["socketGroups"]:
        idx = group["index"]
        gems = []
        for gem in group.get("gems") or []:
            title = tw_name(gem["name"])
            if not gem.get("isSupport"):
                title += f" 等級 {gem['level']} · 品質 {gem['quality']}%"
            gems.append(title + ("" if gem["enabled"] else "（停用）"))
        groups.append(
            dict(
                id=idx,
                name=tw_name(_name(group)),
                enabled=group["enabled"],
                primary=idx == main,
                gems=gems,
                dps=ranking.get(idx) if group["enabled"] else None,
            )
        )
    groups.sort(key=lambda g: (not g["primary"], not g["enabled"], -(g["dps"] or 0), g["id"]))
    return dict(main=main, groups=groups, code=service.export_build(fmt="code"), identity=identity)


def _editable_group(root, group):
    skills = root.find("Skills")
    if skills is None:
        return None
    selected = skills.find(f"SkillSet[@id='{skills.get('activeSkillSet')}']")
    groups = (selected if selected is not None else skills).findall("Skill")
    idx = group["index"] - 1
    if not 0 <= idx < len(groups):
        return None
    target = groups[idx]
    nodes = target.findall("Gem")
    meta = group.get("gems") or []
    if len(nodes) != len(meta):
        return None
    for node, gem in zip(nodes, meta, strict=True):
        if not {node.get(k) for k in ("nameSpec", "skillId", "gemId")}.intersection(
            s for s in (gem.get(k) for k in ("name", "nameSpec", "skillId", "gemId")) if s
        ):
            return None
    return target


def _dps(s):
    return s.get("CombinedDPS") or s.get("TotalDPS") or 0


def _actor(stats):
    minion = stats.get("Minion") or {}
    return (minion, True) if _dps(minion) > _dps(stats) else (stats, False)


def _bow_variants(root, items, weapon_set):
    slot = "Weapon 1 Swap" if weapon_set == 2 else "Weapon 1"
    bow = next(
        (item for item in items if item.get("slot") == slot and item.get("type") == "Bow"), None
    )
    if not bow:
        return
    node = root.find(f"Items/Item[@id='{bow['itemId']}']")
    if node is None or not node.text:
        return
    original = node.text
    for pattern, delta, title in [
        (r"(?m)^([0-9]+)% increased Physical Damage(?=\r?$)", 20, "局部物理傷害"),
        (r"(?m)^\+([0-9]+) to Level of all Projectile Skills(?=\r?$)", 1, "投射物技能等級"),
    ]:
        m = re.search(pattern, original)
        if not m:
            continue
        old = int(m[1])
        new = old + delta
        unit = "%" if delta == 20 else ""
        node.text = original[: m.start(1)] + str(new) + original[m.end(1) :]
        try:
            yield f"換弓 · {title} {old}{unit} → {new}{unit}"
        finally:
            node.text = original


def skill_detail(code, index, *, cancelled=None):
    with Pob2Bridge(use_daemon=False) as bridge, BuildService(bridge=bridge) as service:

        def call(method, **params):
            if cancelled and cancelled():
                raise CancelledError
            return bridge.call(method, {"slot": "main", **params})

        call("load_build_code", code=code)
        base = call("get_character_snapshot", compareSkills=True, includeItems=True)
        groups = base["skills"]["socketGroups"]
        group = next(g for g in groups if g["index"] == index)
        main = base["skills"]["mainSocketGroup"]
        root = ET.fromstring(service.export_build(fmt="xml"))
        node = _editable_group(root, group)
        notes = []
        result = {"notes": notes}

        def reload_stats():
            call("load_build_xml", xml=ET.tostring(root, encoding="unicode"), name="技能分析")
            return call("get_character_snapshot")

        if not group["enabled"]:
            notes.append("此技能組已停用。")
            return present_skill(result)
        if not any(r["index"] == index and r["dps"] > 0 for r in base.get("skillStats") or []):
            notes.append("引擎未提供此組的獨立每秒傷害。")
            if node is not None and index != main:
                node.set("enabled", "false")
                before, after = base["stats"], reload_stats()["stats"]
                dps = (_dps(_actor(before)[0]), _dps(_actor(after)[0]))
                main_name = tw_name(_name(next(g for g in groups if g["index"] == main)))
                result["control"] = dict(
                    main_name=main_name,
                    damage=dps,
                    spirit=(before.get("SpiritUnreserved"), after.get("SpiritUnreserved")),
                    ehp=(before.get("TotalEHP"), after.get("TotalEHP")),
                )
                result["group_changes"] = [(f"停用本組 · {main_name}", *dps)]
            return present_skill(result)

        root.find("Build").set("mainSocketGroup", str(index))
        snap = reload_stats()
        if snap["skills"]["mainSocketGroup"] != index:
            raise ValueError("無法選取此技能組")
        stats, minion = _actor(snap["stats"])
        baseline = _dps(stats)
        items = base.get("items") or []
        result.update(
            stats=stats,
            items=items,
            parts=call("get_skill_damage_parts", group=index, minion=minion),
        )
        if minion:
            notes.append("本組顯示召喚物的傷害。")
        else:
            result["calcs"] = [
                call("calc_breakdown", query=q, skillGroup=index, limit=100)
                for q in ("dps", "critchance", "critmulti", "Speed")
            ]
        player = snap["stats"]
        if not minion:
            notes.append(
                f"每秒消耗魔力 {player.get('ManaPerSecondCost', 0):.1f}，"
                f"每秒回復 {player.get('ManaRegenRecovery', 0):.1f}。"
            )
        if player.get("SpiritUnreserved") is not None:
            notes.append(f"可用精魂 {player['SpiritUnreserved']:+.0f}。")
        gems = group.get("gems") or []
        supports = [g["name"] for g in gems if g["isSupport"] and g["enabled"]]
        result["support_names"] = supports
        upgrades = result["upgrades"] = []
        removed = result["removed"] = []
        if supports and not minion:
            replace = "Fork" if "Fork" in supports else supports[0]
            try:
                ranked = service.rank_support_gems(
                    group_index=index,
                    replace_gem=replace,
                    include_lineage=False,
                    exclude_lineage_conflicts=True,
                    top_n=15,
                )
                for c in ranked.candidates:
                    if (
                        c.dps_delta <= 0
                        or c.already_socketed
                        or not c.attributes_met_after
                        or c.spirit_overflow
                        or c.costs_life_or_es
                        or abs(c.dps_before - baseline) > max(1, baseline * 0.001)
                    ):
                        continue
                    title = f"{tw_name(replace)} → {tw_name(c.name)}"
                    if c.mana_per_second_after is not None:
                        title += f" · 耗魔 {c.mana_per_second_after:.0f}／秒"
                    if c.support_tier:
                        title += f" · 雕刻材料：{c.support_tier} 階以上未切割的輔助寶石 ×1"
                    else:
                        title += " · 雕刻材料：未知"
                    upgrades.append((title, baseline, c.dps_after))
                    if len(upgrades) >= 3:
                        break
                if replace == "Fork" and upgrades:
                    notes.append("替換分裂的數值按單一目標計算，會失去投射物分裂的覆蓋範圍。")
            except RuntimeError:
                notes.append("此次未能完成替換輔助寶石的比較。")
        if node is None:
            return present_skill(result)

        def evaluate():
            updated = reload_stats()["stats"]
            return _dps((updated.get("Minion") or {}) if minion else updated)

        for gem, elem in zip(gems, node.findall("Gem"), strict=True):
            if not gem["enabled"]:
                continue
            variants = []
            if gem["isSupport"]:
                variants = [("enabled", "false", gem["name"], removed)]
            elif (
                gem["name"] == _name(group)
                and "PlayerDefault" not in str(gem.get("gemId"))
                and elem.get("corrupted") != "true"
            ):
                for key, end, label in [
                    ("level", min(gem["level"] + 1, 20), "等級"),
                    ("quality", 20, "品質"),
                ]:
                    if gem[key] < end:
                        material = (
                            "對應等級未切割寶石 ×1"
                            if key == "level"
                            else "寶石匠的稜鏡 · 數量待核實"
                        )
                        title = f"主動寶石{label} {gem[key]} → {end} · {material}"
                        variants.append((key, str(end), title, upgrades))
            for key, value, title, rows in variants:
                original = elem.get(key)
                elem.set(key, value)
                try:
                    rows.append((title, baseline, evaluate()))
                finally:
                    if original is None:
                        del elem.attrib[key]
                    else:
                        elem.set(key, original)
        if not minion:
            for title in _bow_variants(root, items, snap.get("weaponSet")):
                upgrades.append((title + " · 通貨用量待選定製作路線", baseline, evaluate()))
        return present_skill(result)
