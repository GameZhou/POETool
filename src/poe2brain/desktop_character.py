# SPDX-License-Identifier: GPL-3.0-only
"""Select a local PoB2 save and analyse its contents in an isolated engine."""

import hashlib
import itertools
import json
import math
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from poe2brain.config import get_cache_dir, get_pob2_paths
from poe2brain.desktop_poecharm import is_poecharm, prepare_poecharm
from poe2brain.desktop_progress import report_stage
from poe2brain.desktop_rules import character_report_path, rules_label
from poe2brain.pob.local_sync import candidate_local_pob2_build_dirs

SCENARIOS = {
    "configured": "依存檔配置重算",
    "mapping": "清圖 · 一般敵人",
    "boss": "頭目 · 穩定配置",
}
DAMAGE_TYPES = ("Physical", "Fire", "Cold", "Lightning", "Chaos")


def _scenario(snapshot):
    stats = snapshot["stats"]
    actor = stats
    actor_label = "角色"
    if stats.get("Minion", {}).get("CombinedDPS", 0) > stats["CombinedDPS"]:
        actor = stats["Minion"]
        actor_label = "召喚物"
    crit = actor.get("CritChance", 0) / 100
    hit_types = {
        kind: actor.get(kind + "HitAverage", 0) * (1 - crit)
        + actor.get(kind + "CritAverage", 0) * crit
        for kind in DAMAGE_TYPES
    }
    return {
        "boss_preset": snapshot["config"]["input"].get("enemyIsBoss") or "None",
        "stats": stats,
        "actor": actor_label,
        "damage": actor,
        "hit_types": hit_types,
    }


def _shield_upgrade(service, items):
    from poe2brain.knowledge.service import KnowledgeService

    # Re-roll an existing flat ES prefix, keeping every other line as-is.
    pattern = r"\+(\d+) to maximum Energy Shield"
    candidates = []
    for item in items:
        if item["slot"] not in ("Body Armour", "Helmet") or item.get("corrupted"):
            continue
        flat = [
            m["text"]
            for m in item.get("mods", [])
            if m["kind"] == "explicit" and re.fullmatch(pattern, m["text"])
        ]
        if len(flat) != 1 or not item.get("itemLevel") or item["rarity"] != "RARE":
            continue
        base = KnowledgeService().inspect_base_item(item["baseName"], ilvl=item["itemLevel"])
        targets = [
            re.fullmatch(r"\+\((\d+)-(\d+)\) to maximum Energy Shield", prefix.stat_text)
            for prefix in base.top_prefixes
            if prefix.required_level <= item["itemLevel"]
        ]
        values = re.fullmatch(pattern, flat[0])
        top = next((int(match[2]) for match in targets if match), 0)
        if top <= int(values[1]):
            continue
        target = f"+{top} to maximum Energy Shield"
        result = service.what_if(
            edit_slot=item["slot"], remove_mod_substrings=flat, add_mod_lines=[target]
        )
        candidates.append(
            {
                "slot": item["slot"],
                "base": item["baseName"],
                "from": flat[0],
                "to": target,
                "es_before": result.baseline_stats.energy_shield,
                "es_after": result.after_stats.energy_shield,
                "phys_before": result.baseline_stats.phys_max_hit,
                "phys_after": result.after_stats.phys_max_hit,
                "ehp_before": result.baseline_stats.total_ehp,
                "ehp_after": result.after_stats.total_ehp,
            }
        )
    return max(candidates, key=lambda row: row["phys_after"] - row["phys_before"], default=None)


