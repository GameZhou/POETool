# SPDX-License-Identifier: GPL-3.0-only
"""Local PoE2DB name index. Loading a name never requires a network request."""

import json
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from poe2brain.config import POE2_PATCH, get_cache_dir


def glossary_path() -> Path:
    return get_cache_dir() / "locale" / f"poe2db-tw-{POE2_PATCH}.json"


def read_snapshot(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["format"] == 1 and data["patch"] == POE2_PATCH and isinstance(data["names"], list):
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


@lru_cache(maxsize=2)
def _names(path: Path):
    # Built-in examples also work before the first glossary sync on a fresh installation.
    rows = [
        ["Lightning Arrow", "閃電箭矢", "闪电箭矢"],
        ["Ice Shot", "冰霜射擊", "冰霜射击"],
        ["Attuned Wand", "調和法杖", "调谐法杖"],
        ["Divine Orb", "神聖石", "神圣石"],
    ]
    cached = read_snapshot(path)
    rows = cached.get("names") or rows
    forward, tw_lookup, cn_lookup = {}, defaultdict(set), defaultdict(set)
    unaccented = defaultdict(set)
    for row in rows:
        if not isinstance(row, list) or len(row) != 3 or not all(isinstance(s, str) for s in row):
            continue
        english, tw, cn = row
        forward[english.casefold()] = tw
        # Some local PoB records omit diacritics in the English name.
        folded = "".join(
            c
            for c in unicodedata.normalize("NFD", english.casefold())
            if not unicodedata.combining(c)
        )
        unaccented[folded].add(tw)
        tw_lookup[tw].add(english)
        if cn:
            cn_lookup[cn].add(english)
    for key, values in unaccented.items():
        if len(values) == 1:
            forward.setdefault(key, next(iter(values)))
    reverse = {label: tuple(sorted(names)) for label, names in (cn_lookup | tw_lookup).items()}
    return forward, reverse, cached.get("keywords", {})


def english_candidates(text: str) -> tuple[str, ...]:
    forward, reverse, _ = _names(glossary_path())
    stripped = text.strip()
    label, separator, english = stripped.rpartition("（")
    if separator and english.endswith("）") and forward.get(english[:-1].casefold()) == label:
        return (english[:-1],)
    return reverse.get(stripped, ())


def english_name(text: str) -> str:
    candidates = english_candidates(text)
    return candidates[0] if len(candidates) == 1 else text


def tw_name(text: str, *, bilingual: bool = False) -> str:
    forward, reverse, _ = _names(glossary_path())
    options = reverse.get(text, ())
    en = options[0] if len(options) == 1 else text
    name = forward.get(en.casefold())
    if not name:
        return text
    return f"{name}（{en}）" if bilingual and en != name else name


def keyword_text(record_id: str, fallback: str) -> str:
    return _names(glossary_path())[2].get(record_id, fallback)
