# SPDX-License-Identifier: GPL-3.0-only
"""Offline, multilingual reference data shared by the desktop tools."""

import gzip
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from urllib.parse import quote

from poe2brain.config import BUNDLED_DATA_DIR
from poe2brain.knowledge.tw_names import english_name
from poe2brain.knowledge.zh_aliases import contains_cjk, normalize_zh_item_clipboard

SNAPSHOT = BUNDLED_DATA_DIR / "poe2db-toolbox-1.0-preview.json.gz"
LANGS = {"繁體": 1, "简体": 2, "EN": 0}
NUM = r"\d+(?:\.\d+)?"
SPAN = re.compile(rf"\(([+-]?{NUM})\s*[-–—]\s*([+-]?{NUM})\)")
NUMBERS = re.compile(NUM)
TAGS = dict(
    physical="物理",
    fire="火焰",
    cold="冰冷",
    lightning="閃電",
    chaos="混沌",
    elemental="元素",
    life="生命",
    mana="魔力",
    defences="防禦",
    defence="防禦",
    attack="攻擊",
    caster="法術",
    critical="暴擊",
    attribute="屬性",
    speed="速度",
    damage="傷害",
    resistance="抗性",
    minion="召喚物",
    ailment="異常狀態",
)
SIDES = {"1": "前綴", "2": "後綴"}
GROUP_NAMES = {
    "Waystones_top_tier": "高階換界石",
    "Waystones_mid_tier": "中階換界石",
    "Waystones_low_tier": "低階換界石",
    "Charms": "護符",
    "One_Hand_Axes": "單手斧",
    "Two_Hand_Axes": "雙手斧",
}


def label(values, lang):
    return values[lang] or values[0]


def link(slug, lang=1):
    return "https://poe2db.tw/" + ("us", "tw", "cn")[lang] + "/" + quote(slug, safe="")


def shape(text):
    return NUMBERS.sub("#", SPAN.sub("#", text))


@dataclass
class Family:
    pool: str
    side: str
    rows: list

    def tiers(self):
        levels = sorted({r[2] for r in self.rows}, reverse=True)
        return [(levels.index(r[2]) + 1, r) for r in sorted(self.rows, key=lambda r: -r[2])]

    def text(self, lang):
        row = self.rows[0]
        text = shape(label(row[6], lang))
        if self.pool in ("socketable", "bonded"):
            text = label(row[7], lang) + " · " + text
        return text