def _affix_names(affixes):
    from poe2brain.crafting.workshop import roll_numbers, translations
    from poe2brain.knowledge.db import GamedataDB

    # Trade descriptions use placeholders; PoE2DB indexes the same mods by tier ID.
    wanted = {
        label.removesuffix(" (Local)").casefold(): label for row in affixes for label in row["mods"]
    }
    localized = translations().get("normal_by_id", {})
    if not localized or not wanted:
        return {}
    roll = re.compile(r"\([\d.]+[-—][\d.]+\)|\d+(?:\.\d+)?")
    matches = {}
    db = GamedataDB(auto_sync=False)
    try:
        for key, english in db.query_all(
            "SELECT DISTINCT mod_id, stat_text FROM mod_tiers WHERE source_pool='normal'"
        ):
            label = wanted.get(roll.sub("#", english).replace("+#", "#").casefold())
            chinese = localized.get(key, {}).get("text")
            if label and chinese and roll_numbers(english) == roll_numbers(chinese):
                matches.setdefault(label, set()).add(roll.sub("#", chinese))
    except (sqlite3.Error, OSError):
        return {}
    finally:
        db.close()
    return {label: next(iter(names)) for label, names in matches.items() if len(names) == 1}


def _additional_details(service, report):
    from poe2brain.desktop_skill_data import make_analysis
    from poe2brain.desktop_tree import active_tree
    from poe2brain.knowledge.tw_names import tw_name
    from poe2brain.knowledge.tw_passives import ensure_tree_terms

    bridge = service.bridge
    report_stage(1, 6, "分析技能與裝備")
    if bridge.call("reconcile_amulet_mount", {"slot": "main"})["merged"]:
        report["amulet_mount_reconciled"] = True
    configured = bridge.call(
        "get_character_snapshot", {"slot": "main", "includeItems": True, "compareSkills": True}
    )
    report["items"] = configured.get("items") or []
    report["tree_version"] = active_tree(service.export_build(fmt="xml"))["treeVersion"]
    ensure_tree_terms(report["tree_version"])
    report["skills"] = configured["skills"]
    report["scenarios"] = {"configured": _scenario(configured)}
    identity = report.get("identity") or {}
    role = identity.get("ascendancy_name") or identity.get("class_name")
    caption = " · ".join(
        part
        for part in (
            f"等級 {identity['level']}" if identity.get("level") else "",
            tw_name(role) if role else report["name"],
            "存檔設定",
        )
        if part
    )
    errors = report["detail_errors"] = {}
    try:
        report["skill_analysis"] = make_analysis(service, configured, caption)
    except (ValueError, RuntimeError) as exc:
        errors["skill_analysis"] = str(exc)
    # The worker owns this engine. It can apply the audit in-memory without persisting a slot.
    report_stage(2, 6, "模擬首領與清圖")
    report["audit"] = json.loads(service.audit_build(apply_dewater=True).model_dump_json())
    boss = bridge.call("get_character_snapshot", {"slot": "main", "compareSkills": True})
    report["scenarios"]["boss"] = _scenario(boss)
    report["skill_comparison"] = boss.get("skillStats") or []
    if boss.get("leadingSkill"):
        top = boss["leadingSkill"]
        report["leading_skill"] = {
            "name": top["name"],
            **_scenario({"stats": top["stats"], "config": boss["config"]}),
        }
    try:
        service.clone_slot("main", "workshop_mapping", activate=False)
        bridge.call(
            "set_config",
            {
                "slot": "workshop_mapping",
                "values": {"enemyIsBoss": "None", "presetBossSkills": "None"},
                "resetKeys": ["conditionKilledRecently", "conditionCritRecently"],
            },
        )
        report["scenarios"]["mapping"] = _scenario(
            bridge.call("get_character_snapshot", {"slot": "workshop_mapping"})
        )
    except Exception as exc:
        errors["mapping"] = str(exc)

    suggestions = report["suggestions"] = {}
    report_stage(3, 6, "比較精魂與輔助寶石")
    try:
        reserve = bridge.call("probe_character_reservations", {"slot": "main"})
        suggestions["reservation"] = reserve.get("candidates") or []
    except Exception as exc:
        errors["reservation"] = str(exc)

    try:
        group = boss["skills"]["mainSocketGroup"]
        if report["scenarios"]["boss"]["damage"]["EffectiveDPS"] > 0:
            ranking = service.rank_support_gems(
                group_index=group, best_swap=True, exclude_lineage_conflicts=True, top_n=0
            )
            candidates = [
                c
                for c in ranking.candidates
                if c.dps_delta > 0
                and not c.already_socketed
                and c.attributes_met_after
                and not c.spirit_overflow
                and not c.lineage_conflict_skill
                and not c.costs_life_or_es
            ]
            ordinary = next((c for c in candidates if not c.is_lineage), None)
            selected = [ordinary] if ordinary else []
            if candidates and candidates[0].is_lineage:
                selected.append(candidates[0])
            suggestions["supports"] = [c.model_dump() for c in selected]
            current_cost = boss["stats"]["ManaPerSecondCost"]
            if current_cost > boss["stats"]["ManaRegenRecovery"]:
                efficient = [
                    c
                    for c in candidates
                    if not c.is_lineage
                    and c.mana_per_second_after is not None
                    and c.mana_per_second_after < current_cost
                ]
                best = min(efficient, key=lambda c: c.mana_per_second_after, default=None)
                if best:
                    suggestions["efficient_support"] = best.model_dump()
    except Exception as exc:
        errors["supports"] = str(exc)

    report_stage(4, 6, "比較護盾與天賦")
    try:
        suggestions["shield"] = _shield_upgrade(service, report["items"])
    except Exception as exc:
        errors["shield"] = str(exc)

    for metric in ("FullDPS", "TotalEHP"):
        try:
            nodes = service.rank_passive_upgrades(stat=metric, max_path_dist=5, top_n=2)
            suggestions.setdefault("passives", {})[metric] = [
                n.model_dump() for n in nodes if n.full_path_delta > 0
            ]
        except Exception as exc:
            errors[metric] = str(exc)

    report_stage(5, 6, "計算裝備詞綴權重")
    affixes = suggestions["affixes"] = []
    suffix = " Swap" if boss.get("weaponSet") == 2 else ""
    for item in report["items"]:
        slot = item["slot"]
        if slot in (
            "Weapon 1" + suffix,
            "Weapon 2" + suffix,
            "Ring 1",
            "Ring 2",
            "Amulet",
            "Gloves",
        ):
            metric = "FullDPS"
        elif slot in ("Body Armour", "Helmet", "Boots", "Belt") or slot.startswith(
            ("Charm ", "Flask ")
        ):
            metric = "TotalEHP"
        elif slot.startswith("Jewel "):
            metric = "FullDPS"
        else:
            continue
        try:
            ranking = service.compute_slot_trade_weights(slot, metric=metric, top_n=40)
            options = [
                w
                for w in ranking.weights
                if w.weight > 0 and w.stat_id.startswith("explicit.") and w.stat_label != w.stat_id
            ]
            affixes.append(
                {
                    "slot": slot,
                    "base": item["baseName"],
                    "metric": metric,
                    "mods": [w.stat_label for w in options[:3]],
                    "craft_weights": {w.stat_label: w.weight for w in options},
                }
            )
        except Exception as exc:
            errors[slot] = str(exc)
    suggestions["affix_names"] = _affix_names(affixes)
    report["equipment_build_code"] = service.export_build(fmt="code")


