# SPDX-License-Identifier: GPL-3.0-only
"""PoE2DB labels keyed by tree version, node hash and the exact English effect."""

import json
import os
import re
from functools import lru_cache
from hashlib import sha256
from html.parser import HTMLParser
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import httpx

from poe2brain.config import POE2_PATCH, USER_AGENT, get_cache_dir
from poe2brain.knowledge.tw_affixes import rolled_affix
from poe2brain.knowledge.tw_names import tw_name

TREE_URL = "https://poe2db.tw/data/passive-skill-tree/{version}/data_{lang}.json"
MISSING = "（暫無翻譯）"
# https://poe2db.tw/tw/Moment_of_Truth (0.5)
MOMENT = [
    "Moment of Truth",
    "真相揭曉",
    {
        "25% increased Critical Damage Bonus if you've dealt a Non-Critical Hit Recently": (
            "若你近期的攻擊未暴擊，增加25%暴擊傷害加成"
        ),
        "15% increased Critical Hit Chance": "增加15%暴擊率",
    },
]


def display_term(text):
    translated = tw_name(text)
    if translated == text and re.search(r"[A-Za-z]{2,}", text):
        translated = extra_name(get_cache_dir(), text) or translated
    return mark_untranslated(translated)


def extra_path(cache, name):
    key = sha256(name.encode()).hexdigest()
    return cache / "locale" / f"poe2db-names-{POE2_PATCH}" / (key + ".json")


@lru_cache(maxsize=4096)
def extra_name(cache, name):
    try:
        return json.loads(extra_path(cache, name).read_text(encoding="utf-8"))["name"]
    except (OSError, KeyError, ValueError):
        return ""


class PageTitle(HTMLParser):
    title = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta" and values.get("property") == "og:title":
            self.title = values.get("content") or ""


def resolve_game_names(names):
    """Called from calculation workers, only with canonical game names."""
    if os.environ.get("POE2BRAIN_LOCAL_TERMS_ONLY") == "1":
        return
    cache = get_cache_dir()
    missing = {
        n
        for n in names
        if n
        and MISSING in display_term(n)
        and re.fullmatch(r"[\w '’():,+.\-]{1,110}", n)
        and not extra_path(cache, n).exists()
    }
    if not missing:
        return
    with httpx.Client(timeout=4, headers={"User-Agent": USER_AGENT}) as client:
        for name in sorted(missing):
            slug = quote(name.replace(" ", "_").replace("'", ""), safe="")
            try:
                res = client.get(f"https://poe2db.tw/tw/{slug}")
                if res.status_code not in (200, 404):
                    continue
                card = PageTitle()
                if res.status_code == 200:
                    card.feed(res.text)
                title = card.title if re.search(r"[\u3400-\u9fff]", card.title) else ""
                path = extra_path(cache, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(
                    "w", dir=path.parent, encoding="utf-8", delete=False
                ) as out:
                    json.dump({"name": title}, out, ensure_ascii=False)
                os.replace(out.name, path)
            except (httpx.HTTPError, OSError):
                break
    extra_name.cache_clear()


def mark_untranslated(text):
    words = re.sub(r"\b(?:[IVX]+|DPS|PoB2?|ES|EHP|T\d+)\b", "", text)
    return text + MISSING if re.search(r"[A-Za-z]{2,}", words) and MISSING not in text else text


def plain(text):
    return re.sub(r"\[([^\[\]]+)\]", lambda m: m[1].split("|")[-1], text).strip()


def cache_path(version):
    if not re.fullmatch(r"\d+_\d+", version):
        raise ValueError("未知的天賦樹版本")
    return get_cache_dir() / "locale" / f"poe2db-passives-tw-{version}.json"


@lru_cache(maxsize=8)
def load_index(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def sync_tree_terms(version):
    path = cache_path(version)
    if path.is_file() and load_index(path):
        return
    with httpx.Client(
        timeout=12, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    ) as client:
        en, tw = (
            client.get(TREE_URL.format(version=version.replace("_", "."), lang=lang))
            .raise_for_status()
            .json()["nodes"]
            for lang in ("us", "tw")
        )
    rows = {}
    for key, node in en.items():
        target = tw.get(key)
        if not target or not node.get("name") or node.get("id") != target.get("id"):
            continue
        before, after = node.get("stats", []), target.get("stats", [])
        effects = (
            {plain(a): plain(b) for a, b in zip(before, after, strict=True)}
            if len(before) == len(after)
            else {}
        )
        rows[key] = [plain(node["name"]), plain(target.get("name") or node["name"]), effects]
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as out:
        json.dump(rows, out, ensure_ascii=False, separators=(",", ":"))
    os.replace(out.name, path)
    load_index.cache_clear()


def ensure_tree_terms(version):
    if os.environ.get("POE2BRAIN_LOCAL_TERMS_ONLY") == "1":
        return
    if re.fullmatch(r"\d+_\d+", version):
        try:
            sync_tree_terms(version)
        except (httpx.HTTPError, OSError, ValueError, KeyError):
            return False
        return True
    return False


def passive_text(version, node_id, name, stats=()):
    rows = load_index(cache_path(version)) if re.fullmatch(r"\d+_\d+", version) else {}
    row = rows.get(str(node_id))
    if not row and version == "0_5" and str(node_id) == "17548":
        row = MOMENT
    if row and row[0] == name:
        return mark_untranslated(row[1]), [
            mark_untranslated(row[2].get(line) or rolled_affix(line)) for line in stats
        ]
    return display_term(name), [mark_untranslated(rolled_affix(line)) for line in stats]
