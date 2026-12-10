# SPDX-License-Identifier: GPL-3.0-only
"""Build a Trade2 search from one side of an equipment comparison."""

import math
import re
import webbrowser
from collections import Counter, defaultdict
from functools import lru_cache

from poe2brain.crafting.equipped import _shape
from poe2brain.crafting.workshop import WorkshopPool
from poe2brain.desktop_compare_data import MOD_KIND, _item_name
from poe2brain.desktop_results import _affix
from poe2brain.trade.ee2_bundle import get_default_bundle
from poe2brain.trade.stat_matcher import match_mod_line
from poe2brain.trade.trade2_client import VALID_STATUS_OPTIONS, Trade2Client

NUMBER = r"-?\d+(?:\.\d+)?"
ROLL = re.compile(rf"\(({NUMBER})-({NUMBER})\)")
DOMAINS = {"explicit", "implicit", "enchant", "rune"}
RARITIES = {"normal", "magic", "rare", "unique", "uniquefoil", "nonunique"}


def market_items(side):
    fields = ("baseName", "title", "rarity", "mods", "corrupted", "sanctified")
    return {
        item["slot"]: {**{k: item.get(k) for k in fields}, "label": _item_name(item)}
        for item in side["items"]
    }


@lru_cache(maxsize=96)
def _catalog(base_name):
    catalog = defaultdict(list)
    with WorkshopPool() as pool:
        base = next((b for b in pool.bases().values() if b.name == base_name), None)
        if base:
            for mod in pool.options(base, 100).values():
                if mod.source_pool in {"normal", "desecrated"} and mod.display_tier > 0:
                    for line in mod.stat_text.splitlines():
                        catalog[(_shape(line), mod.source_pool)].append((mod, line))
    return catalog


@lru_cache(maxsize=1)
def _official_labels():
    return {stat_id: label for _, stat_id, label in get_default_bundle().official_stats_flat}


def _tiers(line, entries, matched):
    if matched.option_value is not None:
        return []
    families = defaultdict(dict)
    matching_families = set()
    rolled = [float(n) for n in re.findall(NUMBER, line)]
    for mod, template in entries:
        ends = [ROLL.sub(r"\1", template), ROLL.sub(r"\2", template)]
        numbers = [[float(n) for n in re.findall(NUMBER, end)] for end in ends]
        if not numbers[0] or len(numbers[0]) != len(rolled):
            continue
        low, high = (match_mod_line(end, matched.domain) for end in ends)
        if not low or not high or any(m.ref != matched.ref or m.value is None for m in (low, high)):
            continue
        lo, hi = sorted((low.value, high.value))
        contains = all(
            min(a, b) <= v <= max(a, b) for v, a, b in zip(rolled, *numbers, strict=True)
        )
        if contains:
            matching_families.add(mod.family_id)
        if matched.trade_inverted:
            lo, hi = -hi, -lo
        # Show both component ranges for added damage. Trade2 applies a single
        # numeric filter to their average.
        label = " 至 ".join(
            f"{a:g}" if a == b else f"{min(a, b):g}–{max(a, b):g}"
            for a, b in zip(*numbers, strict=True)
        )
        if "%" in template:
            label += "%"
        families[mod.family_id][(mod.display_tier, lo, hi)] = {
            "tier": mod.display_tier,
            "min": lo,
            "max": hi,
            "contains": contains,
            "range": label,
        }
    # One line can belong to both a pure and a hybrid family. Do not infer the
    # equipped tier unless the full component rolls disambiguate those families.
    possible = matching_families or set(families)
    if len(possible) != 1:
        return []
    tiers = families[possible.pop()]
    return [tiers[k] for k in sorted(tiers)]


def market_options(item):
    mods = [m for m in item.get("mods") or [] if m.get("kind") in DOMAINS]
    counts = Counter((m["kind"], _shape(m["text"])) for m in mods)
    catalog = _catalog(item["baseName"]) if item.get("rarity") in {"MAGIC", "RARE"} else {}
    result = []
    for i, mod in enumerate(mods):
        line, kind = mod["text"], mod["kind"]
        domain = kind
        if kind == "explicit":
            if mod.get("fractured"):
                domain = "fractured"
            elif mod.get("desecrated"):
                domain = "desecrated"
        m = match_mod_line(line, domain)
        ids = (
            []
            if not m or m.domain != domain
            else list(
                dict.fromkeys(
                    s.split("|")[0] for s in m.trade_ids if s.split("|")[0] in _official_labels()
                )
            )
        )
        shape = _shape(line)
        tiers = []
        if ids and kind == "explicit":
            pool = "desecrated" if mod.get("desecrated") else "normal"
            entries = catalog.get((shape, pool), [])
            if entries and len(ids) > 1 and all(e.mod_id.startswith("Local") for e, _ in entries):
                ids = [s for s in ids if _official_labels()[s].endswith(" (Local)")] or ids
            if counts[kind, shape] == 1:
                tiers = _tiers(line, entries, m)
        result.append(
            {
                "index": i,
                "label": _affix(line),
                "kind": MOD_KIND[kind],
                "ids": ids,
                "option": m.option_value if ids else None,
                "tiers": tiers,
            }
        )
    return result