def _valid_character_snapshot(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("version") != 1:
        return False
    report = snapshot.get("report")
    if not isinstance(report, dict) or report.get("error") or report.get("calculation_error"):
        return False
    audit = report.get("audit")
    return (
        isinstance(snapshot.get("source"), str)
        and bool(snapshot["source"].strip())
        and isinstance(snapshot.get("updated_at"), str)
        and isinstance(report.get("engine_patch"), str)
        and bool(report["engine_patch"])
        and isinstance(report.get("name"), str)
        and isinstance(report.get("saved"), dict)
        and isinstance(audit, dict)
        and isinstance(audit.get("raw_stats"), dict)
        and isinstance(audit.get("sustainable_pinnacle_stats"), dict)
        and isinstance(audit.get("stripped_flags"), list)
        and isinstance(audit.get("hc_rip_risks"), list)
        and isinstance(report.get("equipment_build_code"), str)
    )


def load_character_report():
    path = character_report_path()
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        if _valid_character_snapshot(snapshot):
            datetime.fromisoformat(snapshot["updated_at"])
            return snapshot
    except (OSError, ValueError):
        pass
    return None


def save_character_report(report, source, *, updated_at=None):
    snapshot = {
        "version": 1,
        "updated_at": (updated_at or datetime.now().astimezone()).isoformat(timespec="seconds"),
        "source": report.get("file") or str(source or ""),
        "report": report,
    }
    if not _valid_character_snapshot(snapshot):
        raise ValueError("角色分析尚未完成。")
    path = character_report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    output = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    temporary = Path(output.name)
    try:
        with output:
            json.dump(snapshot, output, ensure_ascii=False, separators=(",", ":"))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return snapshot


def character_settings():
    path = get_cache_dir() / "desktop-character.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return {
            k: v
            for k, v in value.items()
            if k in ("directory", "file", "launcher") and isinstance(v, str)
        }
    except (OSError, ValueError, AttributeError):
        return {}


