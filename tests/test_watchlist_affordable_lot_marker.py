# -*- coding: utf-8 -*-
"""Watchlist affordable_lot marker persistence and buy execution gate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_reach.daily_run.portfolio_manager import (
    WATCHLIST_BUDGET_UNCOMPUTABLE_REASON,
    _apply_buy,
    apply_auto_adjust,
    compute_watchlist_affordable_lot_marker,
    refresh_portfolio_watchlist_affordable_lot_markers,
    watchlist_buy_affordable_lot_block_reason,
    watchlist_buy_affordable_lot_gate_enabled,
)
from agent_reach.daily_run.intraday import TradeDecision
from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.watchlist_manager import adjust_watchlist


@pytest.fixture
def portfolio():
    return {
        "total": 100000,
        "cash": 61000,
        "holdings": [{"code": "688008", "name": "澜起科技", "shares": 100, "cost": 255.87}],
        "watchlist": [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
        ],
    }


@pytest.fixture
def snapshot(portfolio):
    return {
        "mss_final": 48.0,
        "watchlist": [
            {"code": "603986", "name": "兆易创新", "price": 603.17, "change_pct": -2.71},
            {"code": "002273", "name": "水晶光电", "price": 32.04, "change_pct": -6.23},
        ],
        "portfolio": {"holdings": portfolio["holdings"]},
    }


@pytest.fixture
def settings():
    s = load_settings()
    s.setdefault("watchlist", {})
    s["watchlist"]["auto_adjust_enabled"] = True
    s["watchlist"]["min_size"] = 0
    s["watchlist"]["hot_topic_adjust_enabled"] = False
    s["watchlist"]["close_weak_rotation_enabled"] = False
    s["watchlist"]["hot_topic_fetch_if_missing"] = False
    s["watchlist"]["announcement_intel_enabled"] = False
    return s


def _budget_patch(monkeypatch, per_budget: float = 15_000):
    monkeypatch.setattr(
        "agent_reach.daily_run.portfolio_manager.watchlist_per_trade_budget",
        lambda *a, **k: {
            "per_budget": per_budget,
            "deploy_ratio": 0.25,
            "min_cash_ratio": 0.1,
            "commission_rate": 0.0015,
            "deployable": 50_000,
            "total": 100_000,
            "cash": 50_000,
        },
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.portfolio_manager.harness_buy_budget",
        lambda *a, **k: per_budget * 1.0015,
    )


def test_marker_expensive_symbol_false(monkeypatch):
    _budget_patch(monkeypatch)
    pf = {"holdings": [], "watchlist": [], "cash": 50_000, "total": 100_000}
    enriched = {
        "300308": {"code": "300308", "name": "中际旭创", "price": 361.0},
    }
    marker = compute_watchlist_affordable_lot_marker(
        pf, enriched, {"watchlist": {}}, "300308"
    )
    assert marker["affordable_lot"] is False
    assert "不足一手" in marker["affordable_lot_reason"]
    assert marker["affordable_lot_min_cost_cny"] > 15_000


def test_marker_unknown_when_budget_uncomputable(monkeypatch):
    monkeypatch.setattr(
        "agent_reach.daily_run.portfolio_manager.watchlist_per_trade_budget",
        lambda *a, **k: None,
    )
    pf = {"holdings": [], "watchlist": [], "cash": 1000, "total": 100_000}
    enriched = {"600001": {"code": "600001", "name": "A", "price": 10.0}}
    marker = compute_watchlist_affordable_lot_marker(pf, enriched, {}, "600001")
    assert marker["affordable_lot"] is None
    assert marker["affordable_lot_reason"] == WATCHLIST_BUDGET_UNCOMPUTABLE_REASON


def test_marker_unknown_when_missing_quote(monkeypatch):
    _budget_patch(monkeypatch)
    pf = {"holdings": [], "watchlist": [], "cash": 50_000, "total": 100_000}
    marker = compute_watchlist_affordable_lot_marker(pf, {}, {}, "600001")
    assert marker["affordable_lot"] is None
    assert "缺少报价" in marker["affordable_lot_reason"]


def test_high_price_stays_in_pool_with_false_marker(portfolio, snapshot, settings, monkeypatch):
    settings["watchlist"]["require_affordable_lot"] = False
    settings["watchlist"]["min_size"] = 0
    settings["watchlist"]["hot_topic_adjust_enabled"] = False
    settings["watchlist"]["candidates"] = []
    _budget_patch(monkeypatch)
    portfolio["watchlist"] = [{"code": "300308", "name": "中际旭创"}]
    snapshot["watchlist"] = [
        {"code": "300308", "name": "中际旭创", "price": 361.0, "change_pct": 1.0},
    ]
    result = adjust_watchlist(portfolio, snapshot, settings, "close")
    entry = next(w for w in result.portfolio["watchlist"] if w["code"] == "300308")
    assert entry["affordable_lot"] is False
    assert not any(c.action == "remove" and c.code == "300308" for c in result.changes)


def test_buy_blocked_when_affordable_lot_false(monkeypatch):
    _budget_patch(monkeypatch)
    pf = {
        "total": 100_000,
        "cash": 50_000,
        "holdings": [],
        "watchlist": [
            {
                "code": "300308",
                "name": "中际旭创",
                "affordable_lot": False,
                "affordable_lot_reason": "单笔预算不足一手",
            }
        ],
    }
    enriched = {"300308": {"code": "300308", "name": "中际旭创", "price": 361.0}}
    settings = {"watchlist": {"buy_affordable_lot_gate_enabled": True}}
    block = watchlist_buy_affordable_lot_block_reason(pf, enriched, settings, "300308")
    assert block is not None
    assert "观察池买入闸" in block

    result = _apply_buy(
        pf,
        enriched,
        settings,
        prefer_code="300308",
    )
    assert result.applied is False
    assert "观察池买入闸" in result.message
    assert pf["watchlist"][0]["code"] == "300308"


def test_buy_fail_closed_when_affordable_lot_null(monkeypatch):
    _budget_patch(monkeypatch)
    pf = {
        "total": 100_000,
        "cash": 50_000,
        "holdings": [],
        "watchlist": [
            {
                "code": "600001",
                "name": "A",
                "affordable_lot": None,
                "affordable_lot_reason": WATCHLIST_BUDGET_UNCOMPUTABLE_REASON,
            }
        ],
    }
    enriched = {"600001": {"code": "600001", "name": "A", "price": 10.0}}
    settings = {"watchlist": {}}
    result = _apply_buy(pf, enriched, settings, prefer_code="600001")
    assert result.applied is False
    assert "fail-closed" in result.message


def test_buy_allowed_when_affordable_true(monkeypatch):
    _budget_patch(monkeypatch, per_budget=50_000)
    monkeypatch.setattr(
        "agent_reach.daily_run.execution_sim.sim_trade_shares",
        lambda shares, *a, **k: (shares, {}),
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.execution_sim.sim_execution_price",
        lambda *a, **k: (5.75, {}),
    )
    pf = {
        "total": 100_000,
        "cash": 50_000,
        "holdings": [],
        "watchlist": [{"code": "000725", "name": "京东方A", "affordable_lot": True}],
    }
    enriched = {"000725": {"code": "000725", "name": "京东方A", "price": 5.75}}
    settings = {"watchlist": {}, "harness_runtime": {}}
    result = _apply_buy(pf, enriched, settings, prefer_code="000725")
    assert result.applied is True


def test_default_no_affordable_eviction_on_close(portfolio, snapshot, settings, monkeypatch):
    settings["watchlist"].pop("require_affordable_lot", None)
    settings["watchlist"]["min_size"] = 0
    settings["watchlist"]["hot_topic_adjust_enabled"] = False
    settings["watchlist"]["candidates"] = []
    _budget_patch(monkeypatch)
    portfolio["watchlist"] = [
        {"code": "688981", "name": "中芯国际"},
        {"code": "000725", "name": "京东方A"},
    ]
    snapshot["watchlist"] = [
        {"code": "688981", "name": "中芯国际", "price": 119.0, "change_pct": -1.0},
        {"code": "000725", "name": "京东方A", "price": 5.75, "change_pct": 1.0},
    ]
    result = adjust_watchlist(portfolio, snapshot, settings, "close")
    codes = {w["code"] for w in result.portfolio["watchlist"]}
    assert "688981" in codes
    assert not any(c.action == "remove" and "不足一手" in c.reason for c in result.changes)


def test_affordable_lot_fields_round_trip_json(tmp_path: Path, monkeypatch):
    _budget_patch(monkeypatch)
    pf = {
        "watchlist": [{"code": "300308", "name": "中际旭创"}],
        "holdings": [],
        "cash": 50_000,
        "total": 100_000,
    }
    enriched = {"300308": {"code": "300308", "name": "中际旭创", "price": 361.0}}
    refresh_portfolio_watchlist_affordable_lot_markers(pf, enriched, {})
    path = tmp_path / "portfolio.json"
    path.write_text(json.dumps(pf, ensure_ascii=False), encoding="utf-8")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    row = loaded["watchlist"][0]
    assert row["affordable_lot"] is False
    assert row.get("affordable_lot_min_cost_cny")


def test_buy_gate_enabled_default():
    assert watchlist_buy_affordable_lot_gate_enabled({}) is True
    assert watchlist_buy_affordable_lot_gate_enabled({"watchlist": {}}) is True


def test_intraday_apply_auto_adjust_respects_buy_gate(monkeypatch):
    _budget_patch(monkeypatch)
    portfolio = {
        "total": 100_000,
        "cash": 50_000,
        "holdings": [],
        "watchlist": [
            {"code": "300308", "name": "中际旭创", "affordable_lot": False, "affordable_lot_reason": "x"}
        ],
    }
    snapshot = {
        "code": "300308",
        "portfolio": portfolio,
        "watchlist": [{"code": "300308", "name": "中际旭创", "price": 361.0}],
    }
    decision = TradeDecision(
        action="buy",
        trade_id="T-buy",
        lookback_mss=60.0,
        lookback_detail=[],
        trend="rising",
        reasoning="test",
    )
    settings = load_settings()
    settings.setdefault("watchlist", {})
    settings["auto_adjust_enabled"] = True
    result = apply_auto_adjust(portfolio, decision, snapshot, settings)
    assert result.applied is False
    assert "观察池买入闸" in result.message