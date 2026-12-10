# SPDX-License-Identifier: GPL-3.0-only
from types import SimpleNamespace

import pytest

from poe2brain import desktop_market as market


def bow(*lines, rarity="RARE"):
    return {
        "baseName": "Obliterator Bow",
        "rarity": rarity,
        "mods": [{"kind": "explicit", "text": line} for line in lines],
    }


def test_local_attack_speed_searches_full_selected_tier_and_keeps_false_flags():
    item = bow("17% increased Attack Speed")
    options = market.market_options(item)
    assert options[0]["tiers"][0]["contains"]
    settings = {
        "rarity": "rare",
        "corrupted": "false",
        "sanctified": "true",
        "ilvl": "75",
        "price": "3.5",
        "currency": "divine",
    }
    query = market.market_query(item, settings, [{"index": 0, "tier": 1}])
    assert query["type"] == "Obliterator Bow"
    assert query["stats"] == [
        {
            "type": "and",
            "filters": [{"id": "explicit.stat_210067635", "value": {"min": 14, "max": 16}}],
        }
    ]
    assert query["filters"]["misc_filters"]["filters"] == {
        "corrupted": {"option": "false"},
        "sanctified": {"option": "true"},
    }
    assert query["filters"]["type_filters"]["filters"]["ilvl"] == {"min": 75}
    assert query["filters"]["trade_filters"]["filters"]["price"] == {"max": 3.5, "option": "divine"}


def test_two_roll_tier_uses_trade_average_and_shows_both_component_ranges():
    item = bow("Adds 43 to 61 Fire Damage")
    top = market.market_options(item)[0]["tiers"][0]
    assert top["range"] == "88–101 至 133–154"
    query = market.market_query(item, {}, [{"index": 0, "tier": 0}])
    assert query["stats"][0]["filters"][0]["value"] == {"min": 110.5, "max": 127.5}


def test_presence_only_and_unselected_affixes_never_copy_the_equipped_roll():
    item = bow(
        "179% increased Physical Damage",
        "79% increased Physical Damage",
        "+4 to Level of all Projectile Skills",
    )
    options = market.market_options(item)
    assert options[0]["tiers"] == options[1]["tiers"] == []
    assert options[2]["tiers"][0]["min"] == options[2]["tiers"][0]["max"] == 4
    query = market.market_query(item, {}, [{"index": 0, "tier": None}, {"index": 1, "tier": None}])
    assert query["stats"][0]["filters"] == [{"id": "explicit.stat_1509134228"}]
    assert query["filters"] == {}
    assert (
        market.market_options(bow("17% increased Attack Speed", rarity="UNIQUE"))[0]["tiers"] == []
    )
    with pytest.raises(ValueError, match="階級"):
        market.market_query(item, {}, [{"index": 0, "tier": 0}])


def test_browser_opens_valid_empty_results_only_after_current_league_search(monkeypatch):
    calls = []

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get_data_leagues(self):
            return [{"id": "Standard", "realm": "poe2"}, {"id": "Other", "realm": "pc"}]

        def search(self, query, *, league):
            calls.append((query, league))
            return SimpleNamespace(
                id="abc", trade_url="https://www.pathofexile.com/trade2/search/poe2/Standard/abc"
            )

    monkeypatch.setattr(market, "Trade2Client", Client)
    monkeypatch.setattr(market.webbrowser, "open_new_tab", lambda url: calls.append(url) or True)
    p = {"item": bow(), "settings": {}, "selected": [], "league": "Other"}
    with pytest.raises(ValueError, match="聯盟"):
        market.open_market(p)
    assert calls == []
    result = market.open_market({**p, "league": "Standard"})
    assert len(calls) == 2 and calls[0][1] == "Standard" and calls[1] == result["url"]
    assert calls[0][0]["status"] == {"option": "securable"}