def _update_settings(**changes):
    path = get_cache_dir() / "desktop-character.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    out = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    temp = Path(out.name)
    try:
        with out:
            json.dump({**character_settings(), **changes}, out, ensure_ascii=False)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def remember_character(directory, file=""):
    _update_settings(directory=str(directory), file=str(file))


def remember_launcher(path):
    _update_settings(launcher=str(path))


def find_launcher(directory="", preferred=""):
    """Find the desktop executable, including portable PoeCharm installations."""
    if preferred and Path(preferred).is_file():
        return Path(preferred).resolve()
    roots = []
    if directory:
        root = Path(directory)
        roots.extend((root, *root.parents[:3]))
        for folder in roots:
            if (folder / "PoeCharm3.exe").is_file():
                return (folder / "PoeCharm3.exe").resolve()
        for folder in roots:
            for name in ("Path of Building-PoE2.exe", "Path of Building (PoE2).exe"):
                if (folder / name).is_file():
                    return (folder / name).resolve()
    roots.extend(sorted((get_cache_dir() / "poecharm").glob("official-*"), reverse=True))
    roots.extend(sorted((Path.home() / "Downloads").glob("PoeCharm3*"), reverse=True))
    # Portable installs often sit alongside other PoE tools on a data drive.
    if os.name == "nt":
        import string

        for drive in string.ascii_uppercase:
            folder = Path(f"{drive}:/POETools")
            if folder.is_dir():
                roots.extend(folder.glob("PoeCharm*"))

    def latest_tree(root):
        versions = (
            tree.name
            for folder in ("PoE2", "PathOfBuildingCommunity-PoE2")
            for tree in (root / folder / "TreeData").glob("*")
            if tree.is_dir()
        )
        return max(
            (tuple(map(int, v.split("_"))) for v in versions if re.fullmatch(r"\d+_\d+", v)),
            default=(),
        )

    portable = [root for root in roots if (root / "PoeCharm3.exe").is_file()]
    if portable:
        return (max(portable, key=latest_tree) / "PoeCharm3.exe").resolve()
    for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "ProgramW6432"):
        if location := os.environ.get(key):
            for product in ("Path of Building (PoE2)", "Path of Building Community (PoE2)"):
                roots.extend((Path(location) / product, Path(location) / "Programs" / product))
    for root in roots:
        if (root / "PoeCharm3.exe").is_file():
            return (root / "PoeCharm3.exe").resolve()
        for folder in (root, root / "PoE2", root / "PathOfBuildingCommunity-PoE2"):
            for name in ("Path of Building-PoE2.exe", "Path of Building (PoE2).exe"):
                candidate = folder / name
                if candidate.is_file():
                    return candidate.resolve()
    return None


