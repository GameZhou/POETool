# SPDX-License-Identifier: GPL-3.0-only
"""Regression cases for editable crafting slots and conditional desktop routes."""

import pytest

from poe2brain.crafting.workshop import WorkshopPool, calculate
from poe2brain.desktop_results import sections

WAND = "Metadata/Items/Weapons/OneHandWeapons/Wands/FourWand3"
GOALS = [
    "ChaosDamagePrefixOnWeapon8",
    "SpellDamageGainedAsCold6",
    "SpellDamageGainedAsFire6",
    "GlobalChaosSpellGemsLevelWeapon5",
    "IncreasedCastSpeed7",
    "Intelligence8",
]


@pytest.fixture(autouse=True)
def offline_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))

    def deny_network(*_args, **_kwargs):
        pytest.fail("crafting must work offline")

    monkeypatch.setattr("socket.getaddrinfo", deny_network)
    monkeypatch.setattr("socket.socket.connect", deny_network)


def request(**overrides):
    return {
        "base": WAND,
        "ilvl": 82,
        "rarity": "auto",
        "mode": "plan",
        "initial": [None] * 6,
        "target": [None] * 6,
        **overrides,
    }


def test_update_uses_only_initial_slots_and_freezes_fractured_affix(monkeypatch):
    from poe2brain.crafting import initial_upgrade

    def inspect_input(pool, state, options, code, objective):
        assert code == "loaded" and objective == "ehp"
        assert [(m.mod_id, m.fractured) for m in state.mods] == [("Intelligence8", True)]
        return {"initial_upgrade": True}

    monkeypatch.setattr(initial_upgrade, "recommend", inspect_input)
    data = request(
        mode="initial_upgrade",
        objective="ehp",
        code="loaded",
        rarity="rare",
        initial=[None, None, None, "Intelligence8", None, None],
        fractured="Intelligence8",
        target=["unfinished manual input"] * 6,
    )
    assert calculate(data)["initial_upgrade"]
    with pytest.raises(ValueError):
        calculate({**data, "mode": "plan"})


def test_partial_targets_and_tier_threshold():
    initial = [None, None, None, None, None, "Intelligence8"]
    for target in ([None] * 6, [None, None, None, "Intelligence7", None, None]):
        data = calculate(request(initial=initial, target=target))
        assert data["complete"] and not data["steps"]
        assert data["matched"] == sum(bool(t) for t in target)


def test_preview_fracture_odds_and_simulation(monkeypatch):
    import random

    from poe2brain.crafting.pool import CraftingMod, CraftingState
    from poe2brain.models.items import ItemRarity

    monkeypatch.setenv("POE2BRAIN_DESKTOP_RULES", "1.0-preview")
    initial = [*GOALS[:5], None]
    target = [GOALS[0], None, None, None, None, None]
    args = request(mode="odds", initial=initial, target=target, desecrated=GOALS[1])
    data = calculate(args)
    assert data["complete"] and data["weight_patch"] == "0.5.5"
    assert data["fracture"]["chance"] == 0.25
    assert list(sections("craft odds", data)).count(("title", "1.0 預覽 · 破裂石")) == 1
    assert (
        calculate({**args, "target": [GOALS[1], None, None, None, None, None]})["fracture"][
            "chance"
        ]
        == 0
    )
    assert calculate({**args, "target": [None] * 6})["fracture"]["chance"] is None
    for extra in ({"initial": [*GOALS[:4], None, None]}, {"fractured": GOALS[0]}):
        fracture = calculate({**args, **extra})["fracture"]
        assert not fracture["usable"] and fracture["chance"] is None
    with WorkshopPool() as pool:
        base = pool.bases()[WAND]
        options = pool.options(base, 82)
        mods = [CraftingMod.from_entry(options[k], is_desecrated=k == GOALS[1]) for k in GOALS[:5]]
        item = CraftingState(base, 82, ItemRarity.RARE, mods)
        rng = random.Random(17)

        def locked(state):
            after = pool.sample_transition(state, "Fracturing Orb", [], set(), rng)
            return {m.mod_id for m in after.mods if m.fractured}

        assert set.union(*(locked(item) for _ in range(100))) == set(GOALS[:5]) - {GOALS[1]}
        item.mods.pop()
        assert not locked(item)
        monkeypatch.setenv("POE2BRAIN_DESKTOP_RULES", "legacy")
        assert pool.evaluate_action(item, {GOALS[0]}, "Fracturing Orb").hit_probability == 0.25


