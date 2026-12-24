# -*- coding: utf-8
"""Watchlist floor + uncomputable deploy budget (2026-12-24 defensive A)."""

from __future__ import annotations

import pytest

from agent_reach.daily_run.portfolio_manager import (
    WATCHLIST_BUDGET_UNCOMPUTABLE_REASON,
    watchlist_candidate_affordable,
    watchlist_per_trade_budget,
    watchlist_per_trade_budget_computable,
)
from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.watchlist_manager import (
    _can_remove_watchlist_entry,
    _non_held_watchlist_count_from_index,
    adjust_watchlist,
    effective_watchlist_min,
    watchlist_floor_metrics,
)


def _base_settings() -> dict:
    s = load_settings()
    s.setdefault("watchlist", {})
    s["watchlist"].update(
        {
            "auto_adjust_enabled": True,
            "min_size": 5,
            "max_size": 10,
            "require_affordable_lot": True,
            "hot_topic_adjust_enabled": False,
            "close_weak_rotation_enabled": False,
            "close_reorder_by_performance": False,
            "hot_topic_fetch_if_missing": False,
            "announcement_intel_enabled": False,
            "negative_intel_remove_enabled": False,
            "liquidity_gate": {"enabled": False},
            "close_refresh_lag": {"enabled": False},
            "sold_recycle_entry_gates": {"enabled": False},
            "candidates": [],
        }
    )
    s.setdefault("systemic_risk", {})
    s["systemic_risk"]["watchlist_concentration_hard_cap"] = {"enabled": False}
    s.setdefault("thresholds", {})
    s["thresholds"]["min_cash_ratio"] = 0.5
    return s


def _six_watchlist_codes():
    return [
        {"code": "600001", "name": "观察A"},
        {"code": "600002", "name": "观察B"},
        {"code": "600003", "name": "观察C"},
        {"code": "600004", "name": "观察D"},
        {"code": "600005", "name": "观察E"},
        {"code": "600006", "name": "观察F"},
    ]


def _snapshot_for_watchlist(portfolio: dict, settings: dict) -> dict:
    quotes = []
    for w in portfolio["watchlist"]:
        quotes.append(
            {
                "code": w["code"],
                "name": w["name"],
                "price": 10.0,
                "change_pct": 1.0,
                "mss_final": 55.0,
            }
        )
    return {
        "mss_final": 55.0,
        "mss_breakdown": {"fx": 50, "flow": 50, "global": 50, "sentiment": 50},
        "watchlist": quotes,
        "portfolio": {"holdings": portfolio.get("holdings") or []},
    }


@pytest.fixture
def uncomputable_budget_portfolio():
    """Cash 45% NAV, min_cash 50% → deployable 0 < min_deploy (repro 2026-12-24)."""
    return {
        "total": 100_000,
        "cash": 45_000,
        "holdings": [
            {"code": "688008", "name": "持仓", "shares": 100, "cost": 550.0},
        ],
        "watchlist": _six_watchlist_codes(),
    }


class TestBudgetSemantics:
    def test_uncomputable_budget_not_treated_as_unaffordable(self, uncomputable_budget_portfolio):
        settings = _base_settings()
        enriched = {
            w["code"]: {"code": w["code"], "name": w["name"], "price": 10.0}
            for w in uncomputable_budget_portfolio["watchlist"]
        }
        enriched["688008"] = {"code": "688008", "name": "持仓", "price": 550.0}
        pf = uncomputable_budget_portfolio
        assert watchlist_per_trade_budget(pf, enriched, settings) is None
        assert not watchlist_per_trade_budget_computable(pf, enriched, settings)
        ok, reason = watchlist_candidate_affordable(pf, enriched, settings, "600001")
        assert ok is True
        assert reason == WATCHLIST_BUDGET_UNCOMPUTABLE_REASON


class TestWatchlistFloorLiveCount:
    def test_can_remove_uses_live_non_held_count(self):
        settings = _base_settings()
        pf = {"holdings": [], "watchlist": _six_watchlist_codes()}
        held: set[str] = set()
        # First row already dropped; five remain including current index.
        kept: list[dict] = []
        live = _non_held_watchlist_count_from_index(kept, pf["watchlist"], 1, held)
        assert live == 5
        assert not _can_remove_watchlist_entry(
            pf, held, settings, "评分 40 低于否决线", watchlist_only_count=live
        )
        # Stale pf-wide count (6) incorrectly allows another budget eviction.
        assert _can_remove_watchlist_entry(pf, held, settings, "评分 40 低于否决线")


