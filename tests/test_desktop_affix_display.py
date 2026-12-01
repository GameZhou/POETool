# SPDX-License-Identifier: GPL-3.0-only
from poe2brain.desktop_priorities import Upgrade, independent_options
from poe2brain.knowledge import tw_affixes


def test_translation_inserts_rolled_values_without_moving_signs_or_units(monkeypatch):
    monkeypatch.setattr(
        tw_affixes,
        "_tier_index",
        lambda: {
            "adds # to # lightning damage to attacks": ("攻擊附加", "至", "閃電傷害"),
            "#% increased cold damage": ("增加", "%冰冷傷害"),
        },
    )
    translate = tw_affixes.rolled_affix
    assert translate("Adds 4 to 66 Lightning damage to Attacks") == "攻擊附加4至66閃電傷害"
    assert translate("19.50% increased Cold Damage") == "增加19.50%冰冷傷害"
    assert "-1" in translate("-1 Suffix Modifier allowed")
    assert translate("Unknown interaction with 12 Charges") == "Unknown interaction with 12 Charges"


def test_fifteen_alternatives_share_a_slot_but_each_fits_the_available_points():
    rows = [Upgrade(f"替換輔助 {n}", "", n, 0, "辅助") for n in range(1, 21)]
    rows += [rows[-1], Upgrade("不足點數", "", 30, 0, "天賦", points=2, nodes=(11,))]
    selected = independent_options(rows, 0, 1)
    assert [row.score for row in selected] == list(range(20, 5, -1))
