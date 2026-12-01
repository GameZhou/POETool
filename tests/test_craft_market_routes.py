# SPDX-License-Identifier: GPL-3.0-only
"""Route-level costs, market isolation and numerical stability."""

import pytest

from poe2brain.crafting import workshop
from poe2brain.crafting.route_cost import absorption_values
from poe2brain.desktop_results import craft_sections
from poe2brain.trade.craft_market import quotes_from_payloads, trading_leagues

WAND = "Metadata/Items/Weapons/OneHandWeapons/Wands/FourWand3"


def test_currency_cross_rate_and_market_isolation():
    core = {"primary": "divine", "rates": {"exalted": 400, "chaos": 20}}
    table = {
        "core": core,
        "items": [{"id": "regal", "name": "Regal Orb"}],
        "lines": [{"id": "regal", "primaryValue": 0.1}],
    }
    snapshot = quotes_from_payloads("A", {"Currency": table})
    assert snapshot["ex_per_chaos"] == 20
    assert snapshot["prices"]["Regal Orb"] / snapshot["ex_per_chaos"] == 2
    with pytest.raises(ValueError, match="汇率"):
        quotes_from_payloads("B", {"Essences": {}})
    rows = {
        "result": [
            {"realm": "poe2", "id": n} for n in ("Season", "HC Season", "Standard", "Hardcore")
        ]
    }
    assert trading_leagues(rows) == ["Season"]


def test_absorption_includes_failed_clicks_and_all_recovery_branches():
    # Five per attempt. Half fail and cost two to restore the initial state.
    assert absorption_values([(5, 0.5, {1: 0.5}), (2, 0.0, {0: 1.0})]) == pytest.approx([12, 14])
    assert absorption_values([(1, 1e-18, {0: 1.0})])[0] == pytest.approx(1e18)
    assert absorption_values([(1, 0.0, {0: 1.0})]) is None


def market(prices):
    return {
        "league": "Test",
        "ex_per_chaos": 5.0,
        "prices": prices,
        "source": "fixture",
        "fetched_at": "2026-11-27T10:00:00+00:00",
    }


def craft(**kw):
    return {
        "base": WAND,
        "ilvl": 82,
        "rarity": "rare",
        "mode": "plan",
        "initial": [None] * 6,
        "target": [None] * 5 + ["Intelligence8"],
        **kw,
    }


def test_exact_one_affix_cost_and_market_sensitive_ranking(monkeypatch):
    prices = {"Exalted Orb": 1.0, "Orb of Annulment": 3.0}
    monkeypatch.setattr(workshop, "load_market", lambda _: market(prices))
    d = workshop.calculate(craft())
    p = d["routes"][0]["steps"][0]["chance"]
    assert d["expected_chaos"] == pytest.approx((1 + (1 - p) * 3) / p / 5)
    prices["Perfect Exalted Orb"] = 0.01
    d = workshop.calculate(craft(budget=True))
    totals = [r["expected_chaos"] for r in d["routes"]]
    assert len(totals) >= 2 and totals == sorted(totals)
    assert d["routes"][0]["steps"][0]["currencies"] == ["Perfect Exalted Orb"]
    assert 0 < d["quantiles"]["p50"] <= d["quantiles"]["p95"]
    assert list(craft_sections(d))


def test_missing_quotes_do_not_price_an_unrepeatable_success_path(monkeypatch):
    monkeypatch.setattr(workshop, "load_market", lambda _: market({"Exalted Orb": 1.0}))
    d = workshop.calculate(craft())
    assert d["complete"] and d["expected_chaos"] is None and d["routes"] == []

    def offline(_):
        raise ConnectionError("offline")

    monkeypatch.setattr(workshop, "load_market", offline)
    d = workshop.calculate(craft())
    assert "error" in d["market"] and d["expected_chaos"] is None
    assert all(s["cost_chaos"] is None for s in d["steps"])
    assert workshop.calculate(craft(initial=[None] * 5 + ["Intelligence8"]))["expected_chaos"] == 0
