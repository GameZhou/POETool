# SPDX-License-Identifier: GPL-3.0-only
"""One detached, revisioned crafting simulation per desktop window."""

import json
import random
import re
from collections import Counter
from dataclasses import dataclass, replace
from functools import cache

from poe2brain.crafting.planner import _bone_family_for_base
from poe2brain.crafting.pool import CraftingMod, CraftingState, ModEntry, _strip_numbers_to_pattern
from poe2brain.crafting.workshop import WorkshopPool, can_add, translations
from poe2brain.desktop_results import _affix, term
from poe2brain.models.items import ItemRarity as R
from poe2brain.models.items import ParsedItem
from poe2brain.simulation_currency import extended_operation, extended_reason, external_use, is_gem
from poe2brain.simulation_item import CATALYSTS, EXPLICIT, Workpiece, import_item
from poe2brain.simulation_outcomes import extended_roll, random_affixes, scaled
from poe2brain.toolbox_regex import SPAN, divine_roll

GROUPS = {
    "orb": "基礎通貨",
    "finisher": "特殊通貨",
    "quality_currency": "品質",
    "socket_currency": "插槽",
    "essence": "精髓",
    "perfect_or_corrupted_essence": "完美與腐化精髓",
    "alloy": "合金",
    "bone": "褻瀆材料",
    "omen": "預兆",
    "catalyst": "催化劑",
    "incursion_finisher": "神廟通貨",
    "liquid_emotion": "液態情緒",
    "gem_currency": "寶石通貨",
    "meta_currency": "特殊工藝",
    "currency": "其他通貨",
}
FORCED = {"essence", "perfect_or_corrupted_essence", "alloy"}
OMENS = {
    "Alchemy": "alchemy",
    "Annulment": "annul",
    "Coronation": "regal",
    "Crystallisation": "forced",
    "Erasure": "chaos",
    "Exaltation": "exalt",
    "Necromancy": "bone",
    "Whittling": "chaos",
    "Light": "annul",
    "Liege": "bone",
    "Sovereign": "bone",
    "Blackblooded": "bone",
    "Chance": "chance",
    "Ancients": "chance",
    "Sanctification": "divine",
    "Blessed": "divine",
    "Corruption": "vaal",
    "Putrefaction": "bone",
    "Echoes": "bone",
    "Effectiveness": "chaos",
    "Monsters": "chaos",
    "Quantity": "chaos",
    "Rarity": "chaos",
}


@dataclass(frozen=True)
class Choice:
    id: str
    label: str
    result: Workpiece


@cache
def catalogue():
    with WorkshopPool() as pool:
        return {lever.lever_id: lever for lever in pool.list_levers()}


@cache
def card(lever_id):
    lever = catalogue()[lever_id]
    return dict(
        id=lever_id,
        name=term(lever.name),
        english=lever.name,
        group=GROUPS[lever.category],
        description=translations().get("effects", {}).get(lever.name) or lever.description,
    )


def operation(lever):
    n = lever.name
    if op := extended_operation(lever):
        return op
    if n == "Architect's Orb":
        return "architect"
    if n == "Vaal Orb":
        return "vaal"
    if n in ("Preserved Cranium", "Preserved Vertebrae"):
        return "bone"
    if lever.category == "catalyst":
        return "catalyst"
    if lever.category == "orb":
        for word, action in (
            ("Transmutation", "transmute"),
            ("Augmentation", "augment"),
            ("Regal", "regal"),
            ("Exalted", "exalt"),
            ("Chaos", "chaos"),
            ("Annulment", "annul"),
            ("Alchemy", "alchemy"),
            ("Fracturing", "fracture"),
        ):
            if word in n:
                return action
    if lever.category in FORCED:
        return "essence" if lever.category == "essence" else "forced"
    if lever.category == "bone":
        return "bone"
    if lever.category == "omen" and n.startswith("Omen of ") and n.split()[-1] in OMENS:
        return "omen"
    if n in ("Divine Orb", "Mirror of Kalandra", "Artificer's Orb"):
        return {
            "Divine Orb": "divine",
            "Mirror of Kalandra": "mirror",
            "Artificer's Orb": "socket",
        }[n]
    if lever.category == "quality_currency" and n != "Gemcutter's Prism":
        return "quality"
    return ""


def concrete_entry(entry):
    alternatives = "Strength, Dexterity or Intelligence"
    if alternatives in entry.stat_text:
        for attribute in ("Strength", "Dexterity", "Intelligence"):
            if attribute in entry.mod_id:
                return replace(entry, stat_text=entry.stat_text.replace(alternatives, attribute))
    return entry