def builds_directory(path):
    """Accept a Builds folder, a portable PoB2 installation, or its launcher."""
    if path.suffix.lower() == ".exe" and path.is_file():
        path = path.parent
    for subdir in ("Builds", "PoE2/Builds", "PathOfBuildingCommunity-PoE2/Builds"):
        child = path / subdir
        if child.is_dir():
            return child.resolve()
    if (path / "Path of Building-PoE2.exe").is_file():
        return (path / "Builds").resolve()
    return path.resolve()


def editor_command(launcher, path):
    """Pass the original save to a desktop runtime that can load all its trees."""
    required = set()
    if path:
        root = ET.parse(path).getroot()
        if root.tag != "PathOfBuilding2":
            raise ValueError("所选文件不是 PoB2 角色存档。")
        required = {
            s.attrib["treeVersion"] for s in root.findall("Tree/Spec") if s.get("treeVersion")
        }
    elif not is_poecharm(launcher):
        return [str(launcher)]
    candidates = []
    charm = is_poecharm(launcher)
    if charm:
        for folder in (launcher.parent / "PathOfBuildingCommunity-PoE2", launcher.parent / "PoE2"):
            for exe in folder.glob("*Building-PoE2.exe"):
                candidates.append((exe, folder))
    elif launcher and launcher.is_file():
        for src in (launcher.parent, launcher.parent.parent / "src"):
            candidates.append((launcher, src))
    cached = get_pob2_paths()
    for exe in cached.runtime_dir.glob("*Building-PoE2.exe"):
        candidates.append((exe, cached.src_dir))
    for exe, src in candidates:
        trees = src / "TreeData"
        if (src / "Launch.lua").is_file() and trees.is_dir():
            if required.issubset(d.name for d in trees.iterdir() if d.is_dir()):
                if charm:
                    manifest = src / "manifest.xml"
                    if not manifest.is_file():
                        manifest = src.parent / "manifest.xml"
                    if manifest.is_file():
                        return [str(prepare_poecharm(launcher, exe, src, manifest))]
                    continue
                shim = Path(__file__).parent / "pob" / "lua" / "desktop_open.lua"
                return [str(exe), str(shim), src.as_posix(), path.as_posix()]
    raise ValueError("未找到支持此存档天赋树的 PoB2。请在「选择编辑器…」中指定配有兼容版本的程序。")


def save_import_for_editing(xml):
    from poe2brain.knowledge.tw_names import tw_name
    from poe2brain.ninja.xml_inspector import inspect_pob2_xml_or_code

    info = inspect_pob2_xml_or_code(xml)
    role = tw_name(info.ascendancy_name or info.class_name or "BD")
    skill = tw_name(info.main_skill) if info.main_skill else ""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", f"Lv{info.level} {role} {skill}")[:100].rstrip(
        " ."
    )
    folder = candidate_local_pob2_build_dirs()[0] / "流放工坊"
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_text(xml, encoding="utf-8")
        for n in itertools.count(1):
            path = folder / (f"{name}.xml" if n == 1 else f"{name} ({n}).xml")
            try:
                # Publish the complete save only if the destination does not exist.
                if os.name == "nt":
                    temp.rename(path)
                else:
                    os.link(temp, path)
            except FileExistsError:
                continue
            return path
    finally:
        temp.unlink(missing_ok=True)


def import_character_xml(source):
    from poe2brain.ninja.xml_inspector import decode_pob2_code_to_xml
    from poe2brain.pob.bridge import Pob2Bridge
    from poe2brain.pob.service import BuildService

    source = source.strip()
    if not source:
        raise ValueError("请粘贴 PoB2 分享码或角色链接。")
    path = source_path(source)
    if path:
        if not path.is_file() or path.suffix.lower() not in (".build", ".xml"):
            raise ValueError("请选择 PoB2 角色存档，或粘贴分享码／角色链接。")
        source = path.read_text(encoding="utf-8-sig")
    if source.lower().startswith(("https://", "http://")):
        from poe2brain.ninja.service import NinjaBuildsService

        with NinjaBuildsService() as ninja:
            source = ninja.fetch_character(source, load_into_pob=False).pob_code
    if not source.lstrip().startswith("{"):
        return decode_pob2_code_to_xml(source)
    with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
        service.load_build(source)
        return service.export_build(fmt="xml")


