# SPDX-License-Identifier: GPL-3.0-only
"""Convert a copied or equipped item into a detached workshop item."""

import base64
import re
from dataclasses import dataclass, replace
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal
from functools import lru_cache

from poe2brain.config import get_pob2_paths
from poe2brain.crafting.follow import _translate_mods, parse_craft_clipboard
from poe2brain.crafting.pool import BaseItemEntry, CraftingState, _strip_numbers_to_pattern
from poe2brain.crafting.workshop import slot_limit
from poe2brain.desktop_crafting import search_text
from poe2brain.desktop_results import _affix, term
from poe2brain.knowledge.tw_names import english_name, tw_name
from poe2brain.models.items import ItemRarity, ModDomain, ParsedItem, ParsedMod

EXPLICIT = {ModDomain.EXPLICIT, ModDomain.DESECRATED, ModDomain.FRACTURED}
KINDS = {
    "implicit": "固定詞綴",
    "rune": "鑲嵌",
    "enchant": "附魔",
    "crafted": "工藝",
    "skill": "技能",
    "corrupted": "腐化",
    "explicit": "顯性詞綴",
    "buff": "增益",
    "fractured": "破裂",
    "desecrated": "褻瀆",
}
RARITIES = {
    "normal": "普通",
    "magic": "魔法",
    "rare": "稀有",
    "unique": "傳奇",
    "gem": "寶石",
    "currency": "通貨",
}
CATALYSTS = {
    "Flesh": "life",
    "Neural": "mana",
    "Carapace": "defences",
    "Uul-Netol's": "physical",
    "Xoph's": "fire",
    "Tul's": "cold",
    "Esh's": "lightning",
    "Chayula's": "chaos",
    "Reaver": "attack",
    "Sibilant": "caster",
    "Skittering": "speed",
    "Adaptive": "attribute",
    "Necrotic": "minion",
}


@lru_cache(maxsize=4)
def implicit_tags(directory):
    result = {}
    for file in ("ring.lua", "amulet.lua", "jewel.lua"):
        path = directory / file
        if not path.is_file():
            continue
        for name, block in re.findall(
            r'^itemBases\["([^"]+)"\] = \{\n(.*?)^\}', path.read_text(encoding="utf-8"), re.M | re.S
        ):
            lines = re.search(r'^\s*implicit = "([^"]*)"', block, re.M)
            groups = re.search(r"^\s*implicitModTypes = (.*)$", block, re.M)
            if not (lines and groups):
                continue
            for line, group in zip(
                lines[1].split(r"\n"), re.findall(r"\{([^{}]*)\}", groups[1]), strict=False
            ):
                tags = re.findall(r'"([^"]+)"', group)
                for key in (line, _affix(line)):
                    result[name, _strip_numbers_to_pattern(key)] = tags
    return result


@lru_cache(maxsize=1)
def unique_catalyst_tags():
    tags = {}
    directory = get_pob2_paths().src_dir / "Data" / "Uniques"
    for filename in ("ring.lua", "amulet.lua", "jewel.lua"):
        path = directory / filename
        if not path.exists():
            continue
        for block in re.findall(r"\[\[(.*?)\]\]", path.read_text(encoding="utf-8"), re.S):
            lines = block.strip().splitlines()
            for line in lines[2:]:
                match = re.search(r"\{tags:([^}]+)\}", line)
                if match and "{unscalable}" not in line:
                    stat = re.sub(r"\{[^}]*\}", "", line)
                    for text in (stat, _affix(stat)):
                        tags[lines[0], _strip_numbers_to_pattern(text)] = match[1].split(",")
    return tags


def catalyst_line(line, tags, target, quality, *, reverse=False):
    matches = set(tags)
    if matches.intersection(("armour", "evasion", "energyshield")):
        matches.add("defences")
    if not target or target not in matches:
        return line

    def scaled(match):
        value = Decimal(match[0])
        step = Decimal(1).scaleb(value.as_tuple().exponent)
        if reverse:
            return format(
                (value * 100 / (100 + quality)).quantize(step, rounding=ROUND_CEILING), "f"
            )
        return format((value * (100 + quality) / 100).quantize(step, rounding=ROUND_DOWN), "f")

    return re.sub(r"\d+(?:\.\d+)?", scaled, line)


