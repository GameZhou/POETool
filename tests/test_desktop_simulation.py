# SPDX-License-Identifier: GPL-3.0-only
import random

import pytest

from poe2brain.desktop_web import Workshop


def post(app, action, **payload):
    return app.post(f"simulation/{action}", {"revision": app.simulation.revision, **payload})


def normal():
    return "稀有度: 普通\n黃玉戒指\n--------\n物品等級: 82\n--------\n+23% 閃電抗性 (固定詞綴)"


def test_clipboard_rolls_compose_and_rejected_click_never_spends():
    app = Workshop()
    app.simulation.rng = random.Random(33)
    start = post(app, "import", raw=normal())
    assert len(start["currencies"]) == len({c["id"] for c in start["currencies"]}) >= 290
    assert start["original"] == start["current"]
    assert start["original"]["base"] == "黃玉戒指"
    assert "23%" in start["original"]["mods"][0][1]
    first = post(app, "use", id="orb_of_transmutation")
    assert first["current"]["rarity"] == "magic"
    with pytest.raises(ValueError, match="已更新"):
        app.post("simulation/use", {"revision": start["revision"], "id": "orb_of_augmentation"})
    with pytest.raises(ValueError):
        post(app, "use", id="orb_of_transmutation")
    assert app.get("simulation", {}) == first
    result = post(app, "use", id="orb_of_augmentation")
    assert result["current"]["mods"][:-1] == first["current"]["mods"]
    post(app, "use", id="regal_orb")
    for _ in range(3):
        result = post(app, "use", id="exalted_orb")
    assert result["original"] == start["original"]
    assert len(result["current"]["mods"]) == 7
    assert result["total"] == 6
    assert next(s["count"] for s in result["spent"] if s["id"] == "exalted_orb") == 3
    with pytest.raises(ValueError, match="已滿"):
        post(app, "use", id="exalted_orb")
    result = post(app, "reset")
    assert result["current"] == start["original"] and not result["spent"]


def test_bd_corruption_and_fresh_base_do_not_edit_original():
    app = Workshop()
    gear = dict(
        baseName="Warmonger Bow",
        title="Test Bow",
        rarity="RARE",
        itemLevel=82,
        corrupted=True,
        runeSockets=2,
        runes=["Iron Rune"],
        mods=[{"kind": "explicit", "text": "176% increased Physical Damage"}],
    )
    original = post(app, "import", gear=gear)["original"]
    assert original["flags"] and original["sockets"] == 2 and "176%" in original["mods"][0][1]
    architect = next(
        c["id"]
        for c in app.get("simulation", {})["currencies"]
        if c["english"] == "Architect's Orb"
    )
    result = post(app, "use", id=architect)
    assert result["total"] == 1 and (
        result["current"]["destroyed"] or "雙重腐化" in result["current"]["flags"]
    )
    result = post(app, "base")
    assert result["original"] == original and not result["current"]["flags"]
    assert result["current"]["rarity"] == "normal" and result["current"]["sockets"] == 0
    assert not result["spent"]
    result = post(app, "use", id="orb_of_alchemy")
    assert result["current"]["rarity"] == "rare" and len(result["current"]["mods"]) == 4
    assert gear["mods"][0]["text"].startswith("176%")
    assert post(app, "reset")["current"] == original


def test_omen_and_desecration_accounting():
    app = Workshop()
    post(app, "import", raw=normal())
    post(app, "use", id="orb_of_alchemy")
    ready = post(app, "use", id="omen_of_greater_exaltation")
    assert ready["total"] == 1
    with pytest.raises(ValueError, match="預兆"):
        post(app, "use", id="divine_orb")
    result = post(app, "use", id="exalted_orb")
    assert result["total"] == 3 and not result["armed"]
    assert len(result["current"]["mods"]) == 7
    result = post(app, "use", id="preserved_collarbone")
    assert len(result["pending"]) == 3
    with pytest.raises(ValueError):
        post(app, "reveal", id="stale")
    done = post(app, "reveal", id=result["pending"][0]["id"])
    assert done["total"] == 4 and not done["pending"]
    assert any("褻瀆" in label for label, _ in done["current"]["mods"])


def test_invalid_import_preserves_current_progress():
    app = Workshop()
    post(app, "import", raw=normal())
    start = post(app, "use", id="orb_of_transmutation")
    with pytest.raises(ValueError):
        post(app, "import", raw="not an item")
    assert app.get("simulation", {}) == start


def test_essence_branches_offer_specific_attributes():
    app = Workshop()
    post(
        app,
        "import",
        gear=dict(
            baseName="Topaz Ring",
            rarity="MAGIC",
            itemLevel=82,
            mods=[{"kind": "explicit", "text": "+50 to maximum Life"}],
        ),
    )
    result = post(app, "use", id="essence_of_the_infinite")
    assert {m["id"] for m in result["pending"]} == {"Dexterity4", "Strength4", "Intelligence4"}
    final = post(app, "reveal", id="Dexterity4")
    assert final["current"]["mods"][-1][1].endswith("敏捷")


def test_catalyst_changes_live_values_without_scaling_its_own_previous_result():
    app = Workshop()
    gear = dict(
        baseName="Topaz Ring",
        rarity="RARE",
        itemLevel=82,
        mods=[{"kind": "explicit", "text": "+100 to maximum Life"}],
    )
    start = post(app, "import", gear=gear)
    for amount in range(1, 4):
        result = post(app, "use", id="flesh_catalyst")
        assert result["current"]["quality"] == amount
        assert str(100 + amount) in result["current"]["mods"][0][1]
    result = post(app, "use", id="neural_catalyst")
    assert (
        result["current"]["quality"] == 1 and result["current"]["mods"] == start["original"]["mods"]
    )
    assert result["total"] == 4 and result["original"] == start["original"]


def test_explicit_corruption_branch_preserves_item_and_is_charged_once():
    app = Workshop()
    start = post(app, "import", raw=normal())
    waiting = post(app, "use", id="vaal_orb")
    assert "enchant" in [c["id"] for c in waiting["pending"]]
    result = post(app, "reveal", id="enchant")
    assert result["total"] == 1 and result["current"]["flags"] == ["已腐化"]
    assert result["original"] == start["original"] and result["current"]["mods"][-1][0] == "腐化"
