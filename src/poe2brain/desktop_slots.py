# SPDX-License-Identifier: GPL-3.0-only
"""Inspect imported builds and compare immutable snapshots or selected local files."""

from pathlib import Path

from poe2brain.config import get_cache_dir


def saved_slots():
    folder = get_cache_dir() / "pob_slots"
    files = (p for p in folder.glob("*.xml") if not p.name.startswith(".tmp_slot_"))
    return {p.stem: p for p in sorted(files, key=lambda p: p.name.casefold()) if p.is_file()}


def new_slot(slots):
    if "main" not in slots:
        return "main"
    if "ref" not in slots:
        return "ref"
    index = 2
    while f"ref-{index}" in slots:
        index += 1
    return f"ref-{index}"


def comparison_pair(slots, character="", imported="", previous=()):
    """Keep explicit selections, using only available sources for the initial pair."""

    def available(value):
        if not value or value in slots:
            return bool(value)
        path = Path(value)
        return path.suffix.lower() in (".xml", ".build") and path.is_file()

    left, right = (list(previous) + ["", ""])[:2]
    left = left if available(left) else ""
    right = right if available(right) else ""
    if imported in slots:
        if imported == "main":
            left = imported
        else:
            right = imported
            if left == right:
                left = ""
    if not right and not left and len(slots) == 1 and "main" not in slots:
        right = next(iter(slots))
    if not left:
        left = next((x for x in ("main", character, *slots) if x != right and available(x)), "")
    right = next((x for x in (right, "ref", *slots) if available(x) and x != left), "")
    if not right and left in slots and available(character) and Path(character) != slots[left]:
        return [character, left]
    return [left, right]


def comparison_files(values):
    return comparison_sources(values)


def comparison_sources(values, report=None):
    """Resolve disk sources, or the exact in-memory character report shown by the tree."""
    slots = saved_slots()
    paths = []
    for side, value in zip(("左側目前", "右側參考"), values, strict=True):
        value = value.strip()
        if report and value == report["label"]:
            paths.append(report)
            continue
        path = slots.get(value) or Path(value).expanduser()
        if not value or not path.is_file() or path.suffix.lower() not in (".xml", ".build"):
            raise ValueError(f"請為{side}構築選擇已匯入的槽位或本機存檔。")
        paths.append(path.resolve())
    if paths[0] == paths[1]:
        raise ValueError("兩側選了同一份構築，請更換其中一側。")
    return paths


def compare_builds(values, report=None, *, detailed=False):
    from poe2brain.desktop_tree import active_tree
    from poe2brain.knowledge.tw_passives import display_term
    from poe2brain.pob.bridge import Pob2Bridge, Pob2BridgeError
    from poe2brain.pob.service import BuildService

    sources = comparison_sources(values, report)
    names = [src.stem if isinstance(src, Path) else src["label"] for src in sources]
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        trees, captions, sides, exports = [], [], [], []
        for slot, src, name in zip(("main", "ref"), sources, names, strict=True):
            code = src.read_text(encoding="utf-8-sig") if isinstance(src, Path) else src["code"]
            stats = service.load_build(code, slot=slot)
            role = display_term(stats.ascendancy_name or stats.class_name or "")
            skill = display_term(stats.main_skill or "")
            captions.append(f"{name} · 等級 {stats.level} {role} · {skill}")
            xml = service.export_build(slot=slot, fmt="xml")
            exports.append(xml)
            trees.append(active_tree(xml))
            side = service.bridge.call(
                "get_character_snapshot",
                {
                    "slot": slot,
                    "includeItems": True,
                    "compareSkills": True,
                },
            )
            group = side["skills"]["mainSocketGroup"]
            if any(g["index"] == group and g["enabled"] for g in side["skills"]["socketGroups"]):
                details = [
                    ("damageParts", "get_skill_damage_parts", {"group": group}),
                    ("formula", "calc_breakdown", {"skillGroup": group, "query": "dps"}),
                ]
                if side["stats"].get("Minion"):
                    details.append(
                        ("minionParts", "get_skill_damage_parts", {"group": group, "minion": True})
                    )
                for key, method, params in details:
                    try:
                        result = service.bridge.call(method, {"slot": slot, **params})
                    except Pob2BridgeError as exc:
                        side.setdefault("detailErrors", {})[key] = str(exc)
                        continue
                    side[key] = result.get("formulaBreakdowns", []) if key == "formula" else result
            if detailed:
                from poe2brain.desktop_compare_data import inspect_sources

                side["treeVersion"] = trees[-1]["treeVersion"]
                inspect_sources(service, slot, side, group)
            sides.append(side)
        data = service.compare_slots(slot_a="main", slot_b="ref").model_dump(mode="json")
        if detailed:
            from poe2brain.desktop_gear_swaps import gear_swaps

            data["gear_swaps"] = gear_swaps(service, exports, sides)
        data.update(
            slot_a=names[0],
            slot_b=names[1],
            trees=trees,
            tree_captions=captions,
            comparison_sides=sides,
        )
        return data


def inspect_slot(slot, source=None):
    from poe2brain.desktop_character import source_path
    from poe2brain.desktop_tree import active_tree
    from poe2brain.knowledge.tw_passives import ensure_tree_terms
    from poe2brain.mcp_server import get_pob_slot_snapshot_path, save_pob_slot_snapshot
    from poe2brain.pob.bridge import Pob2Bridge
    from poe2brain.pob.service import BuildService

    path = get_pob_slot_snapshot_path(slot)
    if source is None and not path.is_file():
        raise ValueError(f"找不到已匯入的槽位「{slot}」。請選擇現有槽位或先匯入構築。")
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        local = source_path(source) if source is not None else path
        value = local.read_text(encoding="utf-8-sig") if local and local.is_file() else source
        stats = service.load_build(value, slot=slot)
        snapshot = service.bridge.call(
            "get_character_snapshot", {"slot": slot, "includeItems": True}
        )
        tree = active_tree(service.export_build(slot=slot, fmt="xml"))
        ensure_tree_terms(tree["treeVersion"])
        data = stats.model_dump(mode="json")
        data.update(
            slot=slot,
            snapshot_path=str(path),
            skills=snapshot["skills"],
            items=snapshot.get("items") or [],
            tree=tree,
        )
        if source is not None:
            save_pob_slot_snapshot(service, slot)
        return data
