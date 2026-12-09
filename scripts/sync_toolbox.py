# SPDX-License-Identifier: GPL-3.0-only
"""Rebuild the desktop reference index from PoE2DB game records. Run from the dev venv."""

import gzip
import json
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote

import httpx

from poe2brain.config import BUNDLED_DATA_DIR, USER_AGENT, get_cache_dir
from poe2brain.knowledge.crafting_sources import clean
from poe2brain.knowledge.db import GamedataDB

LANGS = ("us", "tw", "cn")
EDITION = "1.0-preview"
DEST = BUNDLED_DATA_DIR / f"poe2db-toolbox-{EDITION}.json.gz"
MODS = re.compile(r"new\s+ModsView\s*\(\s*")
ITEM = re.compile(r'<a\b[^>]*class="whiteitem ([^"]+)"[^>]*href="([^"]+)"[^>]*>([^<]+)</a>')
GEM = re.compile(
    r'class="flex-grow-1 ms-2">(?:<div>)?<a\b[^>]+'
    r'href="([^"]+)"[^>]*>(.*?)</a>',
    re.S,
)


def fetch(client, lang, slug):
    directory = get_cache_dir() / "toolbox-sync" / datetime.now(UTC).date().isoformat() / lang
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{slug}.html.gz"
    if path.exists():
        return gzip.decompress(path.read_bytes()).decode()
    for attempt in range(3):
        try:
            response = client.get(f"https://poe2db.tw/{lang}/{slug}").raise_for_status()
            page = response.text
            if "ModsView(" not in page and slug not in ("Skill_Gems", "Support_Gems"):
                raise ValueError(f"No modifier catalogue at {response.url}")
            path.write_bytes(gzip.compress(page.encode(), compresslevel=1))
            return page
        except httpx.HTTPError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def page_rows(page):
    match = MODS.search(page)
    if not match:
        raise ValueError("Missing ModsView game data")
    payload = json.JSONDecoder().raw_decode(page, match.end())[0]
    base = payload["baseitem"]
    name = clean(base["link_name"])
    if base.get("tags"):
        name += f" ({base['tags']})"
    item_class = payload["opt"].get("ItemClassesCode", "")
    bases = {
        unquote(url.split("/")[-1]): clean(label)
        for classes, url, label in ITEM.findall(page)
        if item_class and item_class.replace(" ", "") in classes.split()
    }
    if base.get("ItemType"):
        # A specific jewel, tablet or relic has its own pool. Nearby links can
        # point to other jewels with entirely different pools.
        own = re.search(r'href="([^"]+)"', base["link_name"])
        bases = {unquote(own[1].split("/")[-1]): clean(base["link_name"])} if own else {}
    properties, uniques = {}, {}
    for card in page.split('<div class="flex-grow-1 ms-2">')[1:]:
        depth = 1
        for tag in re.finditer(r"</?div\b[^>]*>", card):
            depth += -1 if tag[0].startswith("</") else 1
            if not depth:
                card = card[: tag.start()]
                break
        item = ITEM.match(card)
        if item:
            key = unquote(item[2].split("/")[-1])
            if key in bases:
                properties[key] = [
                    clean(v)
                    for v in re.findall(
                        r'<div class="(?:property|requirements|implicitMod)">(.*?)</div>',
                        card,
                        re.S,
                    )
                ]
        unique = re.match(
            r'<div><a class="UniqueItem"[^>]*href="([^"]+)"[^>]*>'
            r'<span class="uniqueName">(.*?)</span>',
            card,
        )
        if unique:
            key = unquote(unique[1].split("/")[-1])
            uniques[key] = [
                clean(unique[2]),
                [
                    clean(v)
                    for v in re.findall(
                        r'<div class="(?:explicitMod|implicitMod)">(.*?)</div>', card, re.S
                    )
                ],
            ]
    rows = {}
    sections = {}
    for pool, entries in payload.items():
        if not isinstance(entries, list) or not entries:
            continue
        sections[pool] = clean(payload["config"].get(pool, {}).get("title", pool))
        occurrences = defaultdict(int)
        for r in entries:
            if not isinstance(r, dict) or not r.get("str"):
                continue
            markup = r.get("Name") or ""
            links = re.findall(r'href="([^"]+)"', markup)
            # The hover token and English item slug are locale-independent game identities.
            token = r.get("hover") or r.get("Code") or (links[0] if links else "")
            level = int(r.get("Level") or 0)
            side = str(r.get("ModGenerationTypeID", ""))
            family = tuple(r.get("ModFamilyList") or ())
            key = (pool, token, tuple(links), family, side, level)
            occurrences[key] += 1
            rows[key, occurrences[key]] = (
                clean(r["str"]),
                clean(markup),
                pool,
                side,
                level,
                int(r["DropChance"]) if str(r.get("DropChance", "")).isdigit() else None,
                sorted(set(r.get("fossil_no") or [])),
                family,
            )
    return name, bases, rows, sections, properties, uniques


