# SPDX-License-Identifier: GPL-3.0-only
"""Regression cases for the desktop skill inspector."""

from unittest.mock import Mock

from poe2brain.desktop_skill_data import make_analysis
from poe2brain.desktop_skill_report import present_skill
from poe2brain.desktop_skill_sources import source_rows


def test_crit_sources_have_two_filter_axes_without_duplicate_rows():
    mod = {
        "statName": "CritChance",
        "modType": "INC",
        "sourceType": "Tree",
        "sourceLabel": "Critical Chance (#123)",
        "flags": "Attack",
        "value": 12,
    }
    other_node = {**mod, "sourceLabel": "Critical Chance (#456)"}
    calcs = [{"modifiers": [mod, other_node]}, {"modifiers": [mod]}]
    rows = source_rows(calcs, [], [])
    assert len(rows) == 2
    assert {r[0] for r in rows} == {"天賦"}
    assert all(set(r[4]) == {"暴擊", "增加／減少"} for r in rows)
    assert all("暴擊機率" in r[1] for r in rows)
    assert rows[0][1] != rows[1][1]


def test_support_removal_is_its_own_measurement_type():
    rows = source_rows([], [], [("支援測試", -10.0)])
    assert len(rows) == 1
    category, name, _description, value, types, _original = rows[0]
    assert (category, name, types) == ("輔助寶石", "支援測試", ["輔助實測"])
    assert float(value.rstrip("%")) == -10


def test_low_critical_chance_is_already_a_percentage():
    detail = present_skill({"stats": {"CritChance": 0.5, "TotalDPS": 123456}})
    metrics = dict(detail["metrics"])
    assert metrics["暴擊率"] == "0.50%"
    assert metrics["命中每秒傷害"] == "123,456"
    assert metrics["持續每秒傷害"] == "—"


def test_same_name_groups_keep_their_own_ids_and_missing_output():
    def group(i):
        return dict(index=i, mainActiveSkillName="同名技能", enabled=True, gems=[])

    service = Mock()
    service.export_build.return_value = "configured"
    snapshot = {
        "skills": {"mainSocketGroup": 3, "socketGroups": [group(i) for i in (1, 2, 3)]},
        "skillStats": [{"index": 2, "dps": 50}, {"index": 3, "dps": 20}],
    }
    analysis = make_analysis(service, snapshot, "測試")
    assert [(g["id"], g["dps"]) for g in analysis["groups"]] == [(3, 20), (2, 50), (1, None)]
    assert [g["primary"] for g in analysis["groups"]] == [True, False, False]