def test_full_six_affix_route_and_one_click_odds():
    plan = calculate(request(target=GOALS))
    assert plan["complete"] and len(plan["steps"]) == 6
    assert {s["goal"] for s in plan["steps"]} == set(plan["targets"])
    assert all(0 < s["chance"] <= 1 and s["currencies"] for s in plan["steps"])
    odds = calculate(request(target=GOALS, mode="odds"))
    assert odds["odds"] and all(odds["effects"].values())
    assert list(sections("craft plan", plan)) and list(sections("craft odds", odds))


def test_amulet_instructions_without_market(monkeypatch):
    from poe2brain.knowledge.tw_names import tw_name

    monkeypatch.setenv("POE2BRAIN_DESKTOP_RULES", "1.0-preview")
    targets = [
        "AbyssModAmuletAmanamuPrefixArmourFromEquippedBody",
        "IncreasedLife7",
        None,
        "CriticalStrikeChance6",
        "GlobalSpellGemsLevel3",
        None,
    ]
    data = calculate(request(base="Metadata/Items/Amulets/FourAmuletB1c", target=targets))
    assert data["complete"] and "expected_chaos" not in data
    screen = next(r for r in data["routes"] if r["method"] == "screen")
    assert screen["units"]["Omen of Light"] == pytest.approx(screen["units"]["Orb of Annulment"])
    assert screen["units"]["Preserved Collarbone"] == pytest.approx(
        1 + screen["units"]["Omen of Light"]
    )
    lines = sections("craft plan", {**data, "routes": [screen]})
    steps = []
    for tag, text in lines:
        if tag == "recipe_step":
            steps.append({})
        if tag.startswith("recipe_"):
            steps[-1][tag] = text
    assert (
        len(steps) == 5 and "82" in steps[0]["recipe_base"] and "0 條" in steps[0]["recipe_check"]
    )
    assert "T3" in steps[1]["recipe_pass"] and "1/4" in steps[1]["recipe_state"]
    assert "換相同白底" in steps[1]["recipe_branch"]
    assert "若這一步改出" in steps[2]["recipe_branch"]
    assert tw_name("Omen of Dextral Annulment") in steps[2]["recipe_branch"]
    assert "3/4" in steps[3]["recipe_state"] and "後綴 2/2" in steps[3]["recipe_state"]
    assert "先啟用" in steps[4]["recipe_action"] and "靈魂之井" in steps[4]["recipe_action"]
    assert "收手" in steps[4]["recipe_stop"] and "4/4" in steps[4]["recipe_state"]
    assert tw_name("Omen of Light") in steps[4]["recipe_branch"]


def test_blocked_families_and_equipment_limits():
    with pytest.raises(ValueError, match="互斥"):
        calculate(request(target=[None, None, None, "Intelligence8", "Intelligence7", None]))
    with pytest.raises(ValueError, match="等级"):
        calculate(request(ilvl=1, target=GOALS))
    with WorkshopPool() as pool:
        amulet = next(b for b in pool.bases().values() if b.name == "Absent Amulet")
        assert (amulet.max_prefixes, amulet.max_suffixes) == (2, 2)
        jewel = next(b for b in pool.bases().values() if b.name == "Ruby")
        assert (jewel.max_prefixes, jewel.max_suffixes) == (2, 2)


def test_existing_lower_tier_can_be_replaced_unless_fractured():
    item = request(
        initial=[None, None, None, "Intelligence1", None, None],
        target=[None, None, None, None, "Intelligence8", None],
        rarity="rare",
    )
    plan = calculate(item)
    assert plan["complete"] and any(s["removed"] for s in plan["steps"])
    assert not calculate({**item, "fractured": "Intelligence1"})["complete"]


