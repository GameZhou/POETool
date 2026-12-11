# SPDX-License-Identifier: GPL-3.0-only
"""Presentation adapters for the offline workshop. Saved reports keep their original schema."""

import json
import os
import subprocess
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from poe2brain.config import REPO_ROOT
from poe2brain.desktop_character import load_character_report
from poe2brain.desktop_results import _affix, _slot_name, term
from poe2brain.knowledge.tw_passives import passive_text

SAMPLE = REPO_ROOT / "benchmarks" / "fixtures" / "amazon_ice_shot_0_5_5.xml"
GUIDE = REPO_ROOT / "docs/zh/WORKSHOP_GUIDE.txt"
if not SAMPLE.is_file():
    SAMPLE = Path(__file__).with_name("_desktop") / SAMPLE.name
if not GUIDE.is_file():
    GUIDE = Path(__file__).with_name("_desktop") / GUIDE.name
REPORT_SLOT = "目前角色快照"


def traditional(text):
    """Localize legacy UI sentences on Windows, after domain names have been resolved."""
    if os.name == "nt" and isinstance(text, str) and not text.isascii():
        import ctypes

        buf = ctypes.create_unicode_buffer(len(text) * 2 + 1)
        if ctypes.windll.kernel32.LCMapStringW(0x0404, 0x04000000, text, -1, buf, len(buf)):
            return buf.value
    return text


def present_lines(lines):
    return [[kind, traditional(text)] for kind, text in lines]


def present_snapshot(snapshot):
    if not snapshot:
        return None
    report = snapshot["report"]
    previous = report.get("previous_stats") or {}
    audit = report.get("audit") or {}
    legacy = audit.get("sustainable_pinnacle_stats") or {}
    identity = report.get("identity") or legacy
    scenarios = dict(report.get("scenarios") or {})
    if not scenarios:
        names = {
            "combined_dps": "CombinedDPS",
            "total_ehp": "TotalEHP",
            "life": "Life",
            "energy_shield": "EnergyShield",
            "evade_chance": "EvadeChance",
            "effective_block_chance": "EffectiveBlockChance",
            "crit_chance": "CritChance",
            "spirit_total": "Spirit",
            "spirit_reserved": "SpiritReserved",
            "spirit_unreserved": "SpiritUnreserved",
            "mana_regen": "ManaRegenRecovery",
            "mana_per_second_cost": "ManaPerSecondCost",
            "es_recharge": "EnergyShieldRecharge",
            "chaos_immune": "ChaosInoculation",
        }
        for prefix, key in (
            ("phys", "Physical"),
            ("fire", "Fire"),
            ("cold", "Cold"),
            ("lightning", "Lightning"),
            ("chaos", "Chaos"),
        ):
            names[prefix + "_max_hit"] = key + "MaximumHitTaken"
            names[prefix + "_resist"] = key + "Resist"
        if legacy:
            scenarios["boss"] = {"stats": {names[k]: v for k, v in legacy.items() if k in names}}
        if report.get("saved"):
            scenarios["configured"] = {"stats": report["saved"]}

    suggestions = report.get("suggestions") or {}
    ranked = {r["slot"]: r for r in suggestions.get("affixes", [])}
    gear = []
    for item in report.get("items", []):
        rank = ranked.get(item["slot"], {})
        gear.append(
            dict(
                **item,
                slotName=_slot_name(item["slot"]),
                base=term(item["baseName"]),
                titleName=(
                    term(item["title"]) if item.get("rarity") == "UNIQUE" else item.get("title")
                ),
                affixes=[dict(m, label=_affix(m["text"])) for m in item.get("mods", [])],
                sockets=[term(r) for r in item.get("runes", [])],
                priorities=[
                    suggestions.get("affix_names", {}).get(m) or _affix(m)
                    for m in rank.get("mods", [])
                ],
            )
        )
    actions = []
    for row in suggestions.get("supports", [])[:1]:
        actions.append(["輔助寶石", term(row["name"]), f"每秒傷害 {row['dps_pct']:+.1f}%"])
    for item in gear:
        if item["priorities"]:
            actions.append(["裝備詞綴", item["slotName"], item["priorities"][0]])
            break
    for metric, label in (("FullDPS", "每秒傷害"), ("TotalEHP", "有效生命")):
        rows = suggestions.get("passives", {}).get(metric, [])
        if rows:
            r = rows[0]
            name, _ = passive_text(report.get("tree_version", "0_5"), r["node_id"], r["name"])
            actions.append(
                ["天賦", name, f"{r['path_dist']} 點 · {label} {r['full_path_pct']:+.1f}%"]
            )
    return {
        "updated": snapshot["updated_at"],
        "source": snapshot["source"],
        "name": report["name"],
        "role": term(identity.get("ascendancy_name") or identity.get("class_name") or ""),
        "level": identity.get("level"),
        "scenarios": scenarios,
        "gear": gear,
        "groups": (report.get("skill_analysis") or {}).get("groups", []),
        "actions": actions[:3],
        "previous": previous,
    }