class Catalogue:
    def __init__(self, path=SNAPSHOT):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        self.groups = data["groups"]
        self._families = {}
        self.gems = data["gems"]
        self.uniques = data["uniques"]
        self.edition = data["edition"]
        self.date = data["retrieved"]

    def name(self, slug, lang=1):
        if lang == 1 and slug in GROUP_NAMES:
            return GROUP_NAMES[slug]
        return label(self.groups[slug]["name"], lang)

    def families(self, slug):
        if slug in self._families:
            return self._families[slug]
        groups = {}
        for row in self.groups[slug]["rows"]:
            pool, side, _, _, _, families, texts, names = row
            key = (pool, side, tuple(families), shape(texts[0]))
            if pool != "normal":
                key += (names[0],)
            groups.setdefault(key, Family(pool, side, [])).rows.append(row)
        self._families[slug] = list(groups.values())
        return self._families[slug]

    @cached_property
    def names(self):
        index = defaultdict(set)
        for variants in self.uniques.values():
            for name, _ in variants[1:]:
                if name:
                    index[name].add(variants[0][0])
        for g in self.groups.values():
            for names in [g["name"], *g["bases"].values()]:
                for n in names[1:]:
                    if n:
                        index[n].add(names[0])
        return {key: next(iter(names)) for key, names in index.items() if len(names) == 1}

    @cached_property
    def stat_patterns(self):
        # Match by localized text shape. Only use a translation when its number slots
        # can be mapped back to the English slots without guessing.
        templates = defaultdict(set)
        for english, locale in self.stat_pairs():
            en_lines, loc_lines = english.split(" / "), locale.split(" / ")
            if len(en_lines) != len(loc_lines):
                continue
            for en, loc in zip(en_lines, loc_lines, strict=True):
                if not contains_cjk(loc):
                    continue
                original = numeric_parts(en)
                local = numeric_parts(loc)
                if sorted(original) != sorted(local):
                    continue
                if original == local:
                    order = tuple(range(len(local)))
                elif len(set(local)) == len(local):
                    order = tuple(local.index(n) for n in original)
                else:
                    continue
                key = compact(shape(loc))
                templates[key].add((shape(en), order))
        return {k: next(iter(v)) for k, v in templates.items() if len(v) == 1}

    def stat_pairs(self):
        for group in self.groups.values():
            for row in group["rows"]:
                en, tw, cn = row[6]
                yield en, tw
                yield en, cn
        for variants in self.uniques.values():
            english = variants[0][1]
            for _, lines in variants[1:]:
                if len(lines) == len(english):
                    yield from zip(english, lines, strict=True)

    @cached_property
    def diagnosis_index(self):
        lookup = defaultdict(set)
        captions = {}
        for group in self.groups.values():
            for pool, _, _, _, _, _, texts, _ in group["rows"]:
                if pool not in ("normal", "desecrated"):
                    continue
                caption = [shape(t.split(" / ")[0]) for t in texts]
                key = caption[0]
                captions[key] = caption
                for text in caption:
                    if text:
                        lookup[compact(text)].add(key)
        return lookup, captions

    def diagnose(self, sample, lang):
        index, captions = self.diagnosis_index
        hits = {}
        for line in sample.splitlines():
            text = re.sub(r"\s*[（(](?:implicit|fractured|rune|固定詞綴|破裂|符文)[）)]$", "", line)
            for key in index.get(compact(shape(text)), ()):
                hits[key] = line.strip()
        return (
            [(label(captions[k], lang), v) for k, v in hits.items()],
            sorted({label(c, lang) for k, c in captions.items() if k not in hits}),
        )

    def translate(self, raw):
        normalized = normalize_zh_item_clipboard(raw)
        output, unknown = [], []
        in_header = True
        rarity = ""
        lines = normalized.splitlines()
        separator = next((i for i, s in enumerate(lines) if s.strip() == "--------"), len(lines))
        name_lines = [
            i for i in range(separator) if lines[i].strip() and not re.search("[:：]", lines[i])
        ]
        for i, line in enumerate(lines):
            line = line.strip()
            if line == "--------":
                in_header = False
            if line.startswith("Rarity:"):
                rarity = line.partition(":")[2].strip()
            if not contains_cjk(line):
                output.append(line)
                continue
            if in_header and line.startswith("Item Class:"):
                value = line.partition(":")[2].strip()
                line = "Item Class: " + self.names.get(value, english_name(value))
            elif (
                in_header
                and name_lines
                and i == name_lines[0]
                and len(name_lines) > 1
                and rarity == "Rare"
            ):
                line = "Custom Item"
            elif in_header and i in name_lines:
                line = self.names.get(line, english_name(line))
                # Magic names may include rolled affix names around a known base.
                if rarity == "Magic" and contains_cjk(line):
                    matches = sorted((n for n in self.names if n in line), key=len, reverse=True)
                    if matches:
                        line = self.names[matches[0]]
            else:
                line = translate_line(line, self.stat_patterns)
            if contains_cjk(line):
                unknown.append(i + 1)
            output.append(line)
        return "\n".join(output), unknown


def compact(text):
    return re.sub(r"\s+", "", text).replace("％", "%").replace("−", "-").casefold()


def numeric_parts(text):
    return [
        m.group().replace("—", "-").replace("–", "-")
        for m in re.finditer(SPAN.pattern + "|" + NUM, text)
    ]


HEADERS = {
    "物理傷害": "Physical Damage",
    "物理伤害": "Physical Damage",
    "元素傷害": "Elemental Damage",
    "元素伤害": "Elemental Damage",
    "暴擊率": "Critical Hit Chance",
    "暴击几率": "Critical Hit Chance",
    "每秒攻擊次數": "Attacks per Second",
    "每秒攻击次数": "Attacks per Second",
    "護甲": "Armour",
    "护甲": "Armour",
    "格擋率": "Block Chance",
    "格挡几率": "Block Chance",
    "需求": "Requirements",
    "需求等级": "Level",
    "需求等級": "Level",
}