def market_leagues():
    with Trade2Client() as client:
        return [
            entry["id"]
            for entry in client.get_data_leagues()
            if entry.get("realm") == "poe2" and entry.get("id")
        ]


def _number(value, label, integer=False):
    try:
        n = float(value)
    except (TypeError, ValueError):
        n = -1
    if not math.isfinite(n) or n < 0 or (integer and not n.is_integer()):
        raise ValueError(f"請輸入有效的{label}。")
    return int(n) if integer else n


def market_query(item, settings, selected):
    base = item.get("baseName")
    if not base:
        raise ValueError("這件裝備缺少基底名稱。")
    status = settings.get("status", "securable")
    if status not in VALID_STATUS_OPTIONS:
        raise ValueError("無效的交易狀態。")
    query = {"type": base, "status": {"option": status}}
    filters = {}
    rarity = settings.get("rarity", "")
    typed = {}
    if rarity:
        if rarity not in RARITIES:
            raise ValueError("無效的稀有度。")
        typed["rarity"] = {"option": rarity}
    if (
        settings.get("uniqueName")
        and item.get("rarity") in {"UNIQUE", "RELIC"}
        and item.get("title")
    ):
        query["name"] = item["title"]
    if settings.get("ilvl") not in (None, ""):
        typed["ilvl"] = {"min": _number(settings["ilvl"], "物品等級", integer=True)}
    if typed:
        filters["type_filters"] = {"filters": typed}
    flags = {}
    for key in ("corrupted", "sanctified"):
        choice = settings.get(key, "")
        if choice:
            if choice not in ("true", "false"):
                raise ValueError("無效的裝備狀態。")
            flags[key] = {"option": choice}
    if flags:
        filters["misc_filters"] = {"filters": flags}
    if settings.get("price") not in (None, ""):
        currency = settings.get("currency")
        if currency not in {"divine", "exalted", "chaos"}:
            raise ValueError("請選擇價格通貨。")
        filters["trade_filters"] = {
            "filters": {
                "price": {"max": _number(settings["price"], "價格上限"), "option": currency}
            }
        }
    query["filters"] = filters
    singles, alternatives = [], []
    options = market_options(item)
    for choice in selected:
        index, tier = choice["index"], choice["tier"]
        if not isinstance(index, int) or not 0 <= index < len(options):
            raise ValueError("無效的詞綴。")
        opt = options[index]
        if not opt["ids"]:
            raise ValueError("此詞綴沒有對應的市集篩選。")
        value = {}
        if tier is not None:
            if not isinstance(tier, int) or not 0 <= tier < len(opt["tiers"]):
                raise ValueError("無效的詞綴階級。")
            value = {k: opt["tiers"][tier][k] for k in ("min", "max")}
        elif opt["option"] is not None:
            value = {"option": opt["option"]}
        parts = [{"id": s, **({"value": value} if value else {})} for s in opt["ids"]]
        if len(parts) == 1:
            if parts[0] not in singles:
                singles.append(parts[0])
        else:
            group = {"type": "count", "value": {"min": 1}, "filters": parts}
            if group not in alternatives:
                alternatives.append(group)
    if len(alternatives) + bool(singles) > 3:
        raise ValueError("所選詞綴超過市集匿名搜尋支援的三組條件，請減少詞綴後重試。")
    query["stats"] = (
        [{"type": "and", "filters": singles}] if singles or not alternatives else []
    ) + alternatives
    return query


def open_market(p):
    league = p.get("league")
    if not league or league not in market_leagues():
        raise ValueError("此聯盟目前未開放交易，請重新選擇聯盟。")
    query = market_query(p["item"], p["settings"], p["selected"])
    with Trade2Client() as client:
        result = client.search(query, league=league)
    if not result.id:
        raise ValueError("市集沒有回傳搜尋連結。")
    if not webbrowser.open_new_tab(result.trade_url):
        raise ValueError(f"無法啟動預設瀏覽器。請開啟 {result.trade_url}")
    return {"url": result.trade_url}