def gem_names(page, slug):
    # Use the summary cards. The later tag index includes other, hidden skills.
    parts = re.split(r"<h5\b", page)
    for section in parts:
        header = clean(section.split("</h5>", 1)[0])
        count = re.search(r"/\s*(\d+)\s*$", header)
        if count:
            cards = GEM.findall(section)
            entries = {unquote(url.split("/")[-1]): clean(name) for url, name in cards}
            if len(cards) == int(count[1]) and len(entries) > 100:
                return entries
    raise ValueError(f"Incomplete gem catalogue in {slug}")


def collect(client, slug):
    pages = [fetch(client, lang, slug) for lang in LANGS]
    if slug in ("Skill_Gems", "Support_Gems"):
        names = [gem_names(p, slug) for p in pages]
        return slug, {k: [n.get(k, "") for n in names] for k in names[0]}
    variants = [page_rows(p) for p in pages]
    rows = []
    for key, row in variants[0][2].items():
        localized = [variant[2].get(key) for variant in variants]
        text = [r[0] if r else "" for r in localized]
        names = [r[1] if r else "" for r in localized]
        rows.append([*row[2:], text, names])
    if not rows:
        raise ValueError(f"No affixes for {slug}")
    bases = {k: [v[1].get(k, "") for v in variants] for k in variants[0][1]}
    sections = {k: [v[3].get(k, k) for v in variants] for k in variants[0][3]}
    properties = {k: [v[4].get(k, []) for v in variants] for k in bases}
    uniques = {k: [v[5].get(k, ["", []]) for v in variants] for k in variants[0][5]}
    return slug, dict(
        name=[v[0] for v in variants],
        bases=bases,
        rows=rows,
        pools=sections,
        properties=properties,
        uniques=uniques,
    )


def main():
    db = GamedataDB(auto_sync=False)
    try:
        slugs = [r[0] for r in db.query_all("SELECT DISTINCT base_group_slug FROM mod_tiers")]
    finally:
        db.close()
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=35, follow_redirects=True) as c:
        with ThreadPoolExecutor(max_workers=3) as executor:
            result = dict(
                executor.map(lambda slug: collect(c, slug), [*slugs, "Skill_Gems", "Support_Gems"])
            )
    gems = {k: result.pop(k) for k in ("Skill_Gems", "Support_Gems")}
    uniques = {}
    translations = defaultdict(set)
    for group in result.values():
        uniques.update(group.pop("uniques"))
        for row in group["rows"]:
            en, tw, cn = row[6]
            if tw and cn:
                translations[en].add((tw, cn))
    for group in result.values():
        for row in group["rows"]:
            en, tw, cn = row[6]
            if (not tw or not cn) and len(translations[en]) == 1:
                tw_alt, cn_alt = next(iter(translations[en]))
                row[6] = [en, tw or tw_alt, cn or cn_alt]
    doc = dict(
        edition=EDITION,
        retrieved=datetime.now(UTC).date().isoformat(),
        source="https://poe2db.tw/",
        groups=result,
        gems=gems,
        uniques=uniques,
    )
    encoded = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    with NamedTemporaryFile(dir=DEST.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(gzip.compress(encoded, mtime=0))
    try:
        temp.replace(DEST)
    finally:
        temp.unlink(missing_ok=True)
    print(len(result), "groups,", sum(map(len, gems.values())), "gems,", DEST)


if __name__ == "__main__":
    main()