def from_build(gear):
    mods = []
    extra = []
    for line in gear.get("mods", []):
        kind = line["kind"]
        if kind not in ModDomain._value2member_map_:
            extra.append((KINDS.get(kind, kind), line["text"]))
            continue
        if kind == "explicit":
            if line.get("fractured"):
                kind = "fractured"
            elif line.get("desecrated"):
                kind = "desecrated"
        mods.append(
            ParsedMod(
                raw_text=line["text"],
                domain=kind,
                affix_side=line.get("side"),
                tags=line.get("tags") or [],
                unscalable=bool(line.get("unscalable")),
                values=[float(n) for n in re.findall(r"[+-]?\d+(?:\.\d+)?", line["text"])],
            )
        )
    return ParsedItem(
        base_type=gear["baseName"],
        name=gear.get("title"),
        item_class=gear.get("type"),
        rarity=gear["rarity"].lower(),
        item_level=gear.get("itemLevel"),
        quality=gear.get("quality") or 0,
        catalyst_type=gear.get("catalystType"),
        identified=gear.get("identified", True),
        gem_level=gear.get("gemLevel"),
        gem_sockets=gear.get("gemSockets"),
        rune_sockets=gear.get("runeSockets") or 0,
        socketed_runes=gear.get("runes") or [],
        corrupted=bool(gear.get("corrupted")),
        twice_corrupted=bool(gear.get("twiceCorrupted")),
        mirrored=bool(gear.get("mirrored")),
        sanctified=bool(gear.get("sanctified")),
        mods=mods,
    ), extra


def find_base(pool, item):
    name = search_text(item.base_type)
    bases = pool.bases().values()
    exact = [b for b in bases if name == b.name.casefold()]
    candidates = exact
    if not exact:
        matches = [
            (len(label), b)
            for b in bases
            for label in {search_text(tw_name(b.name)), b.name.casefold()}
            if label == name or (item.rarity == ItemRarity.MAGIC and label in name)
        ]
        longest = max((length for length, _ in matches), default=0)
        candidates = [b for length, b in matches if length == longest]
    if len(candidates) > 1:
        # Variants with different tags have different legal modifiers.
        tags = {(b.tags, b.max_prefixes, b.max_suffixes) for b in candidates}
        if len(tags) > 1:
            return None
    return next(iter(candidates), None)


@lru_cache(maxsize=48)
def slot_icon(item_class):
    icons = {
        "Bow": "bow",
        "Crossbow": "bow",
        "Quiver": "quiver",
        "Ring": "ring_left",
        "Body Armour": "body_armour",
        "Shield": "shield",
        "Buckler": "shield",
        "Focus": "shield",
        "Helmet": "helmet",
        "Gloves": "gloves",
        "Boots": "boots",
        "Amulet": "amulet",
        "Belt": "belt",
    }
    icon = icons.get(item_class)
    if not icon:
        return ""
    path = get_pob2_paths().src_dir / "Assets" / f"icon_{icon}.png"
    return (
        "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
        if path.is_file()
        else ""
    )