def translate_line(line, patterns):
    line = line.replace("（", "(").replace("）", ")").replace("：", ":")
    line = line.replace("(已强化)", "(augmented)").replace("(已強化)", "(augmented)")
    if ":" in line:
        k, _, v = line.partition(":")
        if k.strip() in HEADERS:
            return HEADERS[k.strip()] + ": " + v.strip()
    line = re.sub(r"(?<=\d)\s*\[\d+(?:\.\d+)?[-–—]\d+(?:\.\d+)?\]", "", line)
    body = re.sub(r"\s*\((implicit|rune|fractured|desecrated|enchant)\)$", "", line)
    suffix = line[len(body) :]
    template = patterns.get(compact(shape(body)))
    if template:
        english, order = template
        numbers = numeric_parts(body)
        if len(numbers) == len(order):
            values = iter(numbers[i] for i in order)
            return re.sub("#", lambda _: next(values), english) + suffix
    return line


# Build priorities for identifying promising bases. Tiers and roll thresholds come
# from the chosen base's actual pool. Market prices are not part of this index.
OFFENSE = (
    r"adds .* damage|increased (?:physical|elemental|spell|fire|cold|lightning|chaos) damage|"
    r"attack speed|cast speed|critical hit chance|level of all|additional (?:arrow|bolt)"
)
DEFENSE = (
    r"maximum (?:life|energy shield)|to .*resistance|movement speed|"
    r"increased (?:armour|evasion|energy shield)|block chance|to spirit"
)
UTILITY = (
    r"rarity|quantity|effectiveness|pack size|rare monsters|charges|duration|recovery|"
    r"tribute|splinters|logbooks|tablets found"
)

# Each rule selects actual families from the base's pool. The stats below also
# determine the order when the base itself has no matching implicit modifier.
BASE_RULES = (
    (("Boots",), DEFENSE, "movement speed", "先看移動速度，再比較生命、抗性與基底防禦。"),
    (("Shields", "Bucklers"), DEFENSE, "block chance", "比較格擋率、生命和基底防禦。"),
    (("Body_Armours", "Helmets"), DEFENSE, "maximum life", "優先比較生命和對應基底的防禦詞綴。"),
    (
        ("Sceptres",),
        "spirit|minion|allies in your presence|level of all",
        "spirit",
        "優先比較精魂、召喚物及影響附近友軍的詞綴。",
    ),
    (
        ("Staves", "Wands", "Foci"),
        OFFENSE + "|to spirit",
        "level of all",
        "優先比較技能等級，再依主技能選施法速度、元素或法術傷害。",
    ),
    (
        ("Bows", "Crossbows", "Quivers"),
        OFFENSE + "|projectile damage",
        "physical damage",
        "物理與元素點傷分開比較，再依主技能挑選攻速、暴擊或技能等級。",
    ),
    (
        ("Gloves",),
        OFFENSE + "|" + DEFENSE,
        "attack speed",
        "依需要在攻速、攻擊點傷與防禦詞綴間取捨。",
    ),
)


def base_rule(slug):
    for starts, pattern, first, note in BASE_RULES:
        if slug.startswith(starts):
            return pattern, first, note
    if slug.endswith(("_Tablet", "_Relic", "_Flasks")) or slug == "Charms":
        return UTILITY, "", "先按玩法選擇效果，再比較數值區間和所需物等。"
    return OFFENSE + "|" + DEFENSE, "", "依技能所需的傷害類型和角色缺少的防禦比較高階詞綴。"


def priorities(catalogue, slug, goal, max_tier=2, *, base_key=""):
    rules = {"攻擊與法術": OFFENSE, "生存與移動": DEFENSE, "掉落與功能": UTILITY}
    default, first, _ = base_rule(slug)
    pattern = rules.get(goal, default)
    records = [
        (f, [(t, r) for t, r in f.tiers() if t <= max_tier])
        for f in catalogue.families(slug)
        if f.pool == "normal" and re.search(pattern, f.rows[0][6][0], re.I)
    ]
    properties = catalogue.groups[slug]["properties"].get(base_key)
    if properties:
        # Prefer modifiers that scale the base's native damage or defence.
        base_text = " ".join(properties[0]).lower()
        affinities = [
            k
            for k in (
                "physical damage",
                "spell",
                "fire",
                "cold",
                "lightning",
                "chaos",
                "armour",
                "evasion",
                "energy shield",
                "minion",
            )
            if k in base_text
        ]
        records.sort(key=lambda item: -sum(k in item[0].rows[0][6][0].lower() for k in affinities))
    if goal == "依部位" and first:
        records.sort(key=lambda item: first not in item[0].rows[0][6][0].lower())
    return records
