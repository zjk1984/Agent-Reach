# -*- coding: utf-8
"""Unit tests for ops trading-day selfcheck (mocked cron/quotes)."""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import patch

from agent_reach.daily_run import ops_trading_day_selfcheck as sc


SAMPLE_CRONTAB = """
CRON_TZ=Asia/Shanghai
50 6 * * 1-5 ./scripts/ops-trading-day-precheck.sh
55 6 * * 1-5 ./scripts/ops-quote-probe.sh
0 8 * * 1-5 ./scripts/daily-run-local-cron.sh morning
0 18 * * 1-5 ./scripts/daily-run-local-cron.sh close
15 8 * * 1-5 ./scripts/ops-trading-day-selfcheck.sh
"""


def test_check_cron_detects_missing_fragment():
    settings = {"ops": {"trading_day_selfcheck": {"required_cron_fragments": ["missing-fragment"]}}}
    r = sc.check_cron_entries(settings, crontab_text=SAMPLE_CRONTAB)
    assert not r.ok and r.severity == "warn"


def test_configured_quote_sources_default_order():
    settings = {}
    assert sc._configured_quote_sources(settings) == [
        "eastmoney",
        "xueqiu",
        "sina",
        "tencent",
        "akshare",
    ]


def test_check_quote_chain_includes_configured_sources(monkeypatch):
    settings = {"quote_fetch": {"sources": ["eastmoney", "sina", "tencent"]}}

    class _FakeResult:
        sources_used = ["sina"]
        quotes = {"600519": {"price": 1.0}}
        errors = {}

    with patch(
        "agent_reach.daily_run.quote_fetch.fetch_quotes_map",
        return_value=_FakeResult(),
    ), patch.object(sc, "_probe_quote_source", return_value=(True, "ok")):
        results = sc.check_quote_chain(settings=settings)

    names = [r.name for r in results]
    assert names[0] == "quote:chain"
    assert results[0].ok is True
    assert "quote:sina" in names
    assert "quote:tencent" in names
    assert "quote:akshare" not in names


def test_check_trade_session_date_ok():
    settings = {"trade_calendar": {"enabled": False}}
    portfolio = {"trade_session_date": "2026-12-07"}
    with patch.object(sc, "today_shanghai", return_value=date(2026, 12, 7)), patch.object(
        sc, "is_trading_day", return_value=(True, "test")
    ):
        r = sc.check_trade_session_date(settings=settings, portfolio=portfolio)
    assert r.ok


def test_run_selfcheck_writes_status_schema(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "DEFAULT_STATUS_DIR", tmp_path)
    settings = {
        "trade_calendar": {"enabled": False},
        "ops": {"trading_day_selfcheck": {"enabled": True, "write_status": True}},
    }
    portfolio = {"trade_session_date": "2026-12-07"}

    with patch.object(sc, "today_shanghai", return_value=date(2026, 12, 7)), patch.object(
        sc, "is_trading_day", return_value=(True, "test")
    ), patch.object(
        sc, "check_quote_chain",
        return_value=[
            sc.SelfCheckResult("quote:eastmoney", True, "ok", severity="info"),
            sc.SelfCheckResult("quote:akshare", True, "ok", severity="info"),
            sc.SelfCheckResult("quote:xueqiu", True, "ok", severity="info"),
        ],
    ), patch.object(
        sc,
        "check_job_health_streak",
        return_value=[sc.SelfCheckResult("job_health:close", True, "ok", severity="info")],
    ):
        results, payload, code = sc.run_trading_day_selfcheck(
            settings=settings,
            skip_non_trading=False,
            portfolio=portfolio,
            crontab_text=SAMPLE_CRONTAB,
        )

    assert code == 0
    assert payload["schema_version"] == sc.TRADING_DAY_SELFCHECK_SCHEMA_VERSION
    assert payload["status_path"]
    path = tmp_path / "trading-day-selfcheck-2026-12-07.json"
    assert path.is_file()
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["overall_ok"] is True
    names = {c["name"] for c in loaded["checks"]}
    assert "cron" in names
    assert "trade_session_date" in names