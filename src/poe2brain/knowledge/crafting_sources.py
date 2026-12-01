# SPDX-License-Identifier: GPL-3.0-only
"""Join PoE2DB Taiwan's public ModsView IDs and currency item cards to this patch."""

import html
import json
import os
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, unquote

import httpx

from poe2brain.config import POE2_PATCH, USER_AGENT, get_cache_dir, get_gamedata_db_path

SITE = "https://poe2db.tw/tw/"
CATALOGUES = ("Stackable_Currency", "Essence", "Omen", "Alloy", "Abyss", "Expedition")
CRAFT_POOLS = ("normal", "essence", "perfect_essence", "desecrated")
CARD = re.compile(r"https://cdn\.poe2db\.tw/cache2/tw/Poe_Data_BaseItemTypes_hover/[a-f0-9]{64}")


class CardIndex(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = {}

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        link = dict(attrs)
        url = link.get("data-hover") or ""
        if CARD.fullmatch(url):
            slug = unquote((link.get("href") or "").rsplit("/", 1)[-1])
            self.urls[slug] = url


def repoe_mechanics(client, old):
    # Pin version and data to the same commit, including across a league update.
    api = "https://api.github.com/repos/repoe-fork/poe2/commits/master"
    sha = client.get(api).raise_for_status().json()["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Invalid RePoE revision")
    if old.get("revision") == sha and old.get("groups"):
        return old
    raw = f"https://raw.githubusercontent.com/repoe-fork/poe2/{sha}"
    version = client.get(raw + "/exported-version.txt").raise_for_status().text.strip()
    if version != POE2_PATCH and not version.startswith(POE2_PATCH + "."):
        return old
    mods = client.get(raw + "/data/mods.json").raise_for_status().json()
    groups = {
        key: [m["required_level"], m["generation_type"], m["groups"]]
        for key, m in mods.items()
        if m.get("generation_type") in ("prefix", "suffix") and m.get("groups")
    }
    if "Intelligence1" not in groups:
        raise ValueError("Incomplete RePoE modifiers response")
    return {"revision": sha, "version": version, "groups": groups}


def clean(markup):
    markup = re.sub(r"<br\s*/?>", " / ", markup, flags=re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", markup)).split())


def affixes(page):
    result = {}
    for match in re.finditer(r"new\s+ModsView\s*\(\s*", page):
        payload, _ = json.JSONDecoder().raw_decode(page, match.end())
        for source in CRAFT_POOLS:
            for row in payload.get(source, []):
                path = unquote(row.get("hover", "")).replace("\\", "/")
                key = row.get("Code") or (path.rsplit("/", 1)[1] if "/Mods/" in path else "")
                side = str(row.get("ModGenerationTypeID"))
                if not key or side not in ("1", "2") or not row.get("str"):
                    continue
                result.setdefault(source, {})[key] = {
                    "name": clean(row["Name"]),
                    "text": clean(row["str"]),
                    "families": row["ModFamilyList"],
                    "level": int(row["Level"]),
                    "side": "prefix" if side == "1" else "suffix",
                }
    return result


def effect(page, name):
    card = page.partition('class="newItemPopup ')[2].partition('class="itemboximage"')[0]
    if not re.search(r">\s*" + re.escape(name) + r"\s*</div>", html.unescape(card)):
        return ""
    explicit = " / ".join(
        clean(block) for block in re.findall(r'<div class="explicitMod">(.*?)</div>', card, re.S)
    )
    if explicit:
        return explicit
    usage = re.search(r'<div class="default fst-italic">(.*?)</div>', card, re.S)
    if not usage:
        return ""
    return clean(usage[1]).replace("按住 Shift 點擊以分開堆疊", "").strip(" /")


def currency_effect(client, name, detail_url, card_url, previous_url, previous_text):
    if card_url:
        if card_url == previous_url and previous_text:
            return previous_text, card_url
        try:
            text = effect(client.get(card_url).raise_for_status().text, name)
            if text:
                return text, card_url
        except httpx.HTTPError:
            pass
    text = effect(client.get(detail_url).raise_for_status().text, name)
    return text, detail_url


def sync():
    db = sqlite3.connect(f"{get_gamedata_db_path().as_uri()}?mode=ro", uri=True)
    with db:
        slugs = [r[0] for r in db.execute("SELECT DISTINCT base_group_slug FROM mod_tiers")]
        levers = [
            r[0]
            for r in db.execute("SELECT name FROM crafting_levers WHERE is_active_drop_in_patch=1")
        ]
    db.close()
    todo = [("mod", slug) for slug in slugs] + [("currency", name) for name in levers]
    dest = get_cache_dir() / "locale" / f"poe2db-craft-tw-{POE2_PATCH}.json"
    old = json.loads(dest.read_text(encoding="utf-8")) if dest.is_file() else {}
    mods = dict(old.get("mods", {}))
    effects = dict(old.get("effects", {}))
    cached_urls = dict(old.get("card_urls", {}))
    provenance = dict(old.get("effect_sources", {}))
    mechanics = old.get("mechanics", {})
    missed = []
    with httpx.Client(
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        timeout=25,
    ) as client:
        try:
            mechanics = repoe_mechanics(client, mechanics)
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        index = CardIndex()
        for category in CATALOGUES:
            try:
                index.feed(client.get(SITE + category).raise_for_status().text)
            except httpx.HTTPError:
                continue

        def fetch(task):
            kind, key = task
            url = SITE + quote(key.replace(" ", "_").replace("'", ""), safe="")
            card_url = (
                index.urls.get(unquote(url.rsplit("/", 1)[1])) if kind == "currency" else None
            )
            try:
                if kind == "currency":
                    text, source = currency_effect(
                        client, key, url, card_url, cached_urls.get(key), effects.get(key)
                    )
                    return kind, key, text, source
                return kind, key, affixes(client.get(url).raise_for_status().text), url
            except (httpx.HTTPError, ValueError, KeyError):
                return kind, key, None, None

        with ThreadPoolExecutor(max_workers=3) as workers:
            for kind, key, result, url in workers.map(fetch, todo):
                if not result:
                    missed.append(key)
                elif kind == "mod":
                    mods[key] = result
                else:
                    effects[key] = result
                    provenance[key] = "poe2db_card" if CARD.fullmatch(url) else "poe2db_page"
                    if provenance[key] == "poe2db_card":
                        cached_urls[key] = url
                    else:
                        cached_urls.pop(key, None)
    if len(missed) == len(todo):
        raise ValueError("本次未能取得编年史数据，请检查网络。已有缓存可继续计算。")
    if not mods.get("Wands") or not effects.get("Exalted Orb"):
        raise ValueError("Could not verify Wands and Exalted Orb on PoE2DB Taiwan")
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(dir=dest.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with temp:
            json.dump(
                {
                    "patch": POE2_PATCH,
                    "source": SITE,
                    "updated": datetime.now(UTC).isoformat(),
                    "mods": mods,
                    "effects": effects,
                    "card_urls": cached_urls,
                    "effect_sources": provenance,
                    "mechanics": mechanics,
                    "unavailable": missed,
                },
                temp,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        os.replace(temp.name, dest)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return {
        "mod_groups": len(mods),
        "effects": len(effects),
        "card_endpoints": len(cached_urls),
        "version": mechanics.get("version"),
        "unavailable": missed,
        "updated_this_run": len(todo) - len(missed),
    }
