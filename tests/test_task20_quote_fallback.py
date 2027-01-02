# -*- coding: utf-8
"""TASK-20: non-EastMoney quote fallback + per-source error traces."""

from unittest.mock import patch

from agent_reach.daily_run.quote_fetch import (
    QuoteFetchResult,
    _SourceFetchOutcome,
    _parse_sina_stock_line,
    _parse_tencent_stock_line,
    fetch_quotes_map,
)


class TestSinaTencentParsers:
    def test_parse_sina_stock_line(self):
        line = 'var hq_str_sh600000="浦发银行,10.00,9.90,10.05,10.10,9.95,0,0,12345,9876543"'
        row = _parse_sina_stock_line(line, market_symbol="sh600000")
        assert row is not None
        assert row["code"] == "600000"
        assert row["price"] == 10.05
        assert row["source"] == "sina"

    def test_parse_tencent_stock_line(self):
        line = 'v_sh600000="51~浦发银行~600000~10.05~9.90~10.00~5000~10.04"'
        row = _parse_tencent_stock_line(line, market_symbol="sh600000")
        assert row is not None
        assert row["code"] == "600000"
        assert row["price"] == 10.05
        assert row["source"] == "tencent"


class TestQuoteFallbackChain:
    def test_eastmoney_fail_sina_success(self):
        def fake_eastmoney(codes, **_kw):
            return _SourceFetchOutcome(
                errors={c: f"eastmoney: empty_response" for c in codes},
            )

        def fake_xueqiu(codes, **_kw):
            return _SourceFetchOutcome(
                errors={c: "xueqiu: empty_response" for c in codes},
            )

        def fake_sina(codes, **_kw):
            return _SourceFetchOutcome(
                quotes={
                    c: {
                        "code": c,
                        "name": "test",
                        "price": 11.0,
                        "change_pct": 0.0,
                        "reference_price": 11.0,
                        "source": "sina",
                    }
                    for c in codes
                }
            )

        settings = {
            "quote_fetch": {"sources": ["eastmoney", "xueqiu", "sina"], "max_retries": 0},
        }
        with patch("agent_reach.daily_run.quote_fetch._fetch_eastmoney", side_effect=fake_eastmoney), patch(
            "agent_reach.daily_run.quote_fetch._fetch_xueqiu", side_effect=fake_xueqiu
        ), patch("agent_reach.daily_run.quote_fetch._fetch_sina", side_effect=fake_sina):
            res = fetch_quotes_map(["600000"], settings=settings)

        assert "600000" in res.quotes
        assert res.quotes["600000"]["source"] == "sina"
        assert "sina" in res.sources_used
        assert "600000" not in res.errors
        assert "eastmoney: empty_response" in res.source_traces["600000"]

    def test_all_sources_empty_records_errors(self):
        def empty_em(codes, **_kw):
            return _SourceFetchOutcome(
                errors={c: "eastmoney: empty_response" for c in codes},
            )

        def empty_sina(codes, **_kw):
            return _SourceFetchOutcome(errors={c: "sina: empty_response" for c in codes})

        settings = {
            "quote_fetch": {"sources": ["eastmoney", "sina"], "max_retries": 0},
        }
        with patch("agent_reach.daily_run.quote_fetch._fetch_eastmoney", side_effect=empty_em), patch(
            "agent_reach.daily_run.quote_fetch._fetch_sina", side_effect=empty_sina
        ):
            res = fetch_quotes_map(["600000"], settings=settings)

        assert "600000" not in res.quotes
        assert "600000" in res.errors
        assert len(res.source_traces.get("600000", [])) >= 2

    def test_xueqiu_degraded_flag_without_token(self):
        settings = {
            "quote_fetch": {"sources": ["xueqiu"], "max_retries": 0},
        }

        def fake_xueqiu(codes, **_kw):
            return _SourceFetchOutcome(errors={c: "xueqiu: empty_response" for c in codes})

        with patch("agent_reach.daily_run.quote_fetch._fetch_xueqiu", side_effect=fake_xueqiu), patch(
            "agent_reach.daily_run.quote_fetch._xueqiu_degraded_flag",
            return_value=True,
        ):
            res = fetch_quotes_map(["600000"], settings=settings)

        assert res.flags.get("xueqiu_degraded") is True
        assert res.errors["600000"] == "xueqiu: empty_response"

    def test_xueqiu_degraded_when_token_present_but_fetch_fails(self):
        settings = {
            "quote_fetch": {"sources": ["xueqiu"], "max_retries": 0},
        }

        def fake_xueqiu(codes, **_kw):
            return _SourceFetchOutcome(
                errors={c: "xueqiu: HTTP Error 400: Bad Request" for c in codes}
            )

        with patch("agent_reach.daily_run.quote_fetch._fetch_xueqiu", side_effect=fake_xueqiu), patch(
            "agent_reach.daily_run.quote_fetch._xueqiu_degraded_flag",
            return_value=False,
        ):
            res = fetch_quotes_map(["600000"], settings=settings)

        assert res.flags.get("xueqiu_degraded") is True
        assert res.flags.get("xueqiu_degraded_reason")
        assert "600000" in res.errors