def available_saves(directory, launcher=None):
    roots = [builds_directory(Path(directory))] if directory else candidate_local_pob2_build_dirs()
    if launcher:
        if directory:
            roots.extend(candidate_local_pob2_build_dirs())
        if is_poecharm(launcher):
            for name in ("PoE2", "PathOfBuildingCommunity-PoE2"):
                roots.append(launcher.parent / name / "Builds")
        else:
            roots.append(Path(launcher).parent / "Builds")
    saves = {}
    for root in dict.fromkeys(roots):
        if root.is_dir():
            files = root.glob("*") if root.parent == root else root.rglob("*")
            for path in files:
                if path.suffix.lower() in (".xml", ".build") and not path.name.startswith("~~"):
                    try:
                        if not path.is_file():
                            continue
                        if path.suffix.lower() == ".xml":
                            with path.open("rb") as f:
                                if (
                                    next(ET.iterparse(f, events=("start",)))[1].tag
                                    != "PathOfBuilding2"
                                ):
                                    continue
                        saves[path.resolve()] = path.stat().st_mtime
                    except (OSError, ET.ParseError, StopIteration):
                        continue
    return sorted(saves, key=lambda p: (-saves[p], str(p)))


def source_path(source):
    if len(source) < 512 and not source.startswith(("<", "{", "https://", "http://")):
        path = Path(source.strip('"')).expanduser()
        try:
            if path.exists():
                return path.resolve()
        except (OSError, ValueError):
            pass
    return None


def read_character_save(path):
    with path.open(encoding="utf-8-sig") as f:
        text = f.read()
        stat = os.fstat(f.fileno())
    return {
        "text": text,
        "modified": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(),
        "stamp": (stat.st_mtime_ns, stat.st_size),
    }


def analyse_character(source, *, snapshot=None):
    from poe2brain.ninja.xml_inspector import inspect_pob2_xml_or_code
    from poe2brain.pob.bridge import Pob2Bridge
    from poe2brain.pob.service import BuildService

    report_stage(0, 6, "載入角色與 PoB")
    path = source_path(source)
    modified = None
    text = source
    share_url = source.lower().startswith(("http://", "https://"))
    name = "PoB2 分享链接" if share_url else "PoB2 分享码"
    if path:
        if not path.is_file() or path.suffix.lower() not in (".xml", ".build"):
            raise ValueError("请选择 PoB2 的 .xml 或 .build 角色存档。")
        snapshot = snapshot or read_character_save(path)
        text, modified = snapshot["text"], snapshot["modified"]
        name = path.stem
    elif not share_url and ("\\" in source or source.lower().endswith((".xml", ".build", ".exe"))):
        raise FileNotFoundError("找不到这个角色存档或 PoB2 目录，请重新选择。")

    report = {
        "name": name,
        "file": str(path) if path else None,
        "modified": modified,
        "revision": hashlib.sha256(text.encode("utf-8")).hexdigest() if path else None,
        "engine_patch": rules_label(),
        "saved": {},
        "audit": None,
    }
    if not share_url and not text.lstrip().startswith("{"):
        inspected = inspect_pob2_xml_or_code(text)
        # PoB saves unlimited max hits as "inf", which is not a JSON number.
        report["saved"] = {
            k: v if math.isfinite(v) else str(v) for k, v in inspected.xml_stats.items()
        }
        report["identity"] = {
            "level": inspected.level,
            "class_name": inspected.class_name,
            "ascendancy_name": inspected.ascendancy_name,
        }
    try:
        with BuildService(bridge=Pob2Bridge(use_daemon=False), owns_bridge=True) as service:
            service.load_build(text)
            _additional_details(service, report)
    except Exception as exc:
        if not report["saved"]:
            raise
        report["calculation_error"] = str(exc)
    return report