@dataclass
class Workpiece:
    item: ParsedItem
    base: BaseItemEntry | None
    state: CraftingState | None
    fixed: list
    extra: list
    affix_block: str = ""
    destroyed: bool = False
    catalyst: str = ""
    crafted: str = ""
    result_note: str = ""
    returned: tuple = ()
    sacrificed: frozenset[int] = frozenset()
    cultivated: bool = False
    unveils: int = 0

    def catalyst_tags(self, line):
        key = _strip_numbers_to_pattern(line)
        return (
            unique_catalyst_tags().get((self.item.name, key), ())
            if self.item.rarity == ItemRarity.UNIQUE
            else ()
        ) or implicit_tags(get_pob2_paths().src_dir / "Data" / "Bases").get(
            (self.base.name, key), ()
        )

    def apply_original_catalyst(self, name):
        # Recover the underlying rolls from the rounded, quality-adjusted clipboard values.
        tag = CATALYSTS[name.removeprefix("Refined ").removesuffix(" Catalyst")]
        item = self.item.model_copy(deep=True)
        state = self.state.clone() if self.state else None

        def raw(line, tags):
            return catalyst_line(line, tags, tag, item.quality, reverse=True)

        fixed = [
            (k, raw(line, self.catalyst_tags(line)) if k == "固定詞綴" else line)
            for k, line in self.fixed
        ]
        if state:
            state.mods = [replace(m, stat_text=raw(m.stat_text, m.mod_tags)) for m in state.mods]
            state.catalyst_tag = tag
        else:
            for mod in item.mods:
                if mod.domain in EXPLICIT and not mod.unscalable:
                    mod.raw_text = raw(mod.raw_text, mod.tags or self.catalyst_tags(mod.raw_text))
        return replace(self, item=item, state=state, catalyst=name, fixed=fixed)

    def view(self):
        item, state = self.item, self.state
        rarity = state.rarity if state else item.rarity
        lines = list(self.fixed)
        target = CATALYSTS.get(self.catalyst.removeprefix("Refined ").removesuffix(" Catalyst"), "")
        if target:
            lines = [
                (
                    kind,
                    catalyst_line(
                        line,
                        self.catalyst_tags(line),
                        target,
                        item.quality,
                    ),
                )
                if kind == "固定詞綴"
                else (kind, line)
                for kind, line in lines
            ]
        if state:
            for m in state.mods:
                label = (
                    "顯性詞綴"
                    if m.mod_id.startswith("Unknown_")
                    else (("前綴" if m.affix_side == "prefix" else "後綴") + f" T{m.display_tier}")
                )
                if m.fractured:
                    label += " · 破裂"
                if m.is_desecrated:
                    label += " · 褻瀆"
                if m.mod_id == self.crafted:
                    label += " · 工藝"
                lines.append((label, catalyst_line(m.stat_text, m.mod_tags, target, state.quality)))
        else:
            lines.extend(
                (
                    KINDS[m.domain],
                    catalyst_line(
                        m.raw_text, m.tags or self.catalyst_tags(m.raw_text), target, item.quality
                    )
                    if target and not m.unscalable
                    else m.raw_text,
                )
                for m in item.mods
                if m.domain in EXPLICIT
            )
        flags = [
            label
            for active, label in (
                (item.corrupted, "雙重腐化" if item.twice_corrupted else "已腐化"),
                (item.mirrored, "已鏡像"),
                (item.sanctified, "已聖化"),
                (not item.identified, "未鑑定"),
                (item.veiled_desecrated, "尚未揭露"),
            )
            if active
        ]
        base_name = state.base.name if state else item.base_type
        # A normal/magic title contains the old affix name and becomes stale on promotion.
        title = item.name if rarity == item.rarity and item.name != item.base_type else ""
        return dict(
            base=term(base_name),
            title=term(title) if title and rarity == "unique" else title,
            rarity=rarity,
            rarityLabel=RARITIES[rarity],
            level=item.item_level,
            quality=state.quality if state else item.quality,
            sockets=item.rune_sockets,
            runes=[term(r) for r in item.socketed_runes],
            flags=flags,
            icon=slot_icon(state.base.item_class if state else item.item_class),
            mods=[
                [k, "\n".join(_affix(s) for s in v.splitlines())] for k, v in [*lines, *self.extra]
            ],
            note=" ".join(filter(None, (self.affix_block, self.result_note))),
            returned=[term(n) for n in self.returned],
            gemLevel=item.gem_level,
            gemSockets=item.gem_sockets,
            destroyed=self.destroyed,
            catalyst=term(self.catalyst) if self.catalyst else item.catalyst_type,
        )