@lru_cache(maxsize=4)
def tree_geometry(version):
    from poe2brain.desktop_tree import geometry

    nodes, xy, edges = geometry(version)
    rows = []
    for i, n in nodes.items():
        name, effects = passive_text(version, i, n.get("name", ""), n.get("stats") or ())
        rows.append(
            [i, *xy[i], name, effects, 2 if n.get("isKeystone") else int(bool(n.get("isNotable")))]
        )
    return {"nodes": rows, "edges": edges}


@lru_cache(maxsize=1)
def catalogue():
    from poe2brain.toolbox_data import Catalogue

    return Catalogue()


def tool_data(params):
    from poe2brain.desktop_release import SNAPSHOT
    from poe2brain.toolbox_data import SIDES, label, priorities

    tab = params.get("tab", "groups")
    if tab == "release":
        return json.loads(SNAPSHOT.read_bytes())
    data = catalogue()
    if tab == "groups":
        return sorted([[k, data.name(k)] for k in data.groups], key=lambda x: x[1])
    if tab == "gems":
        return [
            [*names, "主動技能" if kind == "Skill_Gems" else "輔助技能", slug]
            for kind, rows in data.gems.items()
            for slug, names in rows.items()
        ]
    if tab == "translate":
        return data.translate(params.get("text", ""))
    slug = params.get("group", "Bows")
    group = data.groups[slug]
    if tab == "bases":
        return [
            [key, *names, " · ".join(group["properties"].get(key, [[], [], []])[1])]
            for key, names in group["bases"].items()
        ]
    if tab == "recommend":
        return [
            [label(row[6], 1), f"T{tier}", row[2], SIDES.get(f.side, "")]
            for f, tiers in priorities(data, slug, "依部位", base_key=params.get("base", ""))
            for tier, row in tiers
        ]
    if tab in ("affixes", "chips"):
        lang = int(params.get("lang", 1))
        return [
            {
                "name": f.text(lang),
                "side": SIDES.get(f.side, ""),
                "pool": label(group["pools"][f.pool], lang),
                "tiers": [[tier, row[2], row[3], label(row[6], lang)] for tier, row in f.tiers()],
            }
            for f in data.families(slug)
        ]
    raise ValueError("未知的資料分類")


def craft_pool(params):
    from poe2brain.crafting.workshop import WorkshopPool, mod_label_parts
    from poe2brain.desktop_crafting import search_text
    from poe2brain.toolbox_data import shape

    with WorkshopPool() as pool:
        bases = pool.bases()
        if not params.get("base"):
            return sorted(
                [[k, term(b.name), b.name, search_text(term(b.name))] for k, b in bases.items()],
                key=lambda a: a[1],
            )
        base = bases[params["base"]]
        level = int(params.get("ilvl", 82))
        if not 1 <= level <= 100:
            raise ValueError("物品等級須介於 1 至 100。")
        mods = pool.options(base, level)
        picked = [mods[k] for k in params.get("selected", "").split(",") if k in mods]
        if picked:
            eligible = {}
            for key, mod in mods.items():
                try:
                    pool.compatible(base, [*picked, mod])
                except ValueError:
                    continue
                eligible[key] = mod
            mods = eligible
        if params.get("ids_only") == "1":
            return list(mods)

        options = []
        types = {}
        for mod in sorted(mods.values(), key=lambda m: (m.source_pool != "normal", m.display_tier)):
            parts = mod_label_parts(mod)
            name = " · ".join(filter(None, parts))
            side = mod.affix_side.value
            options.append([mod.mod_id, name, side, search_text(name), mod.stat_text])
            family = (side, mod.source_pool, mod.mod_type, mod.family_id, mod.currency_name)
            if family not in types:
                caption = craft_type_name(mod, shape(parts[1]))
                caption = " · ".join(filter(None, (caption, parts[3])))
                types[family] = dict(name=caption, side=side, search=search_text(caption), tiers=[])
            types[family]["tiers"].append([mod.display_tier, mod.mod_id])
        result = dict(
            caps=[base.max_prefixes, base.max_suffixes], options=options, types=list(types.values())
        )
        if slot := params.get("slot"):
            from poe2brain.crafting.equipped import _start

            snapshot = load_character_report()
            item = next(i for i in snapshot["report"]["items"] if i["slot"] == slot)
            if item["baseName"] != base.name:
                raise ValueError("裝備基底不符，請重新選擇。")
            state, reason = _start(pool, base, item, level)
            initial = [None] * 6
            for side, offset in (("prefix", 0), ("suffix", 3)):
                for n, mod in enumerate(m for m in state.mods if m.affix_side == side):
                    initial[offset + n] = mod.mod_id
            result.update(
                initial=initial,
                rarity=state.rarity.value,
                reason=traditional(reason),
                fractured=next((m.mod_id for m in state.mods if m.fractured), None),
                desecrated=next((m.mod_id for m in state.mods if m.is_desecrated), None),
            )
        return result