def equipment_profile(base):
    if not base:
        return None, 0
    tags = set(base.tags)
    if "armour" in tags:
        return "Armourer's Scrap", 2 if base.item_class == "Body Armour" else 1
    if base.item_class in ("Wand", "Staff", "Sceptre"):
        return "Arcanist's Etcher", {"Wand": 1, "Staff": 2, "Sceptre": 0}[base.item_class]
    if "weapon" in tags:
        return "Blacksmith's Whetstone", 2 if "two_hand_weapon" in tags else 1
    if base.item_class in ("Life Flask", "Mana Flask"):
        return "Glassblower's Bauble", 0
    return None, 0


def unique_ranges(pool, piece):
    item = piece.item
    if item.rarity != R.UNIQUE:
        return {}
    row = pool._conn.execute(
        "SELECT explicits_json FROM uniques WHERE name=? COLLATE NOCASE AND is_live_poe2=1",
        (item.name,),
    ).fetchone()
    candidates = json.loads(row[0]) if row else []
    result = {}
    for i, mod in enumerate(item.mods):
        if mod.domain not in EXPLICIT:
            continue
        matches = {
            s
            for s in candidates
            if _strip_numbers_to_pattern(s) == _strip_numbers_to_pattern(mod.raw_text)
            or _strip_numbers_to_pattern(_affix(s)) == _strip_numbers_to_pattern(mod.raw_text)
        }
        if len(matches) != 1:
            continue
        template = matches.pop()
        if SPAN.search(template):
            result[i] = template
    return result


@cache
def breach_entries(slug):
    from poe2brain.toolbox_data import Catalogue

    if slug not in ("Amulets", "Rings", "Belts"):
        return ()
    entries = []
    for row in Catalogue().groups[slug]["rows"]:
        source, side, level, weight, tags, families, texts, names = row
        if source != "breach_otherworldly" or not families:
            continue
        entries.append(
            ModEntry(
                mod_id=f"Breach:{slug}:{len(entries)}",
                mod_type=families[0],
                family_id=families[0],
                families=tuple(families),
                base_group_slug=slug,
                source_pool=source,
                affix_side="prefix" if side == "1" else "suffix",
                affix_name=names[0],
                internal_rank_asc=1,
                display_tier=1,
                required_level=level,
                weight=max(1, weight),
                weight_confidence="unknown",
                boss_tag=None,
                currency_name=None,
                is_alloy=False,
                removes_mod=False,
                adds_tags=(),
                spawn_weights=(),
                mod_tags=tuple(tags),
                stat_text=texts[0].replace("—", "-"),
            )
        )
    return tuple(entries)


