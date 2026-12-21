# -*- coding: utf-8
"""Tests for watchlist adjust (morning/close only)."""

import json

import pytest

from agent_reach.daily_run.trade_calendar import today_shanghai

from agent_reach.daily_run.portfolio_manager import apply_auto_adjust
from agent_reach.daily_run.intraday import TradeDecision
from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.watchlist_manager import (
    adjust_watchlist,
    can_adjust_watchlist,
    collect_intraday_sold_codes,
    enrich_snapshot_with_watchlist_candidate_quotes,
)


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
        "mss_breakdown": {"fx": 47, "flow": 48, "global": 46, "sentiment": 53},
        "watchlist": [
            {"code": "603986", "name": "兆易创新", "price": 603.17, "change_pct": -2.71},
            {"code": "002273", "name": "水晶光电", "price": 32.04, "change_pct": -6.23},
        ],
        "portfolio": {
            "holdings": [
                {"code": "688008", "name": "澜起科技", "price": 247.15, "change_pct": -2.39},
            ],
        },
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
    s["watchlist"]["require_affordable_lot"] = False
    s["watchlist"]["liquidity_gate"] = {"enabled": False}
    s["watchlist"]["close_refresh_lag"] = {"enabled": False}
    s["watchlist"]["sold_recycle_entry_gates"] = {"enabled": False}
    s.setdefault("systemic_risk", {})
    s["systemic_risk"]["watchlist_concentration_hard_cap"] = {"enabled": False}
    return s


