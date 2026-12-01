# SPDX-License-Identifier: GPL-3.0-only
"""A single, league-scoped exchange snapshot for desktop crafting comparisons."""

import math
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime

from poe2brain.config import POENINJA_POE2_BASE_URL
from poe2brain.http import Poe2HttpClient, get_cached_json
from poe2brain.trade.economy import _extract_ninja_exalted_price

LEAGUES = "https://www.pathofexile.com/api/trade2/data/leagues"
OVERVIEW = POENINJA_POE2_BASE_URL + "/economy/exchange/current/overview"
TYPES = ("Currency", "Essences", "Ritual", "Abyss", "Verisium", "Expedition")
TTL = 600


def trading_leagues(payload):
    return [
        row["id"]
        for row in payload["result"]
        if row.get("realm") == "poe2"
        and row.get("id")
        and row["id"] not in ("Standard", "Hardcore")
        and not row["id"].startswith(("HC ", "Hardcore ", "SSF "))
    ]


def current_leagues(client=None):
    payload = get_cached_json(LEAGUES, client=client, ttl_seconds=TTL, allow_stale_on_error=False)
    return trading_leagues(payload)


def quotes_from_payloads(league, payloads):
    prices = {}
    for payload in payloads.values():
        core = payload.get("core", {})
        items = {row["id"]: row["name"] for row in payload.get("items", ())}
        for row in payload.get("lines", ()):
            value = _extract_ninja_exalted_price(row, core)
            if row["id"] in items and value and math.isfinite(value):
                prices[items[row["id"]]] = value
    core = payloads.get("Currency", {}).get("core", {})
    rates = core.get("rates", {})
    if (
        core.get("primary") == "divine"
        and rates.get("exalted", 0) > 0
        and rates.get("chaos", 0) > 0
    ):
        prices["Chaos Orb"] = rates["exalted"] / rates["chaos"]
    if not prices.get("Chaos Orb") or not math.isfinite(prices["Chaos Orb"]):
        raise ValueError("当前赛季没有可用的混沌石汇率。")
    prices["Exalted Orb"] = 1.0
    return {
        "league": league,
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": "poe.ninja",
        "ex_per_chaos": prices["Chaos Orb"],
        "prices": prices,
        "missing_categories": [k for k in TYPES if not payloads.get(k, {}).get("lines")],
    }


def load_market(selected="", *, upgrades=False, socketables=False):
    with closing(Poe2HttpClient(timeout=12)) as client:
        leagues = current_leagues(client)
        league = selected or next(iter(leagues), None)
        if not league or league not in leagues:
            raise ValueError("当前交易赛季无法确认，请重新选择赛季。")

        def fetch():
            def category(name):
                try:
                    return client.get_json(OVERVIEW, params={"league": league, "type": name})
                except Exception:
                    return {}

            types = (*TYPES, "UncutGems", "Delirium") if upgrades else TYPES
            if socketables:
                types = (*types, "Runes", "SoulCores", "Idols")
            with ThreadPoolExecutor(max_workers=3) as workers:
                groups = dict(zip(types, workers.map(category, types), strict=True))
            return quotes_from_payloads(league, groups)

        snapshot = get_cached_json(
            "desktop-budget-craft-quotes-v1"
            if socketables
            else ("desktop-workshop-quotes-v3" if upgrades else "desktop-crafting-quotes-v1"),
            params={"league": league},
            fetcher=fetch,
            ttl_seconds=TTL,
            allow_stale_on_error=False,
        )
        return {**snapshot, "leagues": leagues}
