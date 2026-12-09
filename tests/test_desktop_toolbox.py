# SPDX-License-Identifier: GPL-3.0-only
import random
import re
import socket
import tkinter as tk

import pytest

from poe2brain.toolbox_data import Catalogue, priorities
from poe2brain.toolbox_regex import (
    divine_roll,
    expression,
    field_pattern,
    numeric_range,
    price_pattern,
)
from poe2brain.toolbox_regex import (
    test_search as match_search,
)


@pytest.fixture(scope="module")
def data():
    return Catalogue()


def test_offline_catalogue(data):
    bow = data.groups["Bows"]
    assert bow["bases"]["Shortbow"] == ["Shortbow", "短弓", "短弓"]
    assert "Critical Hit Chance: 5%" in bow["properties"]["Shortbow"][0]
    assert {r[0] for r in bow["rows"]} >= {"normal", "essence", "desecrated", "socketable"}
    assert all(all(row[6]) for group in data.groups.values() for row in group["rows"])
    assert all(all(names) for gems in data.gems.values() for names in gems.values())
    assert data.gems["Skill_Gems"]["Ice_Shot"][1:] == ["冰霜射擊", "冰霜射击"]
    assert "Stun_I" in data.gems["Support_Gems"]
    assert set(data.groups["Ruby"]["bases"]) == {"Ruby"}
    options = priorities(data, "Bows", "攻擊與法術", base_key="Shortbow")
    assert any(
        len(rows) == 2 and rows[0][0] == 1 and rows[0][1][2] > rows[1][1][2] for _, rows in options
    )


@pytest.mark.parametrize(
    "raw",
    [
        "物品类别: 弓类\n稀有度: 传奇\n骤雨之弦\n短弓\n--------\n"
        "攻击速度提高 100%\n+15 敏捷\n箭矢速度提高 77%\n攻击伤害总降 40%",
        "物品種類: 弓\n稀有度: 傳奇\n驟雨之弦\n短弓\n--------\n"
        "增加100%攻擊速度\n+15點敏捷\n增加77%箭矢速度\n40%更少攻擊傷害",
    ],
)
def test_translation_and_unknown_lines(data, raw):
    expected = (
        "Item Class: Bows\nRarity: Unique\nQuill Rain\nShortbow\n--------\n"
        "100% increased Attack Speed\n+15 to Dexterity\n77% increased Arrow Speed\n"
        "40% less Attack Damage"
    )
    assert data.translate(raw) == (expected, [])
    assert data.translate(expected) == (expected, [])
    text, missing = data.translate(raw + "\n未收錄詞綴")
    assert text.endswith("未收錄詞綴") and missing == [10]
    hits, _misses = data.diagnose("+15 敏捷", 2)
    assert any(line == "+15 敏捷" for _, line in hits)


@pytest.mark.parametrize(("low", "high"), [(0, 0), (0, 5), (12, 15), (7, 102), (95, 215), (80, "")])
def test_inclusive_ranges(low, high):
    pattern = re.compile(numeric_range(low, high))
    for n in range(601):
        assert bool(pattern.fullmatch(str(n))) == (n >= low and (high == "" or n <= high))


def test_stash_options():
    assert match_search(field_pattern("階級", 12, 15, 1), "換界石（階級 15）")[0]
    assert match_search(field_pattern("階級", 12, 15, 2), "引路石（15 阶）")[0]
    assert match_search(field_pattern("使用次數", 3, 8, 1), "剩餘 4 次")[0]
    assert match_search(field_pattern("使用次數", 3, 8, 2), "剩余次数：5")[0]
    terms = [field_pattern("物品等級", "81", "", 2), field_pattern("移動速度", "25", "35", 2)]
    sample = "物品等级: 82\n移动速度提高 30%"
    assert match_search(expression(terms, "和"), sample)[0]
    assert not match_search(expression(terms, "和"), sample.replace("82", "80"))[0]
    assert match_search(expression(terms), sample.replace("82", "80"))[0]
    assert not match_search(expression(terms, "和", exclude=True), sample)[0]
    assert match_search(expression([price_pattern("2", "5", ["神聖石"])]), "~b/o 3 div")[0]
    assert not match_search(expression([price_pattern("2", "5", ["神聖石"])]), "~b/o 30 div")[0]
    assert match_search(field_pattern("插槽", "2", "2", 1), "插槽: S S")[0]
    assert not match_search(field_pattern("插槽", "2", "2", 1), "插槽: S S S")[0]
    assert divine_roll("Adds (1—3) to (5—8) Damage", random.Random(0)) == "Adds 2 to 8 Damage"
    with pytest.raises(ValueError):
        numeric_range("5", "1")


