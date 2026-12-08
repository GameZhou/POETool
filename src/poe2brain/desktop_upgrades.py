# SPDX-License-Identifier: GPL-3.0-only
"""Concrete, independently priced-in changes to the selected skill and weapon."""

import re
from collections import defaultdict

from poe2brain.crafting.equipped import _shape
from poe2brain.crafting.pool import ModPoolEngine, _extract_all_roll_bounds
from poe2brain.desktop_tree import geometry
from poe2brain.knowledge.tw_affixes import rolled_affix
from poe2brain.knowledge.tw_passives import ensure_tree_terms, mark_untranslated, passive_text
from poe2brain.pob.service import estimate_poe2_gold_respec


def passive_routes(service, root, baseline):
    if baseline <= 0:
        return []
    tree = root.find("Tree")
    spec = tree.findall("Spec")[int(tree.get("activeSpec", "1")) - 1]
    version = spec.get("treeVersion", "")
    ensure_tree_terms(version)
    nodes, _, edges = geometry(version)
    allocated = {int(i) for i in spec.get("nodes", "").split(",") if i}
    specialized = {
        int(i)
        for block in spec.findall("*")
        if block.tag.startswith("WeaponSet")
        for i in block.get("nodes", "").split(",")
        if i
    }
    neighbours = defaultdict(set)
    for a, b in edges:
        neighbours[a].add(b)
        neighbours[b].add(a)

    def label(n):
        return f"{passive_text(version, n, nodes[n]['name'])[0]} #{n}"

    def metric(snapshot):
        return snapshot.get("CombinedDPS") or snapshot.get("TotalDPS") or 0

    def comparable(d):
        return abs(metric(d["before"]) - baseline) <= max(1, baseline * 0.001)

    candidates = service.rank_passive_upgrades(stat="CombinedDPS", max_path_dist=3, top_n=4)
    level = int(root.find("Build").get("level", "1"))
    # Only ordinary terminal nodes can be refunded, independent of either weapon set.
    leaves = []
    for n in sorted(allocated - specialized):
        node = nodes.get(n, {})
        if (
            not node.get("stats")
            or node.get("ascendancyName")
            or node.get("isJewelSocket")
            or node.get("isKeystone")
            or node.get("isMastery")
            or node.get("isAttribute")
            or len(neighbours[n] & allocated) != 1
        ):
            continue
        d = service.diff_passive_nodes(remove_node_ids=[n], include_dependents=True)
        if comparable(d) and [r["id"] for r in d["removedNodes"]] == [n]:
            leaves.append(
                (round(metric(d["after"]) / baseline, 5), d["after"].get("TotalEHP", 0), n)
            )
    leaves.sort(reverse=True)
    rows = []
    for candidate in candidates:
        new = candidate.path_node_ids
        if not new or not all(n in nodes for n in new) or candidate.node_id not in new:
            continue
        # PoB's path array starts at the target; display it from the connected end.
        order = list(reversed(new)) if new[0] == candidate.node_id else list(new)
        path = " → ".join(label(n) for n in order)
        add = service.diff_passive_nodes(add_node_ids=new)
        if not comparable(add) or metric(add["after"]) <= baseline:
            continue
        rows.append(
            (f"天賦 · 配置 {path} · 需 {len(new)} 個可用點", baseline, metric(add["after"]))
        )
        refund = [n for _, _, n in leaves if not neighbours[n].intersection(new)][: len(new)]
        if len(refund) != len(new):
            continue
        swap = service.diff_passive_nodes(
            add_node_ids=new, remove_node_ids=refund, include_dependents=True
        )
        after = swap["after"]
        if (
            swap["netPointDelta"]
            or {r["id"] for r in swap["removedNodes"]} != set(refund)
            or metric(after) <= baseline
            or not comparable(swap)
            or any(
                after.get(stat, 0) < after.get("Req" + stat, 0) for stat in ("Str", "Dex", "Int")
            )
        ):
            continue
        before = swap["before"]
        ehp = after.get("TotalEHP", 0) - before.get("TotalEHP", 0)
        fee = estimate_poe2_gold_respec(level, refunded_passives=len(refund)).total_gold_cost
        rows.append(
            (
                f"洗點 · 退還 {'、'.join(label(n) for n in refund)} → 配置 {path}"
                f" · 約 {fee:,} 金幣，淨用點 0，有效生命 {ehp:+,.0f}",
                baseline,
                metric(after),
            )
        )
    return rows