def craft_type_name(mod, caption):
    # Some essence descriptions list every possible outcome under the same text.
    if mod.currency_name:
        specific = {
            "LocalArmourAndEnergyShield": "增加 #% 護甲與能量護盾",
            "LocalArmourAndEvasion": "增加 #% 護甲與閃避值",
            "LocalEvasionAndEnergyShield": "增加 #% 閃避值與能量護盾",
            "LocalEnergyShieldPercent": "增加 #% 能量護盾",
            "LocalEvasionRatingIncreasePercent": "增加 #% 閃避值",
            "LocalPhysicalDamageReductionRatingPercent": "增加 #% 護甲",
            "PercentageStrength": "增加 #% 力量",
            "PercentageDexterity": "增加 #% 敏捷",
            "PercentageIntelligence": "增加 #% 智慧",
        }
        return specific.get(mod.mod_type, caption)
    # These ladders change wording between tiers.
    return {"AdditionalAmmo": "額外裝填弩箭", "JewelRadiusLargerRadius": "擴大珠寶範圍"}.get(
        mod.mod_type, caption
    )


def comparison(params, report):
    from poe2brain.desktop_compare_data import (
        calculation_groups,
        config_groups,
        equipment_groups,
        provenance_comparison,
        skill_groups,
    )
    from poe2brain.desktop_market import market_items
    from poe2brain.desktop_slots import compare_builds

    code = (report.get("skill_analysis") or {}).get("code") or report.get("equipment_build_code")
    current = {"label": REPORT_SLOT, "code": code} if code else None
    data = compare_builds(params["pair"], current, detailed=True)
    sides = data["comparison_sides"]
    return dict(
        captions=data["tree_captions"],
        trees=data["trees"],
        gold=data["respec_estimate"]["total_gold_cost"],
        stats=[s["stats"] for s in sides],
        scenarios=[s.get("scenarios", {}) for s in sides],
        errors=[s.get("detailErrors", {}) for s in sides],
        calculations=[asdict(g) for g in calculation_groups(*sides)],
        equipment=[asdict(g) for g in equipment_groups(*sides) + skill_groups(*sides)],
        marketItems=[market_items(s) for s in sides],
        gearSwaps=data["gear_swaps"],
        conditions=[asdict(g) for g in config_groups(*sides)],
        provenance=provenance_comparison(*sides),
    )