def test_desktop_tabs_and_persistence(tmp_path, monkeypatch):
    from poe2brain import desktop
    from poe2brain.desktop_toolbox import read_settings

    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(desktop, "load_skip_workshop_guide", lambda: True)

    def deny_network(*args, **kwargs):
        pytest.fail("Unexpected network request while using offline toolbox")

    monkeypatch.setattr(socket, "create_connection", deny_network)
    monkeypatch.setattr(socket.socket, "connect", deny_network)
    try:
        app = desktop.Workshop()
    except tk.TclError as exc:
        if "display" in str(exc).lower():
            pytest.skip("Tk display unavailable")
        raise
    errors = []
    app.report_callback_exception = lambda *err: errors.append(err)
    try:
        # Opening a reference while the report worker is busy keeps its job and inputs.
        app.process = object()
        app.nav["資料工具"].invoke()
        assert app.pending_group is None and app.process is not None
        app.nav["BD 分析与优化"].invoke()
        assert app.main_area.winfo_manager()
        app.process = None
        app.nav["資料工具"].invoke()
        app.update()
        tools = app.toolbox
        for i in range(5):
            tools.tabs.select(i)
            app.update()
        affixes = tools.pages["詞綴列表"]
        affixes.tag.set("物理")
        affixes.lang.set("EN")
        assert len(affixes.view.get_children()) and "Physical" in str(affixes.details.values())
        bases = tools.pages["基底推薦"]
        bases.query.set("Shortbow")
        assert bases.base.get() == "短弓" and bases.view.get_children()
        gems = tools.pages["技能寶石"]
        gems.query.set("Ice Shot")
        assert gems.selected()[1][0] == "Ice Shot"
        translate = tools.pages["裝備翻譯"]
        translate.input.insert("1.0", "稀有度: 普通\n短弓")
        translate.refresh()
        assert "Shortbow" in translate.output.get("1.0", "end")
        page = tools.pages["正則工坊"]
        page.lang.set("简体")
        page.ranges["階級"][0].set("12")
        page.toggle(page.choices.get_children()[0])
        preset = page.snapshot()
        assert preset["expression"] and preset["selected"]
        page.profiles()
        dialog = page.dialogs["profiles"]
        controls = dialog.winfo_children()[-1].winfo_children()
        monkeypatch.setattr("tkinter.simpledialog.askstring", lambda *a, **kw: "T12")
        controls[0].invoke()
        assert read_settings()["profiles"]["T12"] == preset
        dialog.destroy()
        page.reset()
        assert not page.active
        page.change_mode(state=preset)
        assert page.snapshot() == preset
        for mode in ("碑牌", "裝備"):
            page.mode.set(mode)
            assert page.choices.get_children()
        page.mode.set("自訂測試")
        page.result.insert("1.0", "敏捷")
        page.sample.insert("1.0", "+15 敏捷")
        page.test()
        assert page.feedback.get() == "物品匹配"
        assert "命中 1 組" in page.diagnosis.get("1.0", "end")
        page.memos()
        page.notes[1].insert("1.0", "測試筆記")
        tools.flush()
        assert read_settings()["memos"] == ["", "測試筆記", ""]
        assert read_settings()["language"] == "简体"
        app.nav["BD 分析与优化"].invoke()
        assert app.main_area.winfo_manager() and not tools.winfo_manager()
        app.nav["資料工具"].invoke()
        assert tools.pages["正則工坊"] is page
        page.simulator()
        assert page.sim
        assert not errors
    finally:
        app.close()
    again = desktop.Workshop()
    try:
        again.nav["資料工具"].invoke()
        again.toolbox.tabs.select(4)
        again.update()
        page = again.toolbox.pages["正則工坊"]
        assert page.lang.get() == "简体"
        page.profiles()
        dialog = page.dialogs["profiles"]
        listing, actions = dialog.winfo_children()
        listing.selection_set(0)
        actions.winfo_children()[1].invoke()
        assert page.snapshot() == preset
        page.memos()
        assert page.notes[1].get("1.0", "end-1c") == "測試筆記"
    finally:
        again.close()
