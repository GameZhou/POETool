# SPDX-License-Identifier: GPL-3.0-only
from poe2brain.desktop_compare_data import (
    calculation_groups,
    config_groups,
    equipment_groups,
    number_row,
    skill_groups,
)
from poe2brain.desktop_slots import comparison_sources


def test_equipment_keeps_duplicate_affixes_and_matches_unchanged_roll_first():
    def weapon(rolls):
        return {
            "slot": "Weapon 1",
            "rarity": "RARE",
            "title": "Storm",
            "baseName": "Heavy Bow",
            "mods": [{"kind": "explicit", "text": f"{r}% increased Attack Speed"} for r in rolls],
        }

    left = {"items": [weapon([17, 20])]}
    right = {
        "items": [weapon([20, 19]), {"slot": "Boots", "rarity": "NORMAL", "baseName": "Boots"}]
    }
    left["items"][0]["weapon"] = {"AttackRate": 1.2}
    right["items"][0]["weapon"] = {"AttackRate": 1.4}
    bow, boots = equipment_groups(left, right)
    assert bow.left == bow.right
    assert next(r for r in bow.rows if r.label == "武器每秒攻擊次數").difference == "+0.2 次/秒"
    changed, same = [r for r in bow.rows if r.label == "顯性詞綴"]
    assert "17" in changed.left and "19" in changed.right and changed.difference == "不同"
    assert "20" in same.left and same.left == same.right and not same.difference
    assert boots.rows[0].difference == "僅參考"


def test_skills_match_duplicate_groups_after_reordering_and_keep_one_sided_supports():
    def group(index, support, main=False, enabled=True):
        return dict(
            index=index,
            mainActiveSkillName="Ice Shot",
            enabled=enabled,
            isMainSkill=main,
            includeInFullDPS=False,
            gems=[
                dict(
                    name="Ice Shot",
                    gameId="ice",
                    isSupport=False,
                    level=20,
                    quality=20,
                    enabled=True,
                ),
                dict(
                    name=support, gameId=support, isSupport=True, level=1, quality=0, enabled=True
                ),
            ],
        )

    def side(groups, damage):
        return {
            "skills": {"socketGroups": groups},
            "skillStats": [{"index": i, "dps": d} for i, d in damage],
        }

    left = side([group(3, "X", True), group(4, "Y", enabled=False)], [(3, 100)])
    right = side([group(2, "Y", enabled=False), group(9, "Z", True)], [(9, 150)])
    main, disabled = skill_groups(left, right)
    assert "3" in main.left and "9" in main.right
    assert "4" in disabled.left and "2" in disabled.right
    assert not any(r.difference for r in disabled.rows)
    assert [r.difference for r in main.rows if r.label == "輔助寶石"] == ["僅目前", "僅參考"]
    dps = next(r for r in main.rows if r.label == "技能組 DPS")
    assert (dps.left, dps.right, dps.difference) == ("100", "150", "+50")


def test_pob_delta_units_full_dps_and_configuration():
    def side(included, damage, chance, rage):
        return {
            "stats": {"CombinedDPS": damage, "CritChance": chance, "FullDPS": 0},
            "skills": {"socketGroups": [{"includeInFullDPS": included, "enabled": True}]},
            "config": {"input": {"multiplierRage": rage, "conditionMoving": True}},
        }

    a, b = side(False, 1000, 12, 0), side(True, 1200, 14.5, 30)
    rows = {r.label: r for r in calculation_groups(a, b)[0].rows}
    assert rows["主技能綜合 DPS"].relative == "+20.00%"
    assert rows["暴擊率"].difference == "+2.5 個百分點" and not rows["暴擊率"].relative
    assert (rows["完整 DPS"].left, rows["完整 DPS"].right) == ("未勾選", "0")
    assert not number_row("DPS", 0, 100).relative
    assert a["stats"]["FullDPS"] == 0
    options = {r.label: r for r in config_groups(a, b)[1].rows}
    assert (options["盛怒層數"].left, options["盛怒層數"].right) == ("0", "30")
    assert not options["角色正在移動"].difference


def test_comparison_accepts_exact_character_report_and_local_reference(tmp_path, monkeypatch):
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    reference = tmp_path / "冰霜射擊.xml"
    reference.touch()
    report = {"label": "角色報告 · 目前構築", "code": "original report contents"}
    assert comparison_sources([report["label"], str(reference)], report) == [report, reference]


def test_config_compares_saved_quest_rewards_with_display_labels():
    key = "questAct 2Valley of the TitansMedallion"
    enabled = "30% increased Charm Effect Duration\n\t+1 Charm Slot"
    left = {"config": {"input": {key: enabled, "futureSetting": False}}}
    right = {
        "config": {
            "input": {key: "30% increased Charm Charges Gained+1 Charm Slot", "futureSetting": True}
        }
    }
    rows = {row.label: row for row in config_groups(left, right)[1].rows}
    reward = rows["第 2 章：泰坦之谷 · 獎章"]
    assert "護符效果持續時間" in reward.left and "+1 護符欄位" in reward.left
    assert "充能" in reward.right and reward.difference == "不同"
    fallback = next(row for label, row in rows.items() if "futureSetting" in label)
    assert "暫無翻譯" in fallback.label
    assert (fallback.left, fallback.right) == ("否", "是")
    assert left["config"]["input"][key] == enabled