class TestWatchlistPolicy:
    def test_can_adjust_phases(self):
        assert can_adjust_watchlist("morning") is True
        assert can_adjust_watchlist("close") is True
        assert can_adjust_watchlist("intraday") is False

    def test_intraday_sell_does_not_touch_watchlist(self, portfolio, snapshot):
        settings = load_settings()
        settings["portfolio"] = {"auto_adjust_enabled": True, "max_holdings": 10}
        portfolio["holdings"].append(
            {"code": "002273", "name": "水晶光电", "shares": 300, "cost": 33.81, "days_held": 5}
        )
        snapshot["portfolio"]["holdings"].append(
            {"code": "002273", "name": "水晶光电", "price": 32.04, "change_pct": -6.23}
        )
        snapshot["code"] = "002273"
        before = len(portfolio["watchlist"])
        decision = TradeDecision(
            action="sell",
            trade_id="T1",
            lookback_mss=35.0,
            lookback_detail=[],
            trend="falling",
            reasoning="卖",
        )
        result = apply_auto_adjust(portfolio, decision, snapshot, settings, allow_watchlist_changes=False)
        assert result.applied is True
        assert len(result.portfolio["watchlist"]) == before

    def test_morning_removes_held_from_watchlist(self, portfolio, snapshot, settings):
        portfolio["watchlist"].append({"code": "688008", "name": "澜起科技"})
        result = adjust_watchlist(portfolio, snapshot, settings, "morning")
        assert result.applied is True
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "688008" not in codes

    def test_close_recycles_sold(self, portfolio, snapshot, settings, tmp_path, monkeypatch):
        from agent_reach.daily_run import portfolio_manager

        ledger = tmp_path / "ledger.jsonl"
        today = today_shanghai().isoformat()
        sold_at = f"{today}T10:00:00+00:00"
        ledger.write_text(
            json.dumps(
                {
                    "at": sold_at,
                    "actions": [{"side": "sell", "code": "002273", "name": "水晶光电"}],
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(portfolio_manager, "default_ledger_path", lambda: ledger)
        portfolio["watchlist"] = [{"code": "603986", "name": "兆易创新"}]
        result = adjust_watchlist(
            portfolio,
            snapshot,
            settings,
            "close",
            sold_codes=collect_intraday_sold_codes(settings),
        )
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "002273" in codes

    def test_close_trims_watchlist_to_total_cap(self, portfolio, snapshot, settings):
        settings.setdefault("portfolio", {})
        settings["portfolio"]["max_total_symbols"] = 3
        portfolio["watchlist"] = [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
            {"code": "000725", "name": "京东方A"},
        ]
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        wl_only = {
            w["code"]
            for w in result.portfolio["watchlist"]
            if w["code"] not in {h["code"] for h in portfolio["holdings"]}
        }
        assert len(portfolio["holdings"]) + len(wl_only) <= 3

    def test_intraday_phase_rejected(self, portfolio, snapshot, settings):
        result = adjust_watchlist(portfolio, snapshot, settings, "intraday")  # type: ignore[arg-type]
        assert result.applied is False

    def test_close_macro_avoid_trims_watchlist(self, portfolio, snapshot, settings):
        portfolio["watchlist"] = [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
            {"code": "000725", "name": "京东方A"},
            {"code": "002415", "name": "海康威视"},
            {"code": "600519", "name": "贵州茅台"},
        ]
        result = adjust_watchlist(
            portfolio,
            snapshot,
            settings,
            "close",
            verify={"verdict_current": "回避"},
        )
        assert result.applied is True
        assert len(result.portfolio["watchlist"]) <= 3

    def test_collect_intraday_sold_codes_uses_shanghai_date(
        self, settings, tmp_path, monkeypatch
    ):
        from agent_reach.daily_run import portfolio_manager

        ledger = tmp_path / "ledger.jsonl"
        today = today_shanghai().isoformat()
        ledger.write_text(
            json.dumps(
                {
                    "at": f"{today}T10:00:00+08:00",
                    "actions": [{"side": "sell", "code": "002273", "name": "水晶光电"}],
                }
            )
            + "\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(portfolio_manager, "default_ledger_path", lambda: ledger)
        sold = collect_intraday_sold_codes(settings)
        assert len(sold) == 1
        assert sold[0]["code"] == "002273"

    def test_render_watchlist_adjust_markdown(self, portfolio, snapshot, settings):
        from agent_reach.daily_run.watchlist_manager import render_watchlist_adjust_markdown

        portfolio["watchlist"].append({"code": "688008", "name": "澜起科技"})
        result = adjust_watchlist(portfolio, snapshot, settings, "morning")
        md = render_watchlist_adjust_markdown(result)
        assert "观察池" in md
        assert "688008" in md or "澜起" in md

    def test_render_watchlist_adjust_markdown_groups_and_unchanged_reasons(
        self, portfolio, snapshot, settings
    ):
        from agent_reach.daily_run.watchlist_manager import (
            WatchlistAdjustResult,
            WatchlistChange,
            close_weak_rotation_max,
            render_watchlist_adjust_markdown,
        )

        applied = WatchlistAdjustResult(
            applied=True,
            portfolio=portfolio,
            changes=[
                WatchlistChange("add", "600005", "候选A", "补位"),
                WatchlistChange("remove", "600001", "弱1", "弱票轮换"),
                WatchlistChange("reorder", "600003", "中", "收盘按涨跌幅重排"),
            ],
            message="观察池调整 3 项（close）",
        )
        md = render_watchlist_adjust_markdown(applied)
        assert "**纳入：**" in md
        assert "**移出：**" in md
        assert "**重排：**" in md
        assert "600005" in md

        settings["watchlist"]["min_size"] = 5
        settings["watchlist"]["max_size"] = 10
        settings["watchlist"]["close_reorder_by_performance"] = False
        settings["watchlist"]["close_weak_rotation_enabled"] = False
        settings["watchlist"]["candidates"] = []
        portfolio["watchlist"] = [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
            {"code": "600001", "name": "A"},
            {"code": "600002", "name": "B"},
            {"code": "600003", "name": "C"},
        ]
        snapshot["watchlist"] = [
            {**w, "price": 10.0, "change_pct": 1.0, "mss_final": 55}
            for w in portfolio["watchlist"]
        ]
        unchanged = adjust_watchlist(portfolio, snapshot, settings, "close")
        assert unchanged.applied is False
        assert unchanged.unchanged_reasons
        md0 = render_watchlist_adjust_markdown(unchanged)
        assert "未调整" in md0
        assert any(r in md0 for r in unchanged.unchanged_reasons)
        assert close_weak_rotation_max({}) == 1

    def test_close_reorders_by_change_pct(self, portfolio, snapshot, settings, monkeypatch):
        monkeypatch.setattr(
            "agent_reach.daily_run.quote_fetch.fetch_quotes_map",
            lambda codes, config=None, *, settings=None: __import__(
                "agent_reach.daily_run.quote_fetch", fromlist=["QuoteFetchResult"]
            ).QuoteFetchResult(quotes={}),
        )
        settings["watchlist"]["close_reorder_by_performance"] = True
        settings["watchlist"]["min_size"] = 0
        snapshot["watchlist"] = [
            {"code": "603986", "name": "兆易创新", "change_pct": -2.71},
            {"code": "002273", "name": "水晶光电", "change_pct": 1.5},
        ]
        portfolio["watchlist"] = [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
        ]
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        codes = [w["code"] for w in result.portfolio["watchlist"]]
        assert codes[0] == "002273"

    def test_close_fills_to_min_size(self, portfolio, snapshot, settings):
        settings["watchlist"]["min_size"] = 5
        settings["watchlist"]["max_size"] = 10
        settings["watchlist"]["candidates"] = [
            {"code": "000725", "name": "京东方A", "keywords": ["京东方"]},
            {"code": "002415", "name": "海康威视", "keywords": ["海康"]},
            {"code": "600584", "name": "长电科技", "keywords": ["长电"]},
            {"code": "688012", "name": "中微公司", "keywords": ["中微"]},
        ]
        portfolio["watchlist"] = [{"code": "603986", "name": "兆易创新"}]
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        assert len(result.portfolio["watchlist"]) >= 5

    def test_watchlist_removes_low_symbol_win_rate(self, portfolio, snapshot, settings, monkeypatch):
        from agent_reach.daily_run import pnl_execution_guard
        from agent_reach.daily_run.harness_policy import deep_loss_policy_default

        settings.setdefault("pnl_overview", {})
        settings["pnl_overview"]["win_rate_min"] = 0.0
        settings["watchlist"]["candidates"] = []
        portfolio["watchlist"] = [
            {"code": "002273", "name": "水晶光电"},
            {"code": "603986", "name": "兆易创新"},
        ]
        monkeypatch.setattr(
            pnl_execution_guard,
            "_pnl_overview_for_portfolio",
            lambda _pf: {
                "realized_sells": [
                    {"code": "002273", "name": "水晶光电", "realized_pnl": -4.35},
                    {"code": "002273", "name": "水晶光电", "realized_pnl": -4.07},
                    {"code": "002273", "name": "水晶光电", "realized_pnl": -10.0},
                ]
            },
        )
        original_default = deep_loss_policy_default

        def _patched_default(cfg, key):
            if key == "win_rate_min":
                return 0.33
            return original_default(cfg, key)

        monkeypatch.setattr(
            "agent_reach.daily_run.harness_policy.deep_loss_policy_default",
            _patched_default,
        )
        monkeypatch.setattr(
            "agent_reach.daily_run.pnl_execution_guard.deep_loss_policy_default",
            _patched_default,
        )
        monkeypatch.setattr(
            "agent_reach.daily_run.watchlist_candidates.effective_watchlist_candidates",
            lambda _settings: [],
        )
        result = adjust_watchlist(portfolio, snapshot, settings, "morning")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "002273" not in codes
        assert "603986" in codes
        assert any(
            c.action == "remove" and c.code == "002273" and "卖出胜率偏低" in c.reason
            for c in result.changes
        )

    def test_close_hot_topic_refresh_adds_sector_pool_match(self, portfolio, snapshot, settings):
        settings["watchlist"]["min_size"] = 0
        settings["watchlist"]["hot_topic_adjust_enabled"] = True
        settings["watchlist"]["hot_topic_fetch_if_missing"] = False
        settings["watchlist"]["candidates"] = [
            {"code": "000725", "name": "京东方A", "keywords": ["京东方", "面板"]},
        ]
        settings["watchlist"]["sector_pools"] = {
            "面板": [{"code": "000725", "name": "京东方A", "keywords": ["京东方", "面板"]}],
        }
        snapshot["hot_topics_matched"] = [{"title": "面板产业链涨价，京东方受益"}]
        snapshot["watchlist"] = [
            {"code": "603986", "name": "兆易创新", "change_pct": -4.0},
            {"code": "002273", "name": "水晶光电", "change_pct": -6.23},
        ]
        portfolio["watchlist"] = [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
        ]
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "000725" in codes
        entry = next(w for w in result.portfolio["watchlist"] if w["code"] == "000725")
        assert entry.get("sector") == "面板"
        assert entry.get("reason")
        assert "sector_pool" in entry["reason"] or "热点" in entry["reason"]
        assert any(c.action == "remove" and "刷新" in c.reason for c in result.changes)
        assert "603986" not in codes


class TestWatchlistAffordableLot:
    def test_close_empty_snapshot_watchlist_not_cleared_by_affordable_lot(
        self, portfolio, snapshot, settings, monkeypatch
    ):
        """Regression: per-symbol primary snap with watchlist=[] must not wipe portfolio watchlist."""
        settings["watchlist"]["require_affordable_lot"] = True
        settings["watchlist"]["min_size"] = 0
        settings["watchlist"]["hot_topic_adjust_enabled"] = False
        settings["watchlist"]["candidates"] = []
        portfolio["watchlist"] = [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
            {"code": "000725", "name": "京东方A"},
        ]
        snapshot["watchlist"] = []
        monkeypatch.setattr(
            "agent_reach.daily_run.quote_fetch.fetch_quotes_map",
            lambda codes, config=None, *, settings=None: __import__(
                "agent_reach.daily_run.quote_fetch", fromlist=["QuoteFetchResult"]
            ).QuoteFetchResult(quotes={}),
        )
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert codes == {"603986", "002273", "000725"}
        assert not any(c.action == "remove" and "缺少报价" in c.reason for c in result.changes)

    def test_close_enriches_watchlist_quotes_before_affordable_check(
        self, portfolio, settings, monkeypatch
    ):
        settings["watchlist"]["require_affordable_lot"] = True
        settings["watchlist"]["min_size"] = 0
        settings["watchlist"]["hot_topic_adjust_enabled"] = False
        settings["watchlist"]["candidates"] = []
        portfolio["watchlist"] = [
            {"code": "000725", "name": "京东方A"},
            {"code": "688981", "name": "中芯国际"},
        ]
        snapshot = {
            "mss_final": 48.0,
            "watchlist": [],
            "portfolio": {"holdings": portfolio["holdings"]},
        }
        monkeypatch.setattr(
            "agent_reach.daily_run.portfolio_manager.watchlist_per_trade_budget",
            lambda *a, **k: {
                "per_budget": 15_000,
                "deploy_ratio": 0.25,
                "min_cash_ratio": 0.1,
                "commission_rate": 0.0015,
            },
        )

        def _fake_fetch(codes, config=None, *, settings=None):
            from agent_reach.daily_run.quote_fetch import QuoteFetchResult

            quotes = {
                "000725": {"code": "000725", "name": "京东方A", "price": 5.75, "change_pct": 1.0},
                "688981": {"code": "688981", "name": "中芯国际", "price": 119.0, "change_pct": -1.0},
            }
            return QuoteFetchResult(quotes={c: quotes[c] for c in codes if c in quotes})

        monkeypatch.setattr(
            "agent_reach.daily_run.quote_fetch.fetch_quotes_map",
            _fake_fetch,
        )
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "000725" in codes
        assert "688981" not in codes

    def test_morning_removes_unaffordable_watchlist(self, portfolio, snapshot, settings, monkeypatch):
        settings["watchlist"]["require_affordable_lot"] = True
        settings["watchlist"]["min_size"] = 0
        settings["watchlist"]["candidates"] = []
        monkeypatch.setattr(
            "agent_reach.daily_run.portfolio_manager.watchlist_per_trade_budget",
            lambda *a, **k: {
                "per_budget": 15_000,
                "deploy_ratio": 0.25,
                "min_cash_ratio": 0.1,
                "commission_rate": 0.0015,
            },
        )
        snapshot["watchlist"] = [
            {"code": "688981", "name": "中芯国际", "price": 119.0, "change_pct": -1.0},
            {"code": "000725", "name": "京东方A", "price": 5.75, "change_pct": 1.0},
        ]
        portfolio["watchlist"] = [
            {"code": "688981", "name": "中芯国际"},
            {"code": "000725", "name": "京东方A"},
        ]
        result = adjust_watchlist(portfolio, snapshot, settings, "morning")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "688981" not in codes
        assert "000725" in codes
        assert any(
            c.action == "remove" and c.code == "688981" and "不足一手" in c.reason
            for c in result.changes
        )

    def test_add_candidates_skips_unaffordable(self, portfolio, snapshot, settings, monkeypatch):
        settings["watchlist"]["require_affordable_lot"] = True
        settings["watchlist"]["min_size"] = 0
        settings["watchlist"]["hot_topic_adjust_enabled"] = False
        settings["watchlist"]["candidates"] = [
            {"code": "688981", "name": "中芯国际", "keywords": ["中芯"]},
            {"code": "000725", "name": "京东方A", "keywords": ["京东方"]},
        ]
        portfolio["watchlist"] = []
        snapshot["watchlist"] = [
            {"code": "688981", "name": "中芯国际", "price": 119.0},
            {"code": "000725", "name": "京东方A", "price": 5.75},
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
        result = adjust_watchlist(portfolio, snapshot, settings, "morning")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "688981" not in codes
        assert "000725" in codes

    def test_sold_recycle_kept_even_when_unaffordable(self, portfolio, snapshot, settings, monkeypatch):
        settings["watchlist"]["require_affordable_lot"] = True
        settings["watchlist"]["min_size"] = 0
        settings["watchlist"]["candidates"] = []
        monkeypatch.setattr(
            "agent_reach.daily_run.portfolio_manager.watchlist_per_trade_budget",
            lambda *a, **k: {
                "per_budget": 15_000,
                "deploy_ratio": 0.25,
                "min_cash_ratio": 0.1,
                "commission_rate": 0.0015,
            },
        )
        snapshot["watchlist"] = [
            {"code": "688981", "name": "中芯国际", "price": 119.0, "change_pct": -1.0},
        ]
        portfolio["watchlist"] = [
            {
                "code": "688981",
                "name": "中芯国际",
                "source": "sold_recycle",
                "reason": "盘中卖出，收盘复盘回收入观察池",
            },
        ]
        result = adjust_watchlist(portfolio, snapshot, settings, "morning")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "688981" in codes


class TestMorningCandidateQuoteEnrich:
    def test_enrich_snapshot_fetches_missing_candidate_quotes(self, portfolio, settings, monkeypatch):
        settings["watchlist"]["require_affordable_lot"] = True
        settings["watchlist"]["candidates"] = [
            {"code": "000725", "name": "京东方A", "keywords": ["京东方"]},
            {"code": "688981", "name": "中芯国际", "keywords": ["中芯"]},
        ]
        snapshot = {
            "code": "688008",
            "price": 247.15,
            "portfolio": {"holdings": portfolio["holdings"]},
            "watchlist": [],
        }

        def _fake_fetch(codes, config=None, *, settings=None):
            from agent_reach.daily_run.quote_fetch import QuoteFetchResult

            quotes = {
                "000725": {"code": "000725", "name": "京东方A", "price": 5.75, "change_pct": 1.0},
                "688981": {"code": "688981", "name": "中芯国际", "price": 119.0, "change_pct": -1.0},
            }
            return QuoteFetchResult(quotes={c: quotes[c] for c in codes if c in quotes})

        monkeypatch.setattr(
            "agent_reach.daily_run.quote_fetch.fetch_quotes_map",
            _fake_fetch,
        )
        enrich_snapshot_with_watchlist_candidate_quotes(snapshot, portfolio, settings)
        by_code = {w["code"]: w for w in snapshot["watchlist"]}
        assert by_code["000725"]["price"] == 5.75
        assert by_code["688981"]["price"] == 119.0

    def test_morning_adjust_adds_candidates_after_quote_enrich(
        self, portfolio, settings, monkeypatch
    ):
        settings["watchlist"]["require_affordable_lot"] = True
        settings["watchlist"]["min_size"] = 1
        settings["watchlist"]["hot_topic_adjust_enabled"] = False
        settings["watchlist"]["candidates"] = [
            {"code": "000725", "name": "京东方A", "keywords": ["京东方"]},
        ]
        portfolio = {
            **portfolio,
            "watchlist": [],
            "cash": 61000,
            "total": 100000,
        }
        snapshot = {
            "mss_final": 48.0,
            "mss_breakdown": {"fx": 47, "flow": 48, "global": 46, "sentiment": 53},
            "code": "688008",
            "price": 247.15,
            "portfolio": {
                "holdings": [
                    {"code": "688008", "name": "澜起科技", "price": 247.15, "change_pct": -2.39},
                ],
            },
            "watchlist": [],
        }
        monkeypatch.setattr(
            "agent_reach.daily_run.quote_fetch.fetch_quotes_map",
            lambda codes, config=None, *, settings=None: __import__(
                "agent_reach.daily_run.quote_fetch", fromlist=["QuoteFetchResult"]
            ).QuoteFetchResult(
                quotes={
                    "000725": {
                        "code": "000725",
                        "name": "京东方A",
                        "price": 5.75,
                        "change_pct": 1.0,
                    }
                }
            ),
        )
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
        result = adjust_watchlist(portfolio, snapshot, settings, "morning")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert result.applied is True
        assert "000725" in codes
        assert any(c.action == "add" and c.code == "000725" for c in result.changes)


class TestCloseWeakRotation:
    @staticmethod
    def _patch_rotation_deps(monkeypatch):
        monkeypatch.setattr(
            "agent_reach.daily_run.berkshire.quality_screen.passes_watchlist_gate",
            lambda *a, **k: (True, "ok"),
        )
        monkeypatch.setattr(
            "agent_reach.daily_run.portfolio_manager.watchlist_per_trade_budget",
            lambda *a, **k: {
                "per_budget": 15_000,
                "deploy_ratio": 0.25,
                "min_cash_ratio": 0.1,
                "commission_rate": 0.0015,
            },
        )
        rank = {
            "600001": 5.0,
            "600002": 10.0,
            "600003": 15.0,
            "600004": 20.0,
            "600005": 90.0,
            "600006": 95.0,
        }

        def _pot(cand, **kwargs):
            code = str(cand.get("code") or "")
            return rank.get(code, 50.0)

        monkeypatch.setattr(
            "agent_reach.daily_run.watchlist_potential_score.candidate_potential_sort_key",
            _pot,
        )

    def test_close_weak_rotation_max_default_one_swap(self, portfolio, settings, monkeypatch):
        self._patch_rotation_deps(monkeypatch)
        settings["watchlist"]["min_size"] = 4
        settings["watchlist"]["max_size"] = 10
        settings["watchlist"]["hot_topic_adjust_enabled"] = False
        settings["watchlist"]["close_weak_rotation_enabled"] = True
        settings["watchlist"].pop("close_weak_rotation_max", None)
        settings["watchlist"]["require_affordable_lot"] = False
        settings["watchlist"]["negative_intel_remove_enabled"] = False
        settings["watchlist"]["candidates"] = [
            {"code": "600005", "name": "候选A"},
            {"code": "600006", "name": "候选B"},
        ]
        portfolio["watchlist"] = [
            {"code": "600001", "name": "弱1"},
            {"code": "600002", "name": "弱2"},
            {"code": "600003", "name": "中"},
            {"code": "600004", "name": "强"},
        ]
        snapshot = {
            "mss_final": 48.0,
            "watchlist": [{"code": c["code"], "name": c["name"], "price": 10.0} for c in portfolio["watchlist"]],
            "portfolio": {"holdings": portfolio["holdings"]},
        }
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        removed = [c.code for c in result.changes if c.action == "remove" and "弱票轮换" in c.reason]
        assert len(removed) == 1
        assert removed[0] == "600001"

    def test_close_rotates_lowest_potential_at_min_size(self, portfolio, settings, monkeypatch):
        self._patch_rotation_deps(monkeypatch)
        settings["watchlist"]["min_size"] = 4
        settings["watchlist"]["max_size"] = 10
        settings["watchlist"]["hot_topic_adjust_enabled"] = False
        settings["watchlist"]["close_weak_rotation_enabled"] = True
        settings["watchlist"]["close_weak_rotation_max"] = 2
        settings["watchlist"]["require_affordable_lot"] = False
        settings["watchlist"]["negative_intel_remove_enabled"] = False
        settings["watchlist"]["candidates"] = [
            {"code": "600005", "name": "候选A"},
            {"code": "600006", "name": "候选B"},
        ]
        portfolio["watchlist"] = [
            {"code": "600001", "name": "弱1"},
            {"code": "600002", "name": "弱2"},
            {"code": "600003", "name": "中"},
            {"code": "600004", "name": "强"},
        ]
        snapshot = {
            "mss_final": 48.0,
            "watchlist": [{"code": c["code"], "name": c["name"], "price": 10.0} for c in portfolio["watchlist"]],
            "portfolio": {"holdings": portfolio["holdings"]},
        }
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert codes == {"600003", "600004", "600005", "600006"}
        assert any(c.action == "remove" and c.code == "600001" and "弱票轮换" in c.reason for c in result.changes)
        assert any(c.action == "remove" and c.code == "600002" for c in result.changes)
        assert any(c.action == "add" and c.code == "600005" for c in result.changes)
        assert not any("刷新" in c.reason for c in result.changes)

    def test_close_weak_rotation_disabled_skips_swap(self, portfolio, settings, monkeypatch):
        self._patch_rotation_deps(monkeypatch)
        settings["watchlist"]["min_size"] = 4
        settings["watchlist"]["close_weak_rotation_enabled"] = False
        settings["watchlist"]["candidates"] = [{"code": "600005", "name": "候选A"}]
        portfolio["watchlist"] = [
            {"code": "600001", "name": "弱1"},
            {"code": "600002", "name": "弱2"},
            {"code": "600003", "name": "中"},
            {"code": "600004", "name": "强"},
        ]
        snapshot = {
            "mss_final": 48.0,
            "watchlist": [{"code": c["code"], "name": c["name"], "price": 10.0} for c in portfolio["watchlist"]],
            "portfolio": {"holdings": portfolio["holdings"]},
        }
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert codes == {"600001", "600002", "600003", "600004"}
        assert not any("弱票轮换" in c.reason for c in result.changes)

    def test_close_rotation_preserves_sold_recycle(self, portfolio, settings, monkeypatch):
        self._patch_rotation_deps(monkeypatch)
        settings["watchlist"]["min_size"] = 3
        settings["watchlist"]["close_weak_rotation_max"] = 2
        settings["watchlist"]["close_weak_rotation_enabled"] = True
        settings["watchlist"]["candidates"] = [{"code": "600005", "name": "候选A"}]
        portfolio["watchlist"] = [
            {"code": "600001", "name": "弱1"},
            {"code": "600002", "name": "弱2", "source": "sold_recycle", "reason": "盘中卖出回收"},
            {"code": "600003", "name": "中"},
        ]
        snapshot = {
            "mss_final": 48.0,
            "watchlist": [{"code": c["code"], "name": c["name"], "price": 10.0} for c in portfolio["watchlist"]],
            "portfolio": {"holdings": portfolio["holdings"]},
        }
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "600002" in codes
        assert "600001" not in codes
        assert "600005" in codes


class TestSectorDiversificationCap:
    def test_add_candidates_respects_max_per_sector(self, portfolio, snapshot, settings):
        settings["watchlist"]["min_size"] = 0
        settings["watchlist"]["max_size"] = 10
        settings["watchlist"]["hot_topic_adjust_enabled"] = False
        settings["watchlist"]["sector_diversification"] = {"enabled": True, "max_per_sector": 2}
        settings["watchlist"]["candidates"] = [
            {"code": "688981", "name": "中芯国际", "keywords": ["半导体"]},
            {"code": "688012", "name": "中微公司", "keywords": ["半导体"]},
            {"code": "600584", "name": "长电科技", "keywords": ["半导体"]},
            {"code": "000725", "name": "京东方A", "keywords": ["面板"]},
        ]
        settings["watchlist"]["sector_pools"] = {
            "半导体": [
                {"code": "688981", "name": "中芯国际"},
                {"code": "688012", "name": "中微公司"},
                {"code": "600584", "name": "长电科技"},
            ],
            "面板": [{"code": "000725", "name": "京东方A"}],
        }
        portfolio["watchlist"] = []
        snapshot["watchlist"] = []
        for code, name in [
            ("688981", "中芯国际"),
            ("688012", "中微公司"),
            ("600584", "长电科技"),
            ("000725", "京东方A"),
        ]:
            snapshot.setdefault("watchlist", []).append(
                {"code": code, "name": name, "price": 10.0, "sector": "半导体" if code != "000725" else "面板"}
            )
        result = adjust_watchlist(portfolio, snapshot, settings, "morning")
        semi = [
            w
            for w in result.portfolio["watchlist"]
            if str(w.get("sector") or "").startswith("半导体") or w["code"] in {"688981", "688012", "600584"}
        ]
        assert len(semi) <= 2
        assert any(w["code"] == "000725" for w in result.portfolio["watchlist"])

    def test_enforce_trims_third_same_sector(self, portfolio, snapshot, settings):
        settings["watchlist"]["min_size"] = 0
        settings["watchlist"]["auto_adjust_enabled"] = True
        settings["watchlist"]["sector_diversification"] = {"enabled": True, "max_per_sector": 2}
        portfolio["watchlist"] = [
            {"code": "688981", "name": "中芯国际", "sector": "半导体", "potential_score": 60},
            {"code": "688012", "name": "中微公司", "sector": "半导体", "potential_score": 70},
            {"code": "600584", "name": "长电科技", "sector": "半导体", "potential_score": 50},
        ]
        snapshot["watchlist"] = [
            {"code": c["code"], "name": c["name"], "price": 10.0, "sector": "半导体"}
            for c in portfolio["watchlist"]
        ]
        result = adjust_watchlist(portfolio, snapshot, settings, "close")
        codes = {w["code"] for w in result.portfolio["watchlist"]}
        assert "600584" not in codes
        assert len(codes) == 2