class Simulation:
    def __init__(self, rng=None):
        self.rng = rng or random.SystemRandom()
        self.revision = 0
        self.original = self.current = None
        self.counts = Counter()
        self.omen = None
        self.pending = []
        self.choice_label = ""
        self.entries = {}
        self.forced = {}
        self.unique_rolls = {}
        self.corruption = []
        self.from_base = False
        self.tiers = []
        self.clear_tools()

    def clear_tools(self):
        self.emotions = []
        self.locked = False
        self.forecasts = {}
        self.preview_id = None
        self.bone_lever = None
        self.bone_omen = None
        self.echo_used = False

    def start(self, pool, payload):
        piece = import_item(pool, payload)
        if piece.item.quality and piece.item.catalyst_type and piece.base:
            tag = piece.item.catalyst_type.split()[0].lower()
            tag = {
                "defence": "defences",
                "defense": "defences",
                "attributes": "attribute",
                "生命": "life",
                "魔力": "mana",
                "防禦": "defences",
                "物理": "physical",
                "火焰": "fire",
                "冰冷": "cold",
                "閃電": "lightning",
                "混沌": "chaos",
                "攻擊": "attack",
                "施法": "caster",
                "速度": "speed",
                "能力值": "attribute",
                "召喚物": "minion",
            }.get(tag, tag)
            for name, mapped in CATALYSTS.items():
                if tag == mapped or tag == name.lower():
                    piece = piece.apply_original_catalyst(
                        ("Refined " if piece.base.item_class == "Jewel" else "")
                        + name
                        + " Catalyst"
                    )
                    break
        self.bind(pool, piece)
        self.original = self.current = piece
        self.from_base = False
        self.counts.clear()
        self.pending, self.omen = [], None
        self.clear_tools()

    def bind(self, pool, piece):
        tiers = pool.get_mod_tiers(piece.base.poe2db_slug) if piece.base else []
        entries = {
            m.mod_id: concrete_entry(m)
            for m in sorted(tiers, key=lambda m: m.source_pool == "normal")
        }
        forced = {}
        if piece.base and piece.item.item_level:
            for lever in catalogue().values():
                if lever.category not in FORCED:
                    continue
                variants = pool.forced[piece.base.poe2db_slug].get(lever.name, {})
                values = list(variants.values())
                if not values:
                    entry = pool._lookup_forced_mod_entry(piece.base, lever)
                    values = [entry] if entry else []
                forced[lever.name] = [
                    concrete_entry(m) for m in values if m.required_level <= piece.item.item_level
                ]
        if piece.base:
            entries.update({m.mod_id: m for m in breach_entries(piece.base.poe2db_slug)})
        rolls = unique_ranges(pool, piece)
        corruption = [
            (m, m.weight)
            for m in tiers
            if m.source_pool == "corrupted"
            and m.weight > 0
            and m.required_level <= (piece.item.item_level or 0)
            and pool._is_tag_eligible(m, set(piece.base.tags))
        ]
        self.entries, self.forced, self.unique_rolls = entries, forced, rolls
        self.corruption, self.tiers = corruption, tiers

    def set_current(self, piece):
        if (piece.base, piece.item.name, piece.item.rarity) != (
            self.current.base,
            self.current.item.name,
            self.current.item.rarity,
        ):
            with WorkshopPool() as pool:
                self.bind(pool, piece)
        self.current = piece

    def snapshot(self):
        return dict(
            revision=self.revision,
            original=self.original.view() if self.original else None,
            current=self.current.view() if self.current else None,
            armed=self.omen,
            locked=self.locked,
            previewId=self.preview_id,
            preview=self.forecasts[self.preview_id][0].view() if self.preview_id else None,
            previewChoices=[c.label for c in self.forecasts[self.preview_id][1]]
            if self.preview_id
            else [],
            emotions=[term(n) for n in self.emotions],
            pending=[dict(id=c.id, label=c.label) for c in self.pending],
            choiceLabel=self.choice_label,
            groups=list(GROUPS.values()),
            currencies=[dict(**card(k), reason=self.reason(v)) for k, v in catalogue().items()],
            spent=[dict(id=k, name=card(k)["name"], count=n) for k, n in self.counts.items()],
            total=sum(self.counts.values()),
            fromBase=self.from_base,
            canStartBase=bool(
                self.original and self.original.base and self.original.item.item_level
            ),
        )

    def corruption_pool(self):
        shapes = {
            _strip_numbers_to_pattern(text)
            for kind, text in self.current.fixed
            if kind in ("附魔", "腐化")
        }
        families = {
            f
            for mod, _ in self.corruption
            if _strip_numbers_to_pattern(mod.stat_text) in shapes
            or _strip_numbers_to_pattern(_affix(mod.stat_text)) in shapes
            for f in mod.families
        }
        return [(mod, w) for mod, w in self.corruption if families.isdisjoint(mod.families)]

    def forced_choices(self, lever, state, side=None):
        result = []
        trial = state.clone()
        trial.rarity = R.RARE
        removals = (
            [None]
            if lever.category == "essence"
            else [
                i
                for i, m in enumerate(trial.mods)
                if not m.fractured and (not side or m.affix_side == side)
            ]
        )
        for i in removals:
            branch = trial.clone()
            if i is not None:
                branch.mods.pop(i)
            variants = [m for m in self.forced.get(lever.name, []) if can_add(branch, m)]
            if variants:
                result.append((branch, variants))
        return result

    def reason(self, lever):
        if not self.current:
            return "請先匯入裝備。"
        if self.pending:
            if lever.name == "Omen of Abyssal Echoes" and self.bone_lever and not self.echo_used:
                return ""
            return "請先選擇這次的詞綴結果。"
        piece, a = self.current, operation(lever)
        item, st = piece.item, piece.state
        if piece.destroyed:
            return "模擬中的裝備已摧毀，可從原件重做。"
        armed = catalogue().get(self.omen)
        effect = OMENS.get(armed.name.split()[-1]) if armed else None
        if effect and a not in ("omen", effect):
            return "請先停用預兆，或使用對應通貨。"
        if not a:
            return external_use(lever)
        if self.emotions and a != "emotion":
            return "請先完成或取消項鍊灌注配方。"
        if extended_operation(lever):
            return extended_reason(self, lever, a, equipment_profile(piece.base)[0])
        if a == "omen" and lever.lever_id == self.omen:
            return ""
        if a == "omen" and lever.name == "Omen of Abyssal Echoes":
            return "在選擇褻瀆詞綴時使用，可重抽一次。"
        if (
            a == "omen"
            and lever.name.startswith("Omen of Chaotic ")
            and (not piece.base or piece.base.item_class != "Map")
        ):
            return "需要換界石。"
        if a == "omen" and lever.name in ("Omen of Chance", "Omen of the Ancients"):
            return (
                ""
                if piece.base
                and st
                and st.rarity == R.NORMAL
                and not (item.corrupted or item.mirrored or item.sanctified)
                else "需要普通基底。"
            )
        if a == "architect":
            if not item.corrupted or item.twice_corrupted or item.mirrored or item.sanctified:
                return "需要已腐化一次的裝備。"
            return "" if self.corruption_pool() else "此基底沒有可用的腐化附魔資料。"
        if item.corrupted or item.mirrored or item.sanctified:
            return "裝備已腐化、鏡像或聖化，無法使用此通貨。"
        if not item.identified or item.veiled_desecrated:
            return "請匯入已鑑定且已揭露詞綴的裝備。"
        if a == "vaal":
            if (
                is_gem(piece)
                or piece.base
                and piece.base.item_class in ("Charm", "Life Flask", "Mana Flask")
            ):
                return ""
            if not piece.base:
                return "需要裝備或技能寶石。"
            return "" if self.corruption_pool() else "此基底的腐化詞池尚未收錄。"
        rarity = st.rarity if st else item.rarity
        if a == "mirror":
            return (
                ""
                if piece.base and rarity in (R.NORMAL, R.MAGIC, R.RARE)
                else "需要非傳奇、可鏡像的裝備。"
            )
        quality, sockets = equipment_profile(piece.base)
        if a == "quality":
            if quality != lever.name:
                return "此品質通貨不適用於這種基底。"
            if item.quality >= self.quality_cap():
                return "已達一般品質上限。"
            return ""
        if a == "socket":
            return "" if item.rune_sockets < sockets else "沒有可再開啟的鑲嵌插槽。"
        if a == "catalyst":
            refined = lever.name.startswith("Refined ")
            if not piece.base or not (
                "jewel" in piece.base.tags
                if refined
                else piece.base.item_class in ("Ring", "Amulet")
            ):
                return "需要珠寶。" if refined else "需要戒指或項鍊。"

            if piece.catalyst == lever.name and item.quality >= self.quality_cap():
                return "已達此基底的品質上限。"
            return ""
        if a == "divine" and armed and armed.name == "Omen of the Blessed":
            return "" if self.implicit_rolls() else "沒有可重擲的固定詞綴。"
        if a == "omen" and lever.name == "Omen of the Blessed":
            return "" if self.implicit_rolls() else "沒有可重擲的固定詞綴。"
        if a == "omen" and lever.name == "Omen of Corruption":
            return self.reason(catalogue()["vaal_orb"]) if not armed else ""
        if a == "divine" and armed and armed.name == "Omen of Sanctification":
            return "" if st and st.rarity == R.RARE and st.mods else "需要有詞綴的稀有裝備。"
        if a == "divine" and rarity == R.UNIQUE:
            return "" if self.unique_rolls else "缺少這件傳奇的可重擲數值範圍。"
        if a == "omen" and self.omen == lever.lever_id:
            return ""
        if not st or rarity == R.UNIQUE or piece.affix_block:
            return piece.affix_block or "此通貨需要可製作的一般裝備詞池。"
        if lever.max_item_level and st.ilvl > lever.max_item_level:
            return f"最高適用物品等級 {lever.max_item_level}。"
        if st.ilvl < (lever.min_mod_level_floor or 1):
            return f"需要物品等級 {lever.min_mod_level_floor}。"
        if a == "omen":
            required = OMENS[lever.name.split()[-1]]
            rarity_by_action = {
                "bone": (R.RARE,),
                "divine": (R.RARE,),
                "annul": (R.MAGIC, R.RARE),
                "chaos": (R.RARE,),
                "exalt": (R.RARE,),
                "forced": (R.RARE,),
                "regal": (R.MAGIC,),
                "alchemy": (R.NORMAL, R.MAGIC),
            }
            if required in rarity_by_action and rarity not in rarity_by_action[required]:
                return "目前稀有度不適用這項預兆。"
            if lever.name == "Omen of Catalysing Exaltation" and not piece.catalyst:
                return "需要先在模擬中套用催化劑。"
            return ""
        side = armed.omen_side_constraint if armed else None
        family = (
            "Vertebrae"
            if st.base.item_class == "Map"
            else "Cranium"
            if "jewel" in st.base.tags
            else _bone_family_for_base(st.base)
        )
        if a == "bone" and (not family or not lever.name.endswith(family)):
            return "此褻瀆材料不適用於這種基底。"
        allowed = {
            "transmute": [R.NORMAL],
            "augment": [R.MAGIC],
            "regal": [R.MAGIC],
            "essence": [R.MAGIC],
            "alchemy": [R.NORMAL, R.MAGIC],
            "forced": [R.RARE],
            "exalt": [R.RARE],
            "chaos": [R.RARE],
            "fracture": [R.RARE],
            "bone": [R.RARE],
            "annul": [R.MAGIC, R.RARE],
            "divine": [R.MAGIC, R.RARE],
        }
        if rarity not in allowed[a]:
            return "目前稀有度不適用。"
        if a == "fracture" and not st.can_fracture:
            return "需要至少四條可破裂詞綴，且裝備尚未破裂。"
        if (
            a == "bone"
            and st.has_desecrated
            and not (armed and armed.name == "Omen of Putrefaction")
        ):
            return "裝備已經有褻瀆詞綴。"
        if a in ("augment", "exalt", "regal"):
            target = R.RARE if a == "regal" else rarity
            if not (
                (side != "suffix" and st.has_open_prefix(target))
                or (side != "prefix" and st.has_open_suffix(target))
            ):
                return "可新增的詞綴欄位已滿。"
        if a in ("annul", "chaos") and not any(
            not m.fractured
            and (not side or m.affix_side == side)
            and (not armed or armed.name != "Omen of Light" or m.is_desecrated)
            for m in st.mods
        ):
            return "沒有可移除的詞綴。"
        if a in ("essence", "forced") and not self.forced_choices(lever, st, side):
            return "沒有符合基底、物品等級及詞綴限制的保證詞綴。"
        if a == "divine" and (
            (st.catalyst_tag and not piece.catalyst)
            or not any(
                not m.fractured
                and m.mod_id in self.entries
                and SPAN.search(self.entries[m.mod_id].stat_text)
                for m in st.mods
            )
        ):
            return "沒有可安全重擲的詞綴數值。"
        return ""

    def quality_cap(self):
        piece = self.current
        lines = list(piece.base.implicits) + (
            [m.stat_text for m in piece.state.mods]
            if piece.state
            else [m.raw_text for m in piece.item.mods if m.domain in EXPLICIT]
        )
        return 20 + sum(
            int(n) for line in lines for n in re.findall(r"\+(\d+)% to Maximum Quality", line, re.I)
        )

    def implicit_rolls(self):
        piece = self.current
        if not piece.base:
            return []
        templates = list(piece.base.implicits)
        if piece.item.rarity == R.UNIQUE:
            from poe2brain.simulation_currency import data

            row = data()[2].get(piece.item.name)
            if row:
                templates = json.loads(row["implicits_json"])
        return [
            (idx, t)
            for idx, (kind, line) in enumerate(piece.fixed)
            if kind == "固定詞綴"
            for t in templates
            if SPAN.search(t)
            and _strip_numbers_to_pattern(line)
            in (_strip_numbers_to_pattern(t), _strip_numbers_to_pattern(_affix(t)))
        ]

    def update(self, action, payload):
        if payload.get("revision") != self.revision:
            raise ValueError("模擬狀態已更新，請重新選擇操作。")
        if action in ("reset", "base") and self.original:
            if action == "base":
                base = self.original.base
                level = self.original.item.item_level
                if not base or not level:
                    raise ValueError("缺少可用的基底或物品等級。")
                item = ParsedItem(base_type=base.name, item_level=level, rarity=R.NORMAL)
                fixed = [("固定詞綴", divine_roll(line, self.rng)) for line in base.implicits]
                self.set_current(Workpiece(item, base, CraftingState(base, level), fixed, []))
            else:
                self.set_current(self.original)
            self.from_base = action == "base"
            self.counts.clear()
            self.pending, self.omen = [], None
            self.clear_tools()
        elif action == "cancel_emotions":
            self.emotions = []
            self.preview_id = None
        elif action == "reveal" and self.pending:
            choice = next((c for c in self.pending if c.id == payload.get("id")), None)
            if not choice:
                raise ValueError("請選擇本次提供的結果。")
            self.set_current(choice.result)
            self.pending = []
            self.echo_used = False
            if self.current.unveils:
                with WorkshopPool() as pool:
                    self.next_unveil(pool)
            else:
                self.bone_lever = None
        elif action == "import":
            with WorkshopPool() as pool:
                self.start(pool, payload)
        elif action == "use":
            lever = catalogue().get(payload.get("id"))
            if not lever:
                raise ValueError("通貨不存在。")
            reason = self.reason(lever)
            if reason:
                raise ValueError(reason)
            if self.pending and lever.name == "Omen of Abyssal Echoes":
                with WorkshopPool() as pool:
                    self.next_unveil(pool)
                self.echo_used = True
                self.counts[lever.lever_id] += 1
            elif operation(lever) == "omen":
                self.omen = None if self.omen == lever.lever_id else lever.lever_id
                self.preview_id = None
            elif (
                operation(lever) == "catalyst"
                and not self.current.catalyst
                and self.current.item.quality
            ):
                prefix = "Refined " if lever.name.startswith("Refined ") else ""
                names = [prefix + n + " Catalyst" for n in CATALYSTS]
                self.pending = [
                    Choice(n, term(n), self.current.apply_original_catalyst(n)) for n in names
                ]
                self.choice_label = "匯入文字缺少現有品質類型。選擇原有催化劑後，再點要使用的通貨。"
            elif operation(lever) == "lock":
                self.locked = True
                self.counts[lever.lever_id] += 1
            elif (
                operation(lever) == "emotion"
                and self.current.base
                and self.current.base.item_class == "Amulet"
                and len(self.emotions) < 2
            ):
                self.emotions.append(lever.name)
                self.preview_id = None
            else:
                key = (lever.lever_id, self.omen, tuple(self.emotions))
                if self.locked and self.preview_id != key:
                    if key not in self.forecasts:
                        with WorkshopPool() as pool:
                            result, options, label = self.roll(pool, lever)
                        if options and operation(lever) in (
                            "chance",
                            "tablet",
                            "destabilise",
                            "vaal",
                        ):
                            result = replace(
                                self.rng.choice(options).result,
                                result_note="預見演練中的一項結果，分支權重未公開。",
                            )
                            options, label = [], ""
                        self.forecasts[key] = result, options, label
                    self.preview_id = key
                    self.revision += 1
                    return self.snapshot()
                if self.locked:
                    piece, choices, label = self.forecasts[key]
                else:
                    with WorkshopPool() as pool:
                        piece, choices, label = self.roll(pool, lever)
                self.set_current(piece)
                self.pending, self.choice_label = choices, label
                self.bone_lever = lever if operation(lever) == "bone" else None
                self.bone_omen = self.omen if self.bone_lever else None
                self.echo_used = False
                self.locked, self.preview_id = False, None
                self.forecasts.clear()
                self.counts[lever.lever_id] += 1
                for n in self.emotions:
                    self.counts[
                        next(lever.lever_id for lever in catalogue().values() if lever.name == n)
                    ] += 1
                self.emotions = []
                if self.omen:
                    self.counts[self.omen] += 1
                    self.omen = None
        else:
            raise ValueError("目前沒有這項模擬操作。")
        self.revision += 1
        return self.snapshot()

    def pick(self, rows):
        if not rows:
            raise ValueError("目前基底及詞綴限制下，沒有可抽取的詞綴。")
        entries, weights = zip(*rows, strict=True)
        return self.rng.choices(entries, weights=weights, k=1)[0]

    def rolled(self, entry, *, desecrated=False):
        mod = CraftingMod.from_entry(entry, is_desecrated=desecrated)
        return replace(mod, stat_text=divine_roll(entry.stat_text, self.rng))

    def unveil_options(self, pool, piece, lever, armed):
        state = piece.state
        side = armed.omen_side_constraint if armed else None
        boss = armed.omen_boss_constraint if armed else None
        rows = pool.eligible_pool(
            state,
            source_pool="desecrated" if boss else "desecrated_combined",
            side_constraint=side,
            boss_tag=boss,
            min_mod_level=lever.min_mod_level_floor or 1,
        )
        if lever.name == "Altered Collarbone" and not boss:
            special = [
                (m, m.weight)
                for m in breach_entries(state.base.poe2db_slug)
                if m.required_level <= state.ilvl
                and (not side or side == m.affix_side)
                and can_add(state, m)
            ]
            # The chance to offer otherworldly mods is unpublished. Include a branch to exercise it.
            if special:
                first = self.pick(special)
                rows = [*rows, *special]
            else:
                first = None
        else:
            first = None
        choices = []
        while rows and len(choices) < 3:
            entry = first or self.pick(rows)
            first = None
            mod = self.rolled(entry, desecrated=True)
            choices.append(
                Choice(
                    mod.mod_id,
                    _affix(mod.stat_text),
                    replace(
                        piece,
                        state=replace(state, mods=[*state.mods, mod]),
                        unveils=max(0, piece.unveils - 1),
                    ),
                )
            )
            rows = [(m, w) for m, w in rows if m.mod_id != entry.mod_id]
        return choices

    def next_unveil(self, pool):
        self.pending = self.unveil_options(
            pool, self.current, self.bone_lever, catalogue().get(self.bone_omen)
        )
        if not self.pending:
            self.current = replace(self.current, unveils=0)
            self.bone_lever = None

    def roll(self, pool, lever):
        piece = self.current
        state = piece.state.clone() if piece.state else None
        item = piece.item.model_copy(deep=True)
        a = operation(lever)
        armed = catalogue().get(self.omen)
        side = armed.omen_side_constraint if armed else None
        omens = [armed.name] if armed else []
        choices, label = [], ""
        if (
            extended_operation(lever)
            or a == "vaal"
            and (
                is_gem(piece)
                or piece.base
                and piece.base.item_class in ("Life Flask", "Mana Flask", "Charm")
            )
        ):
            return extended_roll(self, pool, lever, a, Choice)
        if a == "vaal":
            # The database contains the enchantment pool, not the relative weights of the outcomes.
            item.corrupted = True
            marked = replace(piece, item=item)
            enchant = self.pick(self.corruption_pool())
            line = divine_roll(enchant.stat_text, self.rng)
            branches = [
                Choice("mark", "僅加上腐化標記", marked),
                Choice(
                    "enchant",
                    "腐化附魔 · " + _affix(line),
                    replace(marked, fixed=[*piece.fixed, ("腐化", line)]),
                ),
            ]
            if equipment_profile(piece.base)[1]:
                socketed = item.model_copy(update={"rune_sockets": item.rune_sockets + 1})
                branches.append(
                    Choice("socket", "增加一個鑲嵌插槽", replace(marked, item=socketed))
                )
            if armed and armed.name == "Omen of Corruption":
                branches = [c for c in branches if c.id != "mark"]
            return piece, branches, "瓦爾寶珠 · 選擇已收錄的腐化分支（不推算機率）"
        if a == "architect":
            # https://www.poe2wiki.net/wiki/Architect%27s_Orb
            if self.rng.randrange(2):
                return replace(piece, destroyed=True), [], ""
            enchant = self.pick(self.corruption_pool())
            item.twice_corrupted = True
            piece = replace(
                piece, fixed=[*piece.fixed, ("腐化", divine_roll(enchant.stat_text, self.rng))]
            )
        elif a == "mirror":
            item.mirrored = True
        elif a == "quality":
            item.quality = min(self.quality_cap(), item.quality + 1)
            if (item.item_level or 1) < 80 and item.rarity != R.UNIQUE:
                piece = replace(piece, result_note="低物等品質增量採保守估值，每次 +1%。")
            if state:
                state.quality = item.quality
        elif a == "socket":
            item.rune_sockets += 1
        elif a == "catalyst":
            prior = item.quality if piece.catalyst == lever.name else 0
            item.quality = min(self.quality_cap(), prior + 1)
            if state:
                state.quality = item.quality
                state.catalyst_tag = CATALYSTS[
                    lever.name.removeprefix("Refined ").removesuffix(" Catalyst")
                ]
            if (item.item_level or 1) < 80 and item.rarity != R.UNIQUE:
                piece = replace(piece, result_note="低物等品質增量採保守估值，每次 +1%。")
            piece = replace(piece, catalyst=lever.name)
        elif a == "divine" and armed and armed.name == "Omen of the Blessed":
            fixed = list(piece.fixed)
            for idx, template in self.implicit_rolls():
                fixed[idx] = ("固定詞綴", divine_roll(template, self.rng))
            piece = replace(piece, fixed=fixed)
        elif a == "divine" and armed and armed.name == "Omen of Sanctification":
            item.sanctified = True
            state.mods = [replace(m, stat_text=scaled(m.stat_text, self.rng)) for m in state.mods]
        elif a == "divine" and item.rarity == R.UNIQUE:
            for i, template in self.unique_rolls.items():
                item.mods[i].raw_text = divine_roll(template, self.rng)
        elif a == "divine":
            state.mods = [
                replace(m, stat_text=divine_roll(self.entries[m.mod_id].stat_text, self.rng))
                if not m.fractured and m.mod_id in self.entries
                else m
                for m in state.mods
            ]
        elif a == "alchemy":
            state.rarity = R.RARE
            state.mods = [m for m in state.mods if m.fractured]
            while len(state.mods) < 4:
                rows = pool.eligible_pool(state)
                preferred = [(m, w) for m, w in rows if m.affix_side == side]
                state.mods.append(self.rolled(self.pick(preferred or rows)))
        elif a in ("essence", "forced"):
            state, variants = self.rng.choice(self.forced_choices(lever, state, side))
            if len(variants) == 1:
                state.mods.append(self.rolled(variants[0]))
            else:
                choices = [self.rolled(m) for m in variants]
                label = "此通貨的分支權重未公開，選擇要演練的結果"
        elif a == "chaos" and armed and armed.name.startswith("Omen of Chaotic "):
            exclude = {
                "Quantity": "map_pack_size",
                "Monsters": "map_monster_rarity",
                "Rarity": "map_item_rarity",
                "Effectiveness": "map_monster_potency",
            }[armed.name.split()[-1]]
            count = len(state.mods)
            state.mods = [m for m in state.mods if m.fractured]
            random_affixes(self, pool, state, count, exclude)
        elif a == "bone":
            putrefy = armed and armed.name == "Omen of Putrefaction"
            if putrefy:
                item.corrupted = True
                state.mods = [m for m in state.mods if m.fractured]
            elif state.has_abyss_mark:
                state.mods = [m for m in state.mods if not m.is_abyss_mark]
            elif not state.has_open_prefix() and not state.has_open_suffix():
                removable = pool._removable_indices(state, side_constraint=side)
                if not removable:
                    raise ValueError("沒有可替換的詞綴。")
                state.mods.pop(self.rng.choice(removable))
            reveals = (
                self.rng.randint(1, min(6, sum(state.max_slots_for_rarity()) - len(state.mods)))
                if putrefy
                else 1
            )
            result = replace(piece, state=state, item=item, unveils=reveals)
            choices = self.unveil_options(pool, result, lever, armed)
            if not choices:
                raise ValueError("沒有可揭露的詞綴。")
            label = (
                "選擇要揭露的詞綴"
                if lever.name != "Altered Collarbone"
                else "選擇褻瀆或異界分支（異界機率未公開）"
            )
            return result, choices, label
        else:
            multiple = armed and armed.name in (
                "Omen of Greater Annulment",
                "Omen of Greater Exaltation",
            )
            for _ in range(2 if multiple else 1):
                nxt = pool.sample_transition(state, lever.name, omens, set(), self.rng)
                added = [m for m in nxt.mods if all(m is not old for old in state.mods)]
                if not added and a not in ("annul", "fracture"):
                    raise ValueError("沒有可加入的詞綴。")
                if a != "fracture":
                    nxt.mods = [
                        replace(m, stat_text=divine_roll(m.stat_text, self.rng))
                        if any(m is new for new in added)
                        else m
                        for m in nxt.mods
                    ]
                state = nxt
                if armed and armed.name == "Omen of Catalysing Exaltation":
                    item.quality = state.quality = 0
                    state.catalyst_tag = None
                    piece = replace(piece, catalyst="")
                if a == "exalt" and not (state.has_open_prefix() or state.has_open_suffix()):
                    break
                if a == "annul" and not any(not m.fractured for m in state.mods):
                    break
        if state and state.rarity == R.MAGIC and a in ("augment", "annul"):
            item.name = None
        result = replace(piece, item=item, state=state)
        return (
            result,
            [
                Choice(
                    m.mod_id,
                    _affix(m.stat_text),
                    replace(result, state=replace(state, mods=[*state.mods, m])),
                )
                for m in choices
            ],
            label,
        )
