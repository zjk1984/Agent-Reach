# -*- coding: utf-8
"""TASK-18: morning coverage death loop (pool 4, one missing quote)."""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import patch

import pytest

from agent_reach.daily_run.auditor import run_data_audit
from agent_reach.daily_run.morning_recovery import (
    check_morning_baseline_for_today,
    finalize_morning_baseline_from_symbol_results,
)
from agent_reach.daily_run.quote_coverage import portfolio_quote_coverage
from agent_reach.daily_run.watchlist_manager import refill_watchlist_to_effective_min


def _pool4_enriched():
    """4 merged symbols, one without live quote (75% raw, relief expected)."""
    pf = {
        "holdings": [{"code": "688008", "name": "A", "price": 10.0, "change_pct": 1.0, "source": "eastmoney"}],
        "watchlist": [
            {"code": "603986", "name": "B", "price": 20.0, "change_pct": -1.0, "source": "eastmoney"},
            {"code": "002273", "name": "C", "price": 30.0, "change_pct": 0.5, "source": "eastmoney"},
            {"code": "000725", "name": "D"},
        ],
    }
    enriched = {
        "688008": {"price": 10.0, "change_pct": 1.0, "source": "eastmoney"},
        "603986": {"price": 20.0, "change_pct": -1.0, "source": "eastmoney"},
        "002273": {"price": 30.0, "change_pct": 0.5, "source": "eastmoney"},
        "000725": {},
    }
    return pf, enriched


def test_small_pool_allows_one_missing_quote_at_75_pct():
    pf, enriched = _pool4_enriched()
    cov = portfolio_quote_coverage(pf, enriched, settings={"data_audit": {"min_quote_coverage_pct": 0.8}})
    assert cov["symbol_count"] == 4
    assert cov["quoted_count"] == 3
    assert cov["coverage_pct"] == 75.0
    assert cov["small_pool_relief"] is True
    assert cov["below_threshold"] is False


def test_audit_does_not_block_on_small_pool_relief():
    pf, enriched = _pool4_enriched()
    snapshot = {
        "code": "688008",
        "as_of": "2026-12-17T00:01:00+00:00",
        "portfolio": pf,
        "watchlist": pf["watchlist"],
        "sources": {"quote": {"summary": "ok"}, "macro": {"summary": "ok"}},
        "quote_fetch": {"coverage_pct": 75.0},
        "price": 10.0,
        "reference_price": 10.0,
    }
    with patch(
        "agent_reach.daily_run.symbols.build_enriched_symbols",
        return_value=enriched,
    ):
        audit = run_data_audit(snapshot, {"data_audit": {"min_quote_coverage_pct": 0.8}})
    assert audit.passed is True


def test_finalize_partial_morning_baseline_updates_last_morning(tmp_path, monkeypatch):
    base = tmp_path / "daily_run"
    base.mkdir()
    legacy = base / "last_morning.json"
    monkeypatch.setattr(
        "agent_reach.daily_run.workflows._default_baseline_path",
        lambda: legacy,
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.trade_calendar.today_shanghai",
        lambda: date(2026, 12, 17),
    )
    sym_results = [
        {
            "code": "688008",
            "result": {
                "snapshot": {
                    "code": "688008",
                    "as_of": "2026-12-17T00:02:00+00:00",
                    "portfolio": {"cash": 1.0, "holdings": []},
                },
                "evaluation": {"audit": {"passed": True}},
            },
        },
        {
            "code": "603986",
            "result": {
                "snapshot": {"code": "603986", "portfolio": {"cash": 1.0}},
                "evaluation": {"audit": {"passed": False}},
            },
        },
    ]
    out = finalize_morning_baseline_from_symbol_results(
        sym_results,
        primary_code="603986",
    )
    assert out["updated"] is True
    assert legacy.is_file()
    data = json.loads(legacy.read_text(encoding="utf-8"))
    assert data["baseline_completeness"] == "partial"
    assert data["code"] == "688008"
    assert data.get("baseline_symbol_codes") == ["688008"]


def test_morning_check_accepts_partial_baseline_today(tmp_path, monkeypatch):
    base = tmp_path / "daily_run"
    base.mkdir()
    legacy = base / "last_morning.json"
    legacy.write_text(
        json.dumps(
            {
                "code": "688008",
                "baseline_saved_at": "2026-12-17T00:03:00+00:00",
                "baseline_completeness": "partial",
                "portfolio": {"cash": 100.0},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.workflows._default_baseline_path",
        lambda: legacy,
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.workflows._load_morning_baseline_from_holdings",
        lambda **kwargs: None,
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.trade_calendar.today_shanghai",
        lambda: date(2026, 12, 17),
    )
    ok, detail = check_morning_baseline_for_today()
    assert ok is True
    assert "partial" in detail


def test_refill_watchlist_single_shot_adds_multiple(monkeypatch):
    from agent_reach.daily_run.settings import load_settings

    monkeypatch.setattr(
        "agent_reach.daily_run.watchlist_manager.watchlist_candidate_affordable",
        lambda *args, **kwargs: (True, ""),
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.berkshire.quality_screen.passes_watchlist_gate",
        lambda *args, **kwargs: (True, "ok"),
    )
    settings = load_settings()
    settings.setdefault("watchlist", {})
    settings["watchlist"]["min_size"] = 5
    settings["watchlist"]["auto_adjust_enabled"] = True
    settings["watchlist"]["liquidity_gate"] = {"enabled": False}
    settings["watchlist"]["close_refresh_lag"] = {"enabled": False}
    settings["watchlist"]["sold_recycle_entry_gates"] = {"enabled": False}
    settings.setdefault("systemic_risk", {})
    settings["systemic_risk"]["watchlist_concentration_hard_cap"] = {"enabled": False}
    settings["watchlist"]["candidates"] = [
        {"code": "600000", "name": "浦发银行"},
        {"code": "600519", "name": "贵州茅台"},
        {"code": "000001", "name": "平安银行"},
    ]
    pf = {
        "holdings": [{"code": "688008", "name": "澜起", "shares": 100}],
        "watchlist": [
            {"code": "603986", "name": "兆易"},
            {"code": "002273", "name": "水晶"},
        ],
        "cash": 50000,
        "total": 100000,
    }
    snap = {"mss_final": 50.0, "portfolio": pf, "watchlist": pf["watchlist"]}
    wl = refill_watchlist_to_effective_min(pf, snap, settings)
    non_held = [w for w in wl.portfolio["watchlist"] if w["code"] != "688008"]
    assert len(non_held) >= 5
    assert len(wl.changes) >= 3