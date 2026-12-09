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
def api_quotes(tmp_path, monkeypatch):
    # Seed only the isolated test cache so the native worker exercises its real
    # market-loading entry point without the network or a player's saved prices.
    from poe2brain.crafting.planner import DEFAULT_CRAFTING_PRICES_EX
    from poe2brain.http import get_cached_json
    from poe2brain.trade.craft_market import LEAGUES

    monkeypatch.setenv("POE2BRAIN_CACHE_DIR", str(tmp_path))
    name = "Fixture League"
    with WorkshopPool() as p:
        prices = {lv.name: DEFAULT_CRAFTING_PRICES_EX.get(lv.name, 10.0) for lv in p.list_levers()}
    prices.update({"Exalted Orb": 1.0, "Chaos Orb": 20.0})
    get_cached_json(LEAGUES, fetcher=lambda: {"result": [{"id": name, "realm": "poe2"}]})
    get_cached_json(
        "desktop-crafting-quotes-v1",
        params={"league": name},
        fetcher=lambda: {
            "league": name,
            "prices": prices,
            "ex_per_chaos": 20.0,
            "source": "test",
            "fetched_at": "2026-11-27T16:00:00+00:00",
        },
    )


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
    from poe2brain.crafting import initial_upgrade, workshop

    def inspect_input(pool, state, options, code, objective):
        assert code == "loaded" and objective == "ehp"
        assert [(m.mod_id, m.fractured) for m in state.mods] == [("Intelligence8", True)]
        return {"initial_upgrade": True}

    monkeypatch.setattr(initial_upgrade, "recommend", inspect_input)
    monkeypatch.setattr(workshop, "load_market", lambda *_: pytest.fail("unexpected market access"))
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
    assert all(0 < s["chance"] <= 1 and s["cost"] > 0 for s in plan["steps"])
    odds = calculate(request(target=GOALS, mode="odds"))
    assert odds["odds"] and all(odds["effects"].values())
    assert list(sections("craft plan", plan)) and list(sections("craft odds", odds))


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
        assert root.last_data["expected_chaos"] > 0
        assert root.last_data["market"]["league"] == "Fixture League"
        root.selector.current(1)
        root.select_action()
        assert root.craft_form.payload()["target"][3] == "Intelligence8"
    finally:
        root.close()
