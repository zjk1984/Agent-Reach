# -*- coding: utf-8
"""TASK-10 pool entry rules (liquidity, refresh lag, sold_recycle, hard cap)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.watchlist_manager import adjust_watchlist
from agent_reach.daily_run.watchlist_pool_rules import (
    close_refresh_removal_allowed,
    liquidity_gate_reason,
    sector_hard_cap_reason,
)


@pytest.fixture
def pool_rules_settings():
    s = load_settings()
    s.setdefault("watchlist", {})
    wl = s["watchlist"]
    wl.update(
        {
            "auto_adjust_enabled": True,
            "min_size": 0,
            "max_size": 10,
            "hot_topic_adjust_enabled": False,
            "close_weak_rotation_enabled": False,
            "require_affordable_lot": False,
            "announcement_intel_enabled": False,
            "liquidity_gate": {
                "enabled": True,
                "min_turnover_cny": 100_000_000,
                "missing_turnover": "reject",
            },
            "close_refresh_lag": {
                "enabled": True,
                "max_replacements_per_close": 1,
                "min_days_in_pool": 3,
            },
            "sold_recycle_entry_gates": {"enabled": True},
            "candidates": [],
        }
    )
    s.setdefault("systemic_risk", {})
    s["systemic_risk"]["watchlist_concentration_hard_cap"] = {
        "enabled": True,
        "tech_cluster_max_share": 0.6,
        "same_sector_max_share": 0.4,
        "unknown_sector_max_share": 0.2,
    }
    return s


class TestLiquidityGate:
    def test_rejects_low_turnover(self, pool_rules_settings):
        reason = liquidity_gate_reason(
            {"turnover": 50_000_000},
            settings=pool_rules_settings,
        )
        assert reason and "流动性门槛" in reason

    def test_passes_above_floor(self, pool_rules_settings):
        assert liquidity_gate_reason({"turnover": 150_000_000}, settings=pool_rules_settings) is None


class TestSectorHardCap:
    def test_tech_cluster_hard_cap(self, pool_rules_settings):
        pf = {
            "holdings": [],
            "watchlist": [
                {"code": "603986", "sector": "存储"},
                {"code": "688012", "sector": "半导体"},
                {"code": "300308", "sector": "光通信"},
                {"code": "601138", "sector": "AI算力"},
            ],
        }
        reason = sector_hard_cap_reason(
            pf,
            sector="面板",
            held_codes=set(),
            settings=pool_rules_settings,
            is_tech=True,
        )
        assert reason and "科技链" in reason


class TestSoldRecycleGates:
    def test_sold_recycle_rejected_low_liquidity(self, pool_rules_settings, monkeypatch):
        portfolio = {"total": 100000, "cash": 50000, "holdings": [], "watchlist": []}
        snapshot = {
            "mss_final": 48.0,
            "watchlist": [],
            "portfolio": {"holdings": []},
        }
        sold = [{"code": "688981", "name": "中芯国际", "turnover": 30_000_000}]
        monkeypatch.setattr(
            "agent_reach.daily_run.berkshire.quality_screen.passes_watchlist_gate",
            lambda *a, **k: (True, "ok"),
        )
        result = adjust_watchlist(
            portfolio,
            snapshot,
            pool_rules_settings,
            "close",
            sold_codes=sold,
        )
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "688981" not in codes
        assert any(r["source"] == "sold_recycle" for r in result.pool_entry_rejections)


class TestCloseRefreshLag:
    def test_min_days_blocks_hot_refresh_removal(self, pool_rules_settings, monkeypatch):
        pool_rules_settings["watchlist"]["hot_topic_adjust_enabled"] = True
        pool_rules_settings["watchlist"]["close_refresh_lag"]["max_replacements_per_close"] = 2
        pool_rules_settings["watchlist"]["candidates"] = [
            {"code": "000725", "name": "京东方A", "keywords": ["京东方", "面板"]},
        ]
        today = date.today()
        recent = (today - timedelta(days=1)).isoformat()
        portfolio = {
            "holdings": [],
            "watchlist": [
                {
                    "code": "603986",
                    "name": "兆易创新",
                    "sector": "存储",
                    "pool_added_at": recent,
                    "turnover": 500_000_000,
                },
            ],
        }
        snapshot = {
            "mss_final": 48.0,
            "trade_session_date": today.isoformat(),
            "hot_topics_matched": [{"title": "面板产业链涨价"}],
            "watchlist": [
                {
                    "code": "603986",
                    "name": "兆易创新",
                    "turnover": 500_000_000,
                    "change_pct": -1.0,
                },
            ],
            "portfolio": {"holdings": []},
        }
        monkeypatch.setattr(
            "agent_reach.daily_run.berkshire.quality_screen.passes_watchlist_gate",
            lambda *a, **k: (True, "ok"),
        )
        result = adjust_watchlist(portfolio, snapshot, pool_rules_settings, "close")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "603986" in codes
        assert not any(c.action == "remove" and "刷新" in c.reason for c in result.changes)

    def test_close_refresh_removal_allowed_legacy_entries(self, pool_rules_settings):
        allowed, _ = close_refresh_removal_allowed(
            {"code": "603986"},
            as_of=date.today(),
            settings=pool_rules_settings,
        )
        assert allowed is True