class TestAdjustWatchlistUncomputableBudget:
    def test_dec24_scenario_keeps_pool_no_budget_evictions(
        self, uncomputable_budget_portfolio, monkeypatch
    ):
        settings = _base_settings()
        pf = uncomputable_budget_portfolio
        snapshot = _snapshot_for_watchlist(pf, settings)
        snapshot["portfolio"]["holdings"] = [
            {"code": "688008", "name": "持仓", "price": 550.0, "change_pct": 0.0},
        ]
        monkeypatch.setattr(
            "agent_reach.daily_run.berkshire.quality_screen.passes_watchlist_gate",
            lambda *a, **k: (True, "ok"),
        )
        result = adjust_watchlist(pf, snapshot, settings, "close")
        held = {h["code"] for h in result.portfolio["holdings"]}
        non_held = [
            w
            for w in result.portfolio["watchlist"]
            if w["code"] not in held
        ]
        assert len(non_held) >= effective_watchlist_min(settings, result.portfolio)
        budget_removals = [
            c
            for c in result.changes
            if c.action == "remove"
            and (
                "无法评估观察池预算" in c.reason
                or "不足一手" in c.reason
                or "单笔预算" in c.reason
            )
        ]
        assert budget_removals == []

    def test_computable_over_budget_evicts_but_respects_floor(self, monkeypatch):
        settings = _base_settings()
        settings["watchlist"]["min_size"] = 5
        pf = {
            "total": 100_000,
            "cash": 61_000,
            "holdings": [{"code": "688008", "name": "持仓", "shares": 100, "cost": 250.0}],
            "watchlist": _six_watchlist_codes(),
        }
        snapshot = _snapshot_for_watchlist(pf, settings)
        snapshot["watchlist"] = [
            *snapshot["watchlist"][:1],
            {
                "code": "688981",
                "name": "中芯国际",
                "price": 119.0,
                "change_pct": 1.0,
                "mss_final": 55.0,
            },
            *snapshot["watchlist"][1:],
        ]
        pf["watchlist"] = [
            pf["watchlist"][0],
            {"code": "688981", "name": "中芯国际"},
            *pf["watchlist"][1:],
        ]
        monkeypatch.setattr(
            "agent_reach.daily_run.portfolio_manager.watchlist_per_trade_budget",
            lambda *a, **k: {
                "per_budget": 15_000,
                "deploy_ratio": 0.25,
                "min_cash_ratio": 0.1,
                "commission_rate": 0.0015,
            },
        )
        monkeypatch.setattr(
            "agent_reach.daily_run.berkshire.quality_screen.passes_watchlist_gate",
            lambda *a, **k: (True, "ok"),
        )
        result = adjust_watchlist(pf, snapshot, settings, "close")
        assert any(c.action == "remove" and c.code == "688981" for c in result.changes)
        metrics = watchlist_floor_metrics(result.portfolio, settings)
        assert metrics["watchlist_non_held_count"] >= metrics["watchlist_min_target"]

    def test_refill_when_budget_uncomputable(self, uncomputable_budget_portfolio, monkeypatch):
        settings = _base_settings()
        settings["watchlist"]["candidates"] = [
            {"code": "600010", "name": "补位1", "keywords": []},
            {"code": "600011", "name": "补位2", "keywords": []},
            {"code": "600012", "name": "补位3", "keywords": []},
        ]
        pf = {
            **uncomputable_budget_portfolio,
            "watchlist": uncomputable_budget_portfolio["watchlist"][:2],
        }
        snapshot = _snapshot_for_watchlist(pf, settings)
        for code in ("600010", "600011", "600012"):
            snapshot["watchlist"].append(
                {"code": code, "name": code, "price": 10.0, "change_pct": 1.0, "mss_final": 55.0}
            )
        monkeypatch.setattr(
            "agent_reach.daily_run.berkshire.quality_screen.passes_watchlist_gate",
            lambda *a, **k: (True, "ok"),
        )
        result = adjust_watchlist(pf, snapshot, settings, "morning")
        metrics = watchlist_floor_metrics(result.portfolio, settings)
        assert metrics["watchlist_non_held_count"] >= 5
        assert any(c.action == "add" for c in result.changes)