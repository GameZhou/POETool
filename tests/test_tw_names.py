# SPDX-License-Identifier: GPL-3.0-only
"""Traditional names must round-trip without changing engine data or player names."""

import json
import runpy

import pytest

from poe2brain.config import POE2_PATCH, REPO_ROOT
from poe2brain.desktop_results import sections
from poe2brain.knowledge.service import KnowledgeService
from poe2brain.knowledge.tw_names import english_name, glossary_path, tw_name
from poe2brain.knowledge.zh_aliases import normalize_zh_item_clipboard, translate_zh_query


@pytest.fixture
def glossary(tmp_path, monkeypatch):
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    path = glossary_path()
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "format": 1,
                "patch": POE2_PATCH,
                "names": [
                    ["Attuned Wand", "調和法杖", "调谐法杖"],
                    ["Huntress", "女獵人", "女猎手"],
                    ["Daze", "目眩", "恍惚"],
                    ["Dazzle", "目眩", ""],
                    ["Oisín's Oath", "測試詞", ""],
                ],
            }
        ),
        encoding="utf-8",
    )


def test_input_output_and_player_strings(glossary):
    assert translate_zh_query("调谐法杖") == "Attuned Wand"
    assert translate_zh_query("調和法杖") == "Attuned Wand"
    assert tw_name("Huntress", bilingual=True) == "女獵人（Huntress）"
    assert tw_name("Oisin's Oath") == "測試詞"
    item = "物品類別: 法杖\n稀有度: 稀有\n女獵人\n調和法杖\n--------\n物品等級: 82"
    assert "\n女獵人\nAttuned Wand\n" in normalize_zh_item_clipboard(item)
    payload = {"name": "Huntress", "rarity": "rare", "base_type": "Attuned Wand", "mods": []}
    assert next(sections("trade parse", payload))[1] == "Huntress · 調和法杖（Attuned Wand）"
    assert payload["base_type"] == "Attuned Wand"


def test_distinct_english_names_with_same_taiwan_name(glossary):
    assert english_name("目眩") == "目眩"
    assert english_name("目眩（Dazzle）") == "Dazzle"
    assert english_name("目眩（Attuned Wand）") == "目眩（Attuned Wand）"
    hits = KnowledgeService().search("目眩", category="gem")
    assert {hit.title for hit in hits} == {"Dazzle", "Daze"}


def test_sync_matches_identity_not_array_order_or_unrelated_item_card():
    sync = runpy.run_path(str(REPO_ROOT / "scripts/sync_tw_names.py"))

    def row(label, slug, kind):
        return {"value": slug, "class": kind, "desc": "", "label": label}

    indexes = {
        "us": [row("Divine Orb", "Divine_Orb", "item_currency")],
        "tw": [row("站內文章", "Divine_Orb", ""), row("神聖石", "Divine_Orb", "item_currency")],
        "cn": [row("神圣石", "Divine_Orb", "item_currency")],
    }
    assert sync["paired_names"](indexes) == {"Divine Orb": ("神聖石", "神圣石")}
    card = (
        '<div class="newItemPopup GemPopup"><div class="itemName"><span class="lc">寒冰碎片'
        '</span></div><div>Ice Shards</div></div><div class="itemboximage">Ice Shot</div>'
    )
    assert sync["popup_name"](card, "Ice Shards") == "寒冰碎片"
    assert sync["popup_name"](card, "Ice Shot") == ""