def weapon_swaps(item, raw):
    """Replace one complete natural suffix. Never mutate the original PoB item."""
    if not item or item.get("rarity") != "RARE" or not item.get("itemLevel"):
        return
    explicit = [m for m in item.get("mods", ()) if m["kind"] == "explicit"]
    with ModPoolEngine() as pool:
        base = pool.resolve_base(item["baseName"])
        mods = [
            m
            for m in pool.get_mod_tiers(base.poe2db_slug, source_pool="normal")
            if m.required_level <= item["itemLevel"] and m.weight > 0
        ]
    speed = [
        m
        for m in mods
        if m.affix_side == "suffix" and _shape(m.stat_text) == _shape("17% increased Attack Speed")
    ]
    if not speed:
        return
    target = min(speed, key=lambda m: m.display_tier)
    match = re.fullmatch(r"\((\d+)-(\d+)\)% increased Attack Speed", target.stat_text)
    if not match:
        return
    roll = int(match[2])
    target_line = f"{roll}% increased Attack Speed"
    current_speed = [m for m in explicit if _shape(m["text"]) == _shape(target_line)]
    # A hybrid speed modifier, or source ambiguity, requires a different comparison.
    if any("attack speed" in m["text"].lower() and m not in current_speed for m in explicit):
        return
    lines = raw.splitlines()
    header = next((i for i, s in enumerate(lines) if s.startswith("Implicits: ")), None)
    if header is None:
        return
    start = header + 1 + int(lines[header].split()[-1])

    def matches(pattern, actual):
        if _shape(pattern) != _shape(actual):
            return False
        bounds, rolls = _extract_all_roll_bounds(pattern), _extract_all_roll_bounds(actual)
        return len(bounds) == len(rolls) and all(
            lo <= v <= hi for (lo, hi), (v, _) in zip(bounds, rolls, strict=True)
        )

    hybrid_lines = set()
    for mod in mods:
        group = mod.stat_text.splitlines()
        if len(group) < 2:
            continue
        for i in range(start, len(lines) - len(group) + 1):
            if all(matches(pattern, lines[i + j]) for j, pattern in enumerate(group)):
                hybrid_lines.update(range(i, i + len(group)))
    for worn in current_speed or explicit:
        line = worn["text"]
        if worn.get("fractured") or worn.get("desecrated") or worn.get("unparsed"):
            continue
        shape = _shape(line)
        possible = [m for m in mods if _shape(m.stat_text) == shape and matches(m.stat_text, line)]
        if not possible or any(m.affix_side != "suffix" for m in possible):
            continue
        if current_speed and int(re.search(r"\d+", line)[0]) >= roll:
            continue
        positions = [i for i in range(start, len(lines)) if lines[i] == line]
        if len(positions) != 1 or positions[0] in hybrid_lines:
            continue
        changed = list(lines)
        changed[positions[0]] = target_line
        old = mark_untranslated(rolled_affix(line))
        locked = (
            item.get("corrupted")
            or item.get("mirrored")
            or item.get("sanctified")
            or any(s in ("Corrupted", "Twice Corrupted", "Mirrored", "Sanctified") for s in lines)
        )
        cost = (
            "原件已鎖定，需另購符合條件的成品"
            if locked
            else "需取得同基底成品或重做後綴，隨機製作可能損失其他詞綴"
        )
        yield (
            (
                f"換主武器 · {old} → {roll}% 攻擊速度（T{target.display_tier}）"
                f" · {cost}；按其餘詞綴相同試算，價格未估"
            ),
            "\n".join(changed),
        )