def import_item(pool, payload):
    if "gear" in payload:
        item, extra = from_build(payload["gear"])
    else:
        raw = str(payload.get("raw", "")).strip()
        if (
            len(raw) > 50000
            or "--------" not in raw
            or not re.search(r"(?im)^\s*(?:Rarity|稀\s*有\s*度)\s*[:：]", raw)
        ):
            raise ValueError("請貼上遊戲複製的完整裝備文字，包含稀有度、基底及物品等級。")
        item, extra = parse_craft_clipboard(raw), []
    if item.rarity not in RARITIES:
        raise ValueError("請選擇裝備或貼上裝備文字。")
    item.base_type = english_name(item.base_type)
    if item.name:
        item.name = english_name(item.name)
    item.socketed_runes = [english_name(n) for n in item.socketed_runes]
    base = find_base(pool, item)
    fixed = [(KINDS[m.domain], m.raw_text) for m in item.mods if m.domain not in EXPLICIT]
    piece = Workpiece(item, base, None, fixed, extra)
    if item.rarity == ItemRarity.GEM:
        if not item.gem_sockets:
            item.gem_sockets = 2
        return piece
    if not base:
        row = pool._conn.execute(
            "SELECT 1 FROM augments WHERE name=? AND augment_type='Soul Core' AND is_live_poe2=1",
            (item.base_type,),
        ).fetchone()
        if row:
            return piece
        if item.rarity == ItemRarity.CURRENCY:
            raise ValueError("請匯入裝備、技能寶石或靈魂核心。")
    if not base or not item.item_level:
        piece.affix_block = "缺少物品等級或無法唯一對應基底，已保留原件詞綴。"
        return piece
    if item.rarity == ItemRarity.UNIQUE:
        return piece
    runes = [m.raw_text for m in item.mods if m.domain in (ModDomain.RUNE, ModDomain.ENCHANT)]
    base = replace(
        base,
        max_prefixes=slot_limit(base.max_prefixes, runes, "Prefix"),
        max_suffixes=slot_limit(base.max_suffixes, runes, "Suffix"),
    )
    options = pool.options(base, item.item_level)
    liquids = (
        [m for m in pool.get_mod_tiers(base.poe2db_slug) if m.source_pool == "liquid"]
        if base.item_class == "Jewel"
        else []
    )
    options.update({m.mod_id: m for m in liquids})
    _translate_mods(item, options)
    crafted = [m for m in item.mods if m.domain == ModDomain.CRAFTED]
    if len(crafted) == 1 and liquids:
        cm = crafted[0]
        shape = _strip_numbers_to_pattern(cm.raw_text)
        matches = [
            m
            for m in liquids
            if shape
            in (
                _strip_numbers_to_pattern(m.stat_text),
                _strip_numbers_to_pattern(_affix(m.stat_text)),
            )
        ]
        if len({m.mod_id for m in matches}) == 1:
            from poe2brain.crafting.pool import CraftingMod

            entry = matches[0]
            piece.crafted = entry.mod_id
            piece.fixed = [pair for pair in fixed if pair[0] != "工藝"]
    state = pool.parse_state_from_item(item, base=base)
    raw_lines = [
        line for m in item.mods if m.domain in EXPLICIT for line in m.raw_text.splitlines()
    ]
    offset = 0
    for i, mod in enumerate(state.mods):
        length = len(mod.stat_text.splitlines())
        state.mods[i] = replace(mod, stat_text="\n".join(raw_lines[offset : offset + length]))
        offset += length
    if offset != len(raw_lines):
        piece.affix_block = "詞綴行無法完整對應，已保留原件詞綴。"
        return piece
    if piece.crafted:
        state.mods.append(replace(CraftingMod.from_entry(entry), stat_text=cm.raw_text))
    piece.state = state
    caps = state.max_slots_for_rarity()
    families = [f for mod in state.mods for f in set(mod.families)]
    if (
        any(m.mod_id not in options for m in state.mods)
        or state.prefix_count > caps[0]
        or state.suffix_count > caps[1]
        or len(set(families)) != len(families)
        or (crafted and not piece.crafted)
    ):
        piece.affix_block = "部分詞綴無法對應本機詞池，暫停會改動詞綴的通貨。"
    return piece
