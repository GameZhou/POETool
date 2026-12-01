# SPDX-License-Identifier: GPL-3.0-only

import pytest

from poe2brain.crafting import affordable
from poe2brain.crafting.follow import assess
from poe2brain.models.builds import ItemUpgradeDiff

HELMET = [
    "+201 to Evasion Rating",
    "90% increased Evasion Rating",
    "+35% to Fire Resistance",
    "+45% to Lightning Resistance",
    "Gain Deflection Rating equal to 22% of Evasion Rating",
    "39% increased Evasion Rating",
    "+43 to maximum Life",
]


def clipboard(lines):
    return (
        "Rarity: Rare\nGrim Shelter\nFreebooter Cap\n--------\nItem Level: 82\n--------\n"
        + "\n".join(lines)
    )


def setup_report(monkeypatch, mods, *, rune):
    socket = (
        "Sockets: S\nRune: Perfect Iron Rune\nImplicits: 1\n"
        "{enchant}{rune}20% increased Armour, Evasion and Energy Shield"
        if rune
        else "Implicits: 0"
    )
    raw = (
        "Rarity: RARE\nGrim Shelter\nFreebooter Cap\nItem Level: 82\n"
        + socket
        + "\n"
        + "\n".join(m["text"] for m in mods)
    )
    xml = f'<PathOfBuilding2><Items><Item id="1">{raw}</Item></Items></PathOfBuilding2>'
    monkeypatch.setattr(affordable, "decode_pob2_code_to_xml", lambda _: xml)
    market = {
        "league": "fixture",
        "ex_per_chaos": 2,
        "prices": {"Chaos Orb": 2, "Soul Core of Tacati": 1.5, "Perfect Iron Rune": 180},
    }
    monkeypatch.setattr(affordable, "load_market", lambda **_: market)

    class Service:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def load_build(self, _):
            pass

        def diff_items_batch(self, texts, target_slot):
            return [
                ItemUpgradeDiff(
                    equipment_slot=target_slot,
                    candidate_item_text=t,
                    total_ehp_pct=2
                    if ("Rune: Soul Core of Tacati" in t or "to Chaos Resistance" in t)
                    else 0,
                )
                for t in texts
            ]

    monkeypatch.setattr(affordable, "BuildService", lambda **_: Service())
    monkeypatch.setattr(affordable, "Pob2Bridge", lambda **_: None)
    item = {
        "slot": "Helmet",
        "type": "Helmet",
        "itemId": 1,
        "rarity": "RARE",
        "itemLevel": 82,
        "baseName": "Freebooter Cap",
        "runeSockets": int(rune),
        "runes": ["Perfect Iron Rune"] if rune else [],
        "mods": mods,
    }
    report = {
        "equipment_build_code": "snapshot",
        "identity": {"level": 96},
        "suggestions": {
            "affixes": [
                {
                    "slot": "Helmet",
                    "metric": "TotalEHP",
                    "craft_weights": {"#% to Chaos Resistance": 1},
                }
            ]
        },
    }
    return report, item


def test_budget_routes_compare_keep_socket_and_check_the_actual_paste(monkeypatch):
    report, item = setup_report(
        monkeypatch, [{"kind": "explicit", "text": s} for s in HELMET], rune=True
    )
    route = affordable.recommend(report, item, 50)
    assert route["socket"]["new"] == "Soul Core of Tacati"
    assert route["socket"]["restore"] == 90
    assert route["maximum"] == route["expected"] == 0.75
    assert route["cap"] == 1 and route["success"] == 1 and len(route["protected"]) == 6
    assert "cap" not in affordable.recommend(report, item, 50, keep_sockets=True)
    assert "cap" not in affordable.recommend(report, item, 0.74)
    assert assess(route, clipboard(HELMET))["status"] == "继续"
    assert assess(route, clipboard(HELMET), attempts=1)["status"] == "停手"
    for line in ("+13% to Chaos Resistance (rune)", "+13%混沌抗性 （符文）"):
        assert assess(route, clipboard([line, *HELMET]), attempts=1)["status"] == "达标停手"
    assert (
        assess(route, clipboard(["+13% to Chaos Resistance (rune)", *HELMET[1:]]), attempts=1)[
            "status"
        ]
        == "停手"
    )


def test_single_editable_affix_can_retry_within_shared_cap(monkeypatch):
    report, item = setup_report(
        monkeypatch,
        [
            {"kind": "explicit", "text": "+201 to Evasion Rating", "fractured": True},
            {"kind": "explicit", "text": "+40 to Accuracy Rating"},
        ],
        rune=False,
    )
    plan = affordable.recommend(report, item, 500)
    assert plan["removed"] and len(plan["protected"]) == 1
    assert plan["currencies"] == ["Chaos Orb"] and plan["cap"] == 500
    assert 0 < plan["chance"] < plan["success"] <= 1
    miss = clipboard(["+201 to Evasion Rating (fractured)", "+10% to Fire Resistance"])
    assert assess(plan, miss, attempts=2)["status"] == "继续"
    assert assess(plan, miss, attempts=500)["status"] == "停手"
    assert assess(plan, miss, attempts=2, remaining=0.9)["status"] == "停手"
    success = clipboard(["+201 to Evasion Rating (fractured)", "+23% to Chaos Resistance"])
    assert assess(plan, success, attempts=500)["status"] == "达标停手"


def test_capped_odds_and_unspent_budget():
    assert affordable.capped_attempts(0.1, 0.3, 0.25, True) == pytest.approx(
        (3, 1 - 0.75**3, 0.1 * (1 - 0.75**3) / 0.25)
    )
    assert affordable.capped_attempts(1, 50, 0.25, False) == (1, 0.25, 1)
    assert affordable.capped_attempts(2, 1, 0.5, True) == (0, 0, 0)
    assert affordable.capped_attempts(2, 50, 1, True) == (1, 1, 2)
    assert "cap" not in affordable.recommend({}, {}, 0)
    with pytest.raises(ValueError):
        affordable.recommend({}, {}, float("nan"))
