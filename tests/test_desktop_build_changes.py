# SPDX-License-Identifier: GPL-3.0-only
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from poe2brain.desktop import Workshop
from poe2brain.desktop_tree import active_tree
from poe2brain.desktop_upgrades import weapon_swaps
from poe2brain.knowledge.tw_passives import MISSING, mark_untranslated, passive_text


def test_load_receipt_requires_selected_unicode_path(tmp_path):
    selected = tmp_path / "冰霜 射擊.xml"
    receipt = tmp_path / ".opened-test"
    form = MagicMock()
    form.open_receipt = receipt
    form.inputs = [lambda: str(selected)]
    label, helper = MagicMock(), MagicMock()
    receipt.write_text(b"different".hex(), encoding="ascii")
    Workshop.check_charm_start(form, helper, selected, receipt, time.monotonic() + 60, label)
    label.config.assert_not_called()
    form.after.assert_called_once()
    receipt.write_text(selected.resolve().as_posix().encode().hex(), encoding="ascii")
    Workshop.check_charm_start(form, helper, selected, receipt, time.monotonic() + 60, label)
    label.config.assert_called_once_with(text="已在中文 PoB2 載入 冰霜 射擊.xml")
    assert not receipt.exists()


def test_compare_uses_active_tree_and_exact_translated_stats(tmp_path, monkeypatch):
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    tree = active_tree(
        '<PathOfBuilding2><Tree activeSpec="2"><Spec treeVersion="0_4" nodes="2"/>'
        '<Spec treeVersion="0_5" nodes="17548,123"/></Tree></PathOfBuilding2>'
    )
    assert tree == {"treeVersion": "0_5", "allocatedNodeIds": [17548, 123]}
    name, stats = passive_text(
        "0_5",
        17548,
        "Moment of Truth",
        [
            "25% increased Critical Damage Bonus if you've dealt a Non-Critical Hit Recently",
            "Uncatalogued effect",
        ],
    )
    assert name == "真相揭曉"
    assert stats == ["若你近期的攻擊未暴擊，增加25%暴擊傷害加成", "Uncatalogued effect" + MISSING]
    assert mark_untranslated("疾速攻擊 II") == "疾速攻擊 II"


@pytest.mark.parametrize(
    ("text", "fractured", "expect_swap"),
    [
        ("17% increased Attack Speed", False, True),
        ("17% increased Attack Speed", True, False),
        ("19% increased Attack Speed", False, False),
        ("7% increased Attack Speed\n+11 to Accuracy Rating", False, False),
    ],
)
def test_local_speed_replaces_only_a_whole_unlocked_suffix(
    monkeypatch, text, fractured, expect_swap
):
    pool = MagicMock()
    monkeypatch.setattr("poe2brain.desktop_upgrades.ModPoolEngine", lambda: pool)

    def tier(line, n):
        return SimpleNamespace(
            required_level=75, weight=1, affix_side="suffix", display_tier=n, stat_text=line
        )

    pool.__enter__.return_value.get_mod_tiers.return_value = [
        tier("(16-19)% increased Attack Speed", 1),
        tier("(5-8)% increased Attack Speed\n+(10-15) to Accuracy Rating", 2),
    ]
    item = dict(
        baseName="Bow",
        itemLevel=83,
        rarity="RARE",
        corrupted=True,
        mods=[dict(kind="explicit", text=line, fractured=fractured) for line in text.splitlines()],
    )
    raw = "Rarity: RARE\nBow\nImplicits: 1\n17% increased Attack Speed\n" + text + "\nCorrupted"
    rows = list(weapon_swaps(item, raw))
    if expect_swap:
        assert len(rows) == 1
        title, changed = rows[0]
        assert "另購" in title
        assert changed.splitlines()[-3:] == [
            "17% increased Attack Speed",
            "19% increased Attack Speed",
            "Corrupted",
        ]
    else:
        assert rows == []
