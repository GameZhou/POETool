# SPDX-License-Identifier: GPL-3.0-only
"""Per-skill PoB2 calculations on a private copy of the configured build."""

import re
import xml.etree.ElementTree as ET
from concurrent.futures import CancelledError

from poe2brain.desktop_skill_report import present_skill
from poe2brain.knowledge.tw_passives import display_term as tw_name
from poe2brain.knowledge.tw_passives import resolve_game_names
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
    resolve_game_names(g["name"] for group in skills["socketGroups"] for g in group.get("gems", ()))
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
        tree = root.find("Tree")
        spec = tree.findall("Spec")[int(tree.get("activeSpec", "1")) - 1]
        result = {"notes": notes, "version": spec.get("treeVersion", "")}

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
        support_cost = {}
        removed = result["removed"] = []
        fixes = []
        if player.get("SpiritUnreserved", 0) < 0:
            from poe2brain.desktop_priorities import _fix_spirit

            feasible = _fix_spirit(service, snap, fixes)
            notes.extend(f"{f.title}。{f.detail}" for f in fixes)
            if not feasible or feasible["skills"]["mainSocketGroup"] != index:
                return present_skill(result)
            groups = feasible["skills"]["socketGroups"]
            group = next(g for g in groups if g["index"] == index)
            if not group["enabled"]:
                return present_skill(result)
            root = ET.fromstring(service.export_build(fmt="xml"))
            node = _editable_group(root, group)
            baseline = _dps(_actor(feasible["stats"])[0])
        if not minion:
            from poe2brain.desktop_upgrades import passive_routes

            try:
                upgrades.extend(passive_routes(service, root, baseline))
            except (OSError, ValueError, RuntimeError) as exc:
                notes.append(f"天賦路線未完成：{exc}")
        if supports and not minion:
            from poe2brain.desktop_priorities import uses_ailments

            needs_ailments = uses_ailments(groups)
            try:
                ranked = service.rank_support_gems(
                    group_index=index,
                    best_swap=True,
                    include_lineage=False,
                    exclude_lineage_conflicts=True,
                    top_n=0,
                )
                shown = 0
                # Show uncomplicated swaps first, with ordinary compatible gems as fallback.
                easy = ("Rapid Attacks", "Deliberation", "Rapid Casting")
                ordered = sorted(
                    ranked.candidates, key=lambda c: (not c.name.startswith(easy), -c.dps_pct)
                )
                seen_families = set()
                for c in ordered:
                    family = c.gem_family or re.sub(r" [IVX]+$", "", c.name)
                    if (
                        c.dps_delta <= 0
                        or not c.replaces_gem
                        or c.replaces_gem not in supports
                        or c.already_socketed
                        or not c.attributes_met_after
                        or c.spirit_overflow
                        or c.costs_life_or_es
                        or not c.support_tier
                        or needs_ailments
                        and c.name.startswith("Elemental Focus")
                        or c.name.startswith("Rageforged")
                        and not (player.get("RageRegen") or 0) > 0
                        or c.lineage_conflict_skill
                        or family in seen_families
                        or any(
                            other != c.replaces_gem
                            and re.sub(r" [IVX]+$", "", other) == re.sub(r" [IVX]+$", "", c.name)
                            for other in supports
                        )
                        or abs(c.dps_before - baseline) > max(1, baseline * 0.001)
                    ):
                        continue
                    resolve_game_names((c.name, c.replaces_gem))
                    title = f"換輔助 · {tw_name(c.replaces_gem)} → {tw_name(c.name)}"
                    if re.search(r"Fork|Chain|Pierce|Scattershot", c.replaces_gem, re.I):
                        title += " · 單體試算，會失去原輔助的清怪覆蓋"
                    if c.name.startswith("Deliberation"):
                        title += " · 使用技能時移動較慢"
                    if c.name.startswith("Elemental Focus"):
                        title += " · 失去此技能造成元素異常的能力"
                    if c.name.startswith("Close Combat"):
                        title += " · 需靠近敵人，遠距離攻擊的增傷會降低"
                    if c.mana_per_second_after is not None:
                        title += f" · 耗魔 {c.mana_per_second_after:.0f}／秒"
                        if not c.mana_sustainable_after:
                            title += f"（回復 {c.mana_regen_after or 0:.0f}／秒）"
                    title += f" · 雕刻材料：{c.support_tier} 階以上未切割的輔助寶石 ×1"
                    support_cost[title] = (
                        c.name.startswith(("Elemental Focus", "Close Combat", "Rageforged")),
                        not c.mana_sustainable_after
                        and (c.mana_per_second_after or 0)
                        > player.get("ManaPerSecondCost", 0) + 0.01,
                        c.support_tier,
                    )
                    upgrades.append((title, baseline, c.dps_after))
                    seen_families.add(family)
                    shown += 1
                    if shown >= 3:
                        break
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
            from poe2brain.desktop_upgrades import weapon_swaps

            slot = "Weapon 1 Swap" if snap.get("weaponSet") == 2 else "Weapon 1"
            weapon = next((i for i in items if i.get("slot") == slot), None)
            item_node = root.find(f"./Items/Item[@id='{weapon['itemId']}']") if weapon else None
            if item_node is not None and item_node.text:
                original = item_node.text
                try:
                    for title, raw in weapon_swaps(weapon, original):
                        item_node.text = raw
                        upgrades.append((title, baseline, evaluate()))
                except (ValueError, OSError, RuntimeError) as exc:
                    notes.append(f"主武器比較未完成：{exc}")
                finally:
                    item_node.text = original
            # Restore the independent baseline before the global sensitivity probe.
            original_snapshot = reload_stats()
            original_mods = original_snapshot.get("config", {}).get("customMods", "")
            call("set_config", customMods=original_mods + "\n10% increased Attack Speed")
            reference_dps = _dps(call("get_character_snapshot")["stats"])
            if baseline and reference_dps > baseline:
                result["reference"] = (
                    f"數值參考 · 全域攻擊速度增加 10% → DPS {(reference_dps / baseline - 1):+.2%}"
                )
        upgrades[:] = sorted(
            (r for r in upgrades if r[2] > r[1]),
            key=lambda r: (
                2 if r[0].startswith("換主武器") else 1 if r[0].startswith(("天賦", "洗點")) else 0,
                -r[2],
            ),
        )
        result["order"] = []
        if player.get("SpiritUnreserved", 0) < 0 and fixes:
            result["order"].append("先修正精魂：" + fixes[0].title)
        for prefix, difficulty in (
            ("換輔助", "易"),
            ("天賦", "有可用點時"),
            ("洗點", "中"),
            ("換主武器", "難"),
        ):
            options = [r for r in upgrades if r[0].startswith(prefix)]
            if options:
                chosen = min(options, key=lambda r: support_cost.get(r[0], ()))
                short = chosen[0].split(" · ")[1]
                result["order"].append(
                    f"{difficulty} · {short}（{(chosen[2] / chosen[1] - 1):+.2%}）"
                )
        return present_skill(result)