def open_editor(source):
    from poe2brain.desktop_character import (
        character_settings,
        editor_command,
        find_launcher,
        import_character_xml,
        save_import_for_editing,
        source_path,
    )
    from poe2brain.desktop_poecharm import invoke_poecharm_start, is_poecharm, poecharm_environment

    settings = character_settings()
    launcher = find_launcher(settings.get("directory", ""), settings.get("launcher", ""))
    path = source_path(source) if source else None
    if source and (not path or path.suffix.lower() != ".xml"):
        path = save_import_for_editing(import_character_xml(source))
    if not path and not launcher:
        raise ValueError("請選擇 PoB2 編輯器。")
    cmd = editor_command(launcher, path)
    charm = is_poecharm(launcher)
    proc = subprocess.Popen(
        cmd,
        cwd=Path(cmd[0]).parent,
        env=poecharm_environment(path) if charm and path else None,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if charm:
        invoke_poecharm_start(proc.pid)
    return {"opened": True}


TASKS = {
    "character/analyse",
    "character/open-pob",
    "skill/detail",
    "priorities/rank",
    "gear/equipped-plan",
    "gear/budget-craft",
    "compare/import-slot",
    "compare/run",
    "craft/calculate",
    "craft/follow",
    "craft/sync",
    "tools/test",
    "update/check",
    "update/install",
}


def material_estimate(units):
    """Use one dated local exchange snapshot. Missing prices never count as zero."""
    import math

    from poe2brain.config import get_http_cache_dir
    from poe2brain.http import _read_cache_envelope

    if not units:
        return None
    quotes = []
    for path in get_http_cache_dir().glob("desktop*quotes*.json"):
        cached = _read_cache_envelope(path)
        if cached and isinstance(cached[1], dict) and cached[1].get("prices"):
            quotes.append(cached)
    if not quotes:
        return None
    _, snapshot = max(quotes, key=lambda q: q[0])
    prices = snapshot["prices"]

    def quoted(name):
        v = prices.get(name)
        return isinstance(v, (int, float)) and math.isfinite(v) and v > 0

    if not all(quoted(k) for k in units):
        return None
    total = sum(amount * prices[k] for k, amount in units.items())
    return {
        "league": snapshot.get("league", ""),
        "date": snapshot.get("fetched_at", "")[:10],
        "ex": total,
        "div": total / prices["Divine Orb"] if quoted("Divine Orb") else None,
    }


def run_task(task, p):
    from poe2brain.desktop_character import analyse_character

    snap = load_character_report()
    report = (snap or {}).get("report", {})
    if task == "character/analyse":
        result = analyse_character(p["source"])
        if result.get("calculation_error"):
            raise ValueError(result["calculation_error"])
        if snap and snap["source"] == p["source"]:
            result["previous_stats"] = report.get("audit", {}).get("sustainable_pinnacle_stats", {})
        return result
    if task == "character/open-pob":
        return open_editor(p.get("source", ""))
    if task == "compare/import-slot":
        from poe2brain.desktop_slots import inspect_slot, new_slot, saved_slots

        return {"slot": inspect_slot(new_slot(saved_slots()), p["source"])["slot"]}
    if task == "compare/run":
        return comparison(p, report)
    if task == "skill/detail":
        from poe2brain.desktop_skill_data import skill_detail

        return skill_detail(report["skill_analysis"]["code"], int(p["group"]))
    if task == "priorities/rank":
        from poe2brain.desktop_priorities import priorities

        data = priorities(
            report,
            "清图" if p["mode"] == "mapping" else "打首领",
            int(p["points"]),
            structured=True,
        )
        for option in data["options"]:
            for key in ("title", "detail"):
                option[key] = traditional(option[key])
        data["notes"] = [traditional(n) for n in data["notes"]]
        return data
    if task.startswith("gear/"):
        item = next(i for i in report["items"] if i["slot"] == p["slot"])
        if task == "gear/equipped-plan":
            from poe2brain.crafting.equipped import equipped_plan
            from poe2brain.desktop_results import equipped_sections

            suggest = report.get("suggestions", {})
            rank = next((r for r in suggest.get("affixes", []) if r["slot"] == p["slot"]), {})
            plan = equipped_plan(item, rank, report["equipment_build_code"], materials_only=True)
            return present_lines(equipped_sections(item, plan, suggest.get("affix_names", {})))
        from poe2brain.crafting.affordable import recommend
        from poe2brain.desktop_guidance import budget_lines

        count = int(p["count"])
        if count < 1:
            raise ValueError("試作次數至少為 1。")
        plan = recommend(report, item, count, keep_sockets=p["keep"], materials_only=True)
        return {
            "lines": present_lines(budget_lines(plan, item)),
            "follow": plan if "cap" in plan else None,
        }
    if task == "craft/calculate":
        from poe2brain.crafting.workshop import calculate
        from poe2brain.desktop_results import craft_sections, initial_upgrade_sections

        p["materials_only"] = True
        if p["mode"] == "initial_upgrade":
            p["code"] = report.get("equipment_build_code")
        result = calculate(p)
        lines = (
            initial_upgrade_sections(result)
            if result.get("initial_upgrade")
            else craft_sections(result)
        )
        return {
            "lines": present_lines(lines),
            "targets": result.get("targets", []),
            "follow": result.get("follow"),
            "routes": result.get("routes", []),
            "source": result.get("source") if result.get("site_data") else None,
            "units": {term(k): v for k, v in (result.get("units") or {}).items()},
            "estimate": material_estimate(result.get("units")),
        }
    if task == "craft/follow":
        from poe2brain.crafting.follow import assess
        from poe2brain.desktop_guidance import follow_lines

        res = assess(p["session"], p["text"], None, attempts=int(p.get("attempts", 0)))
        return present_lines(follow_lines(res, None, None, materials_only=True))
    if task == "craft/sync":
        from poe2brain.knowledge.crafting_sources import sync

        return sync()
    if task == "tools/test":
        from poe2brain.toolbox_regex import test_search

        return test_search(p["pattern"], p["sample"])
    if task in ("update/check", "update/install") and os.environ.get("WORKSHOP_ROOT"):
        import workshop_update

        root = Path(os.environ["WORKSHOP_ROOT"])
        manifest = workshop_update.check(root)
        changes = (
            workshop_update.changed(root, manifest)
            if manifest["version"] > workshop_update.read_state(root)["version"]
            else []
        )
        if changes and task == "update/install":
            workshop_update.install(root, manifest, lambda *_: None)
        return {"version": manifest["version"], "changed": changes}
    raise ValueError("無法執行此作業。")
