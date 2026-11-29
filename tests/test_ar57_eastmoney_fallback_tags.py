# -*- coding: utf-8
"""AR-57: per-row eastmoney_fallback markers on snapshot quotes."""

from __future__ import annotations

from unittest.mock import patch

from agent_reach.daily_run.quote_coverage import tag_snapshot_quote_fallbacks
from agent_reach.daily_run.quote_fetch import QuoteFetchResult
from agent_reach.daily_run.snapshot_builder import build_snapshot


def test_tag_snapshot_eastmoney_fallback_on_rows():
    snap = {
        "code": "600519",
        "quote_fetch": {"primary_source": "eastmoney"},
        "portfolio": {
            "holdings": [
                {"code": "600519", "price": 1.0, "quote_source": "eastmoney"},
                {"code": "600000", "price": 2.0, "quote_source": "xueqiu"},
            ],
        },
        "watchlist": [{"code": "688008", "price": 3.0, "quote_source": "akshare_spot_em"}],
    }
    tag_snapshot_quote_fallbacks(snap)
    assert snap["has_eastmoney_fallback"] is True
    assert snap.get("quote_source") == "eastmoney"
    assert "eastmoney_fallback" not in snap["portfolio"]["holdings"][0]
    assert snap["portfolio"]["holdings"][1]["eastmoney_fallback"] is True
    assert snap["watchlist"][0]["eastmoney_fallback"] is True


def test_tag_snapshot_skips_cost_fallback():
    snap = {
        "code": "600519",
        "quote_fetch": {"primary_source": "eastmoney"},
        "portfolio": {
            "holdings": [{"code": "600519", "price": 10.0, "quote_source": "cost_fallback"}],
        },
        "watchlist": [],
    }
    tag_snapshot_quote_fallbacks(snap)
    assert snap.get("has_eastmoney_fallback") is False
    assert "eastmoney_fallback" not in snap["portfolio"]["holdings"][0]
    assert snap.get("quote_source") == "cost_fallback"


def test_build_snapshot_applies_eastmoney_fallback_tags():
    from agent_reach.daily_run.data_router import MarketDataRouter

    portfolio = {
        "primary_code": "688008",
        "holdings": [
            {"code": "688008", "name": "澜起科技", "shares": 100, "cost": 255.87},
            {"code": "002273", "name": "水晶光电", "shares": 300, "cost": 33.81},
        ],
        "watchlist": [],
    }
    router = MarketDataRouter(settings={"quote_fetch": {"sources": ["eastmoney", "xueqiu", "akshare"]}})

    def _fetch(codes, settings=None):
        return QuoteFetchResult(
            quotes={
                "688008": {"code": "688008", "price": 260.0, "change_pct": 1.0, "source": "eastmoney"},
                "002273": {"code": "002273", "price": 32.0, "change_pct": -0.5, "source": "xueqiu"},
            },
            sources_used=["eastmoney", "xueqiu"],
        )

    with patch("agent_reach.daily_run.data_router.fetch_quotes_map", side_effect=_fetch):
        with patch("agent_reach.daily_run.data_router.get_market_data_router", return_value=router):
            with patch("agent_reach.daily_run.snapshot_builder.load_daily_cache", return_value={}):
                with patch(
                    "agent_reach.daily_run.snapshot_builder._attach_technicals",
                    side_effect=lambda quote, code, **kwargs: quote,
                ):
                    snap = build_snapshot(portfolio, report_type="intraday", enrich=True)

    assert snap.get("quote_source") == "eastmoney"
    assert snap.get("has_eastmoney_fallback") is True
    holdings = {h["code"]: h for h in (snap.get("portfolio") or {}).get("holdings") or []}
    assert "eastmoney_fallback" not in holdings["688008"]
    assert holdings["002273"].get("eastmoney_fallback") is True
    qf = snap.get("quote_fetch") or {}
    assert qf.get("per_code_sources", {}).get("002273") == "xueqiu"