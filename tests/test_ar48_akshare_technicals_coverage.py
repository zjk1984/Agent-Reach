# -*- coding: utf-8
"""AR-48: akshare technicals failures must not drag D1 portfolio quote coverage."""

from datetime import datetime, timezone
from unittest.mock import patch

from agent_reach.daily_run.auditor import run_data_audit
from agent_reach.daily_run.quote_coverage import (
    portfolio_coverage_health,
    portfolio_quote_coverage,
    portfolio_technicals_coverage,
    symbol_has_live_quote,
    symbol_has_technicals,
)
from agent_reach.daily_run.settings import load_settings


def test_symbol_has_live_quote_ignores_missing_ma20():
    row = {"code": "688008", "price": 10.0, "change_pct": 1.0, "quote_source": "eastmoney"}
    enriched = {"688008": {"ma20": None}}
    assert symbol_has_live_quote(row, enriched) is True
    assert symbol_has_technicals(row, enriched) is False


def test_portfolio_quote_coverage_ok_when_only_technicals_missing():
    pf = {
        "holdings": [
            {
                "code": "688008",
                "name": "A",
                "price": 10.0,
                "change_pct": 1.0,
                "quote_source": "eastmoney",
            },
        ],
        "watchlist": [{"code": "603986", "name": "B", "price": 20.0, "change_pct": -1.0, "source": "eastmoney"}],
    }
    enriched = {
        "688008": {"price": 10.0, "change_pct": 1.0, "source": "eastmoney"},
        "603986": {"price": 20.0, "change_pct": -1.0, "source": "eastmoney"},
    }
    quote_cov = portfolio_quote_coverage(
        pf, enriched, settings={"data_audit": {"min_quote_coverage_pct": 0.8}}
    )
    tech_cov = portfolio_technicals_coverage(pf, enriched, settings={"data_audit": {}})
    assert quote_cov["coverage_pct"] == 100.0
    assert quote_cov["below_threshold"] is False
    assert tech_cov["coverage_pct"] == 0.0
    assert tech_cov["below_threshold"] is True


def test_auditor_blocks_quote_not_technicals():
    settings = {
        **load_settings(),
        "data_audit": {
            **load_settings().get("data_audit", {}),
            "quote_coverage_mode": "block",
            "technicals_coverage_mode": "warn",
            "min_quote_coverage_pct": 0.8,
            "min_technicals_coverage_pct": 0.8,
        },
    }
    snap = {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "code": "688008",
        "name": "测试",
        "price": 10,
        "reference_price": 10,
        "ma20": None,
        "sources": {
            "quote": {"summary": "ok"},
            "flow": {"summary": "ok"},
            "sentiment": {"summary": "ok"},
        },
        "portfolio": {
            "holdings": [
                {
                    "code": "688008",
                    "name": "A",
                    "price": 10.0,
                    "change_pct": 1.0,
                    "quote_source": "eastmoney",
                },
            ],
            "watchlist": [],
        },
        "watchlist": [],
        "quote_fetch": {"coverage_pct": 100.0, "errors": {}},
        "technicals_fetch": {
            "coverage_pct": 0.0,
            "akshare_failed_codes": ["688008"],
            "errors": {"688008": "RemoteDisconnected"},
        },
    }
    result = run_data_audit(snap, settings)
    assert result.passed is True
    assert any("技术面覆盖" in w for w in result.warnings)
    assert any("akshare" in w for w in result.warnings)
    assert not any("行情覆盖" in i for i in result.issues)


def test_auditor_still_blocks_low_quote_coverage():
    settings = {
        **load_settings(),
        "data_audit": {
            **load_settings().get("data_audit", {}),
            "quote_coverage_mode": "block",
            "technicals_coverage_mode": "warn",
            "min_quote_coverage_pct": 0.8,
        },
    }
    snap = {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "code": "688008",
        "name": "测试",
        "price": 10,
        "reference_price": 10,
        "ma20": 9.5,
        "sources": {
            "quote": {"summary": "ok"},
            "flow": {"summary": "ok"},
            "sentiment": {"summary": "ok"},
        },
        "portfolio": {
            "holdings": [
                {"code": "688008", "name": "A", "price": 10.0, "quote_source": "eastmoney", "ma20": 9.5},
                {"code": "600000", "name": "C", "price": 10.0, "quote_source": "eastmoney", "ma20": 9.5},
                {"code": "600519", "name": "D", "price": 10.0, "quote_source": "eastmoney", "ma20": 9.5},
                {"code": "000001", "name": "E", "price": 10.0, "quote_source": "eastmoney", "ma20": 9.5},
            ],
            "watchlist": [
                {"code": "603986", "name": "B"},
                {"code": "000725", "name": "F"},
                {"code": "002273", "name": "G"},
                {"code": "601138", "name": "H"},
            ],
        },
        "watchlist": [
            {"code": "603986", "name": "B"},
            {"code": "000725", "name": "F"},
            {"code": "002273", "name": "G"},
            {"code": "601138", "name": "H"},
        ],
        "quote_fetch": {"coverage_pct": 50.0, "errors": {"603986": "missing", "000725": "missing", "002273": "missing"}},
    }
    result = run_data_audit(snap, settings)
    assert result.passed is False
    assert any("行情覆盖" in i for i in result.issues)


@patch("agent_reach.daily_run.akshare_adapter.fetch_technicals", side_effect=RuntimeError("network"))
@patch(
    "agent_reach.daily_run.xueqiu_technicals.fetch_technicals",
    side_effect=RuntimeError("xq down"),
)
def test_snapshot_attaches_technicals_fetch_separate_from_quotes(_mock_xq, _mock_ak):
    from agent_reach.daily_run.quote_fetch import QuoteFetchResult
    from agent_reach.daily_run.snapshot_builder import build_snapshot

    portfolio = {
        "primary_code": "688008",
        "holdings": [
            {"code": "688008", "name": "澜起", "shares": 100, "cost": 200.0, "ma20": 198.0},
        ],
        "watchlist": [],
    }
    router_quotes = QuoteFetchResult(
        quotes={
            "688008": {"code": "688008", "price": 205.0, "change_pct": 1.0, "source": "eastmoney"},
        },
        sources_used=["eastmoney"],
    )

    class _Router:
        settings = {}

        def get_live_quotes(self, codes, force_refresh=False, ttl_seconds=30):
            return dict(router_quotes.quotes)

        def d1_quote_fetch_meta_for(self, codes):
            return {"coverage_pct": 100.0, "sources_used": ["eastmoney"], "errors": {}}

        def get_macro_context(self, pf, workflow="intraday"):
            return {"sources": {}, "mss_breakdown": {}}

        def get_provenance_status(self):
            return {"d1_quotes": {"status": "healthy"}}

    with patch("agent_reach.daily_run.data_router.get_market_data_router", return_value=_Router()):
        with patch("agent_reach.daily_run.snapshot_builder.load_daily_cache", return_value={}):
            with patch("agent_reach.daily_run.snapshot_builder.save_daily_cache"):
                snap = build_snapshot(portfolio, report_type="premarket", enrich=True)

    assert snap["quote_fetch"]["coverage_pct"] == 100.0
    assert snap["quote_fetch"].get("errors") in ({}, None)
    assert "technicals_fetch" in snap
    assert snap["technicals_fetch"].get("akshare_failed_codes") == ["688008"]
    health = portfolio_coverage_health(snap, settings={"data_audit": {"min_quote_coverage_pct": 0.8}})
    assert health["blocking_ok"] is True
    assert health["quote"]["coverage_pct"] == 100.0