def test_data_interfaces_keep_source_ids_and_do_not_mix_patches():
    import json

    import httpx

    from poe2brain.knowledge.crafting_sources import CardIndex, affixes, repoe_mechanics

    common = {
        "Name": "詞綴",
        "Level": "11",
        "ModGenerationTypeID": "2",
        "ModFamilyList": ["Intelligence"],
        "str": "+智慧",
    }
    payload = {
        "normal": [{**common, "hover": "?s=Data%5CMods%2FIntelligence2"}],
        "essence": [{**common, "Code": "Intelligence2", "Name": "精髓"}],
    }
    rows = affixes("<script>new ModsView(" + json.dumps(payload) + ")</script>")
    assert rows["normal"]["Intelligence2"]["name"] == "詞綴"
    assert rows["essence"]["Intelligence2"]["name"] == "精髓"
    url = "https://cdn.poe2db.tw/cache2/tw/Poe_Data_BaseItemTypes_hover/" + "a" * 64
    index = CardIndex()
    index.feed(f'<a href="Exalted_Orb" data-hover="{url}">崇高石</a>')
    assert index.urls == {"Exalted_Orb": url}

    def handle(req):
        if req.url.host == "api.github.com":
            return httpx.Response(200, json={"sha": "c" * 40})
        assert req.url.path.endswith("exported-version.txt")
        return httpx.Response(200, text="0.6.0")

    old = {"version": "0.5.5", "groups": {"x": [1, "prefix", ["old"]]}}
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert repoe_mechanics(client, old) == old


def test_multi_outcome_essence_has_no_invented_odds():
    req = request(
        initial=[GOALS[0], None, None, None, None, None],
        rarity="magic",
        target=[None, None, None, "Dexterity2", None, None],
    )
    report = calculate({**req, "mode": "odds"})
    assert "Lesser Essence of the Infinite" in report["unknown_odds"]
    plan = calculate(req)
    assert plan["complete"] and plan["steps"][0]["chance"] is None
    assert plan["units"] is None and plan["routes"][0]["once"]
    assert list(sections("craft plan", plan))
    upgraded = calculate(
        request(
            initial=[None, None, None, "Dexterity2", None, None],
            target=[None, None, None, "Dexterity6", None, None],
            mode="odds",
        )
    )
    assert upgraded["matched"] == 0


def test_currency_prefers_card_endpoint_and_reuses_its_content_hash():
    import httpx

    from poe2brain.knowledge.crafting_sources import currency_effect

    card = "https://cdn.poe2db.tw/card"
    detail = "https://poe2db.tw/tw/Exalted_Orb"
    calls = []
    value = '<div class="newItemPopup CurrencyPopup"><div>Exalted Orb</div>'
    value += '<div class="explicitMod">新增詞綴</div></div>'

    def respond(req):
        calls.append(str(req.url))
        return httpx.Response(200, text=value if str(req.url) in (card, detail) else "")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert currency_effect(client, "Exalted Orb", detail, card, None, None) == (
            "新增詞綴",
            card,
        )
        assert currency_effect(client, "Exalted Orb", detail, card, card, "新增詞綴") == (
            "新增詞綴",
            card,
        )
        assert calls == [card]
        assert currency_effect(client, "Exalted Orb", detail, card + "2", None, None) == (
            "新增詞綴",
            detail,
        )
        assert calls == [card, card + "2", detail]


def test_crafting_form_search_selection_and_worker():
    import time
    import tkinter as tk

    from poe2brain.desktop import Workshop

    try:
        root = Workshop(open_crafting=True)
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    try:
        root.update()
        form = root.craft_form
        form.base.entry.focus_force()
        root.update()
        form.base.value.set("Att")
        root.update()
        assert form.base.popup and form.base.listbox.size() >= 1
        assert root.focus_get() == form.base.entry
        form.base.entry.insert("end", "uned Wand")
        root.update()
        assert form.base.listbox.size() >= 1
        option = next(
            i
            for i, text in enumerate(form.base.listbox.get(0, "end"))
            if text == form.base_labels[WAND]
        )
        form.base.accept(option)
        root.update()
        assert form.current == (WAND, 82)
        field = form.fields["target"][3]
        field.entry.focus_force()
        root.update()
        field.value.set("Intelligence8")
        root.update()
        assert field.popup and field.listbox.size() == 1
        field.accept(0)
        assert form.payload()["target"][3] == "Intelligence8"
        assert not any("intelligence7" in text for _, text in form.choices("target", 4))
        root.run()
        deadline = time.monotonic() + 15
        while root.process and time.monotonic() < deadline:
            root.update()
            time.sleep(0.02)
        assert root.last_data and root.last_data.get("complete"), root.last_data
        assert root.last_data["units"] and "market" not in root.last_data
        assert "平均做成一件" in root.output.get("1.0", "end")
        text = root.output
        assert text.tag_ranges("recipe_pass") and text.tag_ranges("step_chance")
        assert text.tag_ranges("material_row")
        action = text.tag_ranges("recipe_action")[:2]
        text.tag_add("sel", *action)
        report = text.get("1.0", "end")
        assert not hasattr(form, "league_box")
        root.geometry("920x720")
        root.update()
        assert text.get("1.0", "end") == report and text.tag_ranges("sel") == action
        split = root.work_area
        _, y = split.sash_coord(0)
        report_height = root.report_panel.winfo_height()
        split.event_generate("<ButtonPress-1>", x=12, y=y + 2)
        split.event_generate("<B1-Motion>", x=12, y=y - 28)
        split.event_generate("<ButtonRelease-1>", x=12, y=y - 28)
        root.update()
        assert root.report_panel.winfo_height() == report_height + 30
        root.set_settings(False)
        root.update()
        root.set_settings(True)
        root.update()
        assert root.report_panel.winfo_height() == report_height + 30
        assert root.last_data["complete"] and form.payload()["target"][3] == "Intelligence8"
        root.selector.current(1)
        root.select_action()
        assert root.craft_form.payload()["target"][3] == "Intelligence8"
    finally:
        root.close()


def test_crafting_layout_recovers_from_invalid_preferences(tmp_path):
    from poe2brain.desktop_split import load_craft_layout, save_craft_layout

    path = tmp_path / "desktop-crafting-layout.json"
    path.write_text("{", encoding="utf-8")
    assert load_craft_layout() == {}
    save_craft_layout(
        {
            "workspace": {"horizontal": 0.58, "vertical": True},
            "positions": {"vertical": -1},
            "heights": {"horizontal": 420, "vertical": "150"},
            "window": {"width": None, "height": 720},
        }
    )
    assert load_craft_layout() == {
        "workspace": {"horizontal": 0.58},
        "positions": {},
        "heights": {"horizontal": 420},
    }


def test_crafting_layout_restored_on_reopen(monkeypatch):
    import tkinter as tk

    from poe2brain.desktop import Workshop
    from poe2brain.desktop_split import load_craft_layout

    monkeypatch.setattr(Workshop, "_open_startup_guide_if_needed", lambda self: None)
    try:
        root = Workshop(open_crafting=True)
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")

    def drag_sash(split, distance):
        x, y = split.sash_coord(0)
        wide = split.direction == "horizontal"
        start = {"x": x + 2 if wide else 12, "y": 12 if wide else y + 2}
        end = {**start}
        end["x" if wide else "y"] += distance
        split.event_generate("<ButtonPress-1>", **start)
        split.event_generate("<B1-Motion>", **end)
        split.event_generate("<ButtonRelease-1>", **end)
        root.update()

    def sizes():
        outer = root.work_area
        inner = root.craft_form.affix_split
        return (
            root.winfo_width(),
            root.winfo_height(),
            outer.sash_coord(0),
            inner.sash_coord(0),
            inner.winfo_height(),
        )

    try:
        root.geometry("900x740")
        root.update()
        outer = root.work_area
        inner = root.craft_form.affix_split
        drag_sash(outer, 19)
        drag_sash(inner, -17)
        grip = root.craft_form.affix_grip
        grip.event_generate("<ButtonPress-1>", x=12, y=2)
        grip.event_generate("<B1-Motion>", x=12, y=32)
        grip.event_generate("<ButtonRelease-1>", x=12, y=32)
        root.update()
        saved = load_craft_layout()
        assert saved["workspace"][outer.direction] == outer.positions[outer.direction]
        assert saved["positions"][inner.direction] == inner.positions[inner.direction]
        assert saved["heights"][inner.direction] == inner.winfo_height()
        root.geometry("900x750")
        root.update()
        before = sizes()
    finally:
        root.close()
    root = Workshop(open_crafting=True)
    try:
        root.update()
        assert sizes() == before
    finally:
        root.close()
