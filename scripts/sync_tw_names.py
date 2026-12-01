# SPDX-License-Identifier: GPL-3.0-only
"""Cache the PoE2DB Traditional Chinese names used by this install of Exile Workshop."""

import html
import json
import re
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import httpx

from poe2brain.config import POE2_PATCH, USER_AGENT, get_gamedata_db_path
from poe2brain.knowledge.tw_names import glossary_path, read_snapshot

SITE = "https://poe2db.tw"
CDN = "https://cdn.poe2db.tw"
CJK = re.compile(r"[\u3400-\u9fff]")


def by_page(rows):
    result = defaultdict(list)
    for row in rows:
        result[row["value"]].append(row)
    return result


def match_label(source, candidates):
    # Several site pages are shared by a wiki article, a mechanic and/or an item.
    same_class = [r for r in candidates if r["class"] == source["class"]]
    same_desc = [r for r in same_class if r["desc"] == source["desc"]]
    labels = {r["label"].strip() for r in (same_desc or same_class) if CJK.search(r["label"])}
    return labels.pop() if len(labels) == 1 else ""


def paired_names(indexes):
    tw, cn = by_page(indexes["tw"]), by_page(indexes["cn"])
    matches = defaultdict(set)
    for row in indexes["us"]:
        title = match_label(row, tw[row["value"]])
        if title and not CJK.search(row["label"]):
            matches[row["label"].strip()].add((title, match_label(row, cn[row["value"]])))
    return {en: next(iter(options)) for en, options in matches.items() if len(options) == 1}


def popup_name(page, english):
    # Both names must occur on the same primary game item card.
    _, found, tail = page.partition('class="newItemPopup ')
    if not found:
        return ""
    card = html.unescape(tail.split('class="itemboximage"', 1)[0])
    match = re.search(
        r'<div class="itemName(?: typeLine)?">\s*<span class="lc">([^<>]+)</span>', card
    )
    if (
        match
        and CJK.search(match[1])
        and re.search(r">\s*" + re.escape(english) + r"\s*</div>", card)
    ):
        return match[1].strip()
    return ""


def active_names():
    db_path = get_gamedata_db_path()
    with sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True) as db:
        return {
            name
            for table in ("base_items", "uniques", "gems", "augments")
            for (name,) in db.execute(f"SELECT DISTINCT name FROM {table} WHERE is_live_poe2=1")
            if not name.startswith("[DNT")
        }


def keyword_rows(page):
    pattern = (
        r'<a href="([^"]+)" class="strong fontinSmallCaps">([^<>]+)</a>'
        r'<div class="fontinRegular">(.*?)</div>'
    )
    result = {}
    for slug, name, body in re.findall(pattern, page, flags=re.S):
        body = re.sub(r"<br\s*/?>", "\n", body, flags=re.I)
        result[slug] = (html.unescape(name), html.unescape(re.sub(r"<[^>]*>", "", body)).strip())
    return result


def matched_keywords(us, tw):
    # Use the site's translation only if the underlying English rule matches this patch.
    pages = {
        (name, "".join(body.split())): tw[slug][1]
        for slug, (name, body) in us.items()
        if slug in tw and CJK.search(tw[slug][1])
    }
    with sqlite3.connect(f"{get_gamedata_db_path().as_uri()}?mode=ro", uri=True) as db:
        return {
            key: translated
            for key, term, body in db.execute("SELECT id, term, definition_clean FROM keywords")
            if (translated := pages.get((term, "".join(body.split()))))
        }


def sync():
    sources = {}
    with httpx.Client(
        headers={"User-Agent": USER_AGENT}, timeout=25, follow_redirects=True
    ) as client:
        home = client.get(f"{SITE}/tw/NULL").raise_for_status().text
        header = re.search(r"https://cdn\.poe2db\.tw/js/poedb_header\.[a-f0-9]+\.js", home)
        if not header:
            raise ValueError("PoE2DB search manifest was not found")
        manifest = client.get(header[0]).raise_for_status().text
        indexes = {}
        for lang in ("us", "tw", "cn"):
            asset = re.search(rf"\bautocompletecb_{lang}\.[a-f0-9]+\.json\b", manifest)
            if not asset:
                raise ValueError(f"PoE2 search index missing for {lang}")
            sources[lang] = f"{CDN}/json/{asset[0]}"
            indexes[lang] = client.get(sources[lang]).raise_for_status().json()
        names = paired_names(indexes)
        if not {"Lightning Arrow", "Attuned Wand", "Divine Orb"}.issubset(names):
            raise ValueError("Incomplete PoE2DB indexes")
        previous = read_snapshot(glossary_path())
        if previous.get("indexes") == sources:
            for en, tw, cn in previous["names"]:
                names.setdefault(en, (tw, cn))
        missing = sorted(active_names() - names.keys())
        print(f"Paired {len(names)} names. Checking {len(missing)} missing item cards.", flush=True)
        for en in missing:
            slug = quote(en.replace(" ", "_").replace("'", ""), safe="")
            page = client.get(f"{SITE}/tw/{slug}")
            if page.status_code == 404:
                continue
            tw = popup_name(page.raise_for_status().text, en)
            if tw:
                names[en] = (tw, "")
        us, tw = (
            keyword_rows(client.get(f"{SITE}/{lang}/Keywords").raise_for_status().text)
            for lang in ("us", "tw")
        )
        keywords = matched_keywords(us, tw)
    path = glossary_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "format": 1,
        "patch": POE2_PATCH,
        "source": SITE + "/tw/",
        "indexes": sources,
        "updated": datetime.now(UTC).isoformat(),
        "names": [[en, *pair] for en, pair in sorted(names.items())],
        "keywords": keywords,
    }
    out = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    temp = Path(out.name)
    try:
        with out:
            json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    print(f"Saved {len(names)} names to {path}")


if __name__ == "__main__":
    sync()
