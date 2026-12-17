# -*- coding: utf-8
"""AR-63: watchlist min_size floor observability (manifest + Executive)."""

from __future__ import annotations

from agent_reach.daily_run.close_improvements import CloseImprovements, generate_close_improvements
from agent_reach.daily_run.executive_block import build_executive_context, format_executive_block
from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.watchlist_manager import (
    WatchlistAdjustResult,
    watchlist_adjust_manifest_summary,
    watchlist_floor_executive_anomaly,
    watchlist_floor_metrics,
    watchlist_removal_allowed_below_min,
)


def _settings():
    s = load_settings()
    s.setdefault("watchlist", {})
    s["watchlist"]["min_size"] = 5
    s["watchlist"]["max_size"] = 10
    return s


def test_watchlist_removal_blocked_at_min_size_without_explicit_reason():
    pf = {
        "holdings": [],
        "watchlist": [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
            {"code": "600001", "name": "A"},
            {"code": "600002", "name": "B"},
            {"code": "600003", "name": "C"},
        ],
    }
    settings = _settings()
    floor = watchlist_floor_metrics(pf, settings)
    assert floor["watchlist_non_held_count"] == 5
    assert floor["watchlist_below_min"] is False
    assert not watchlist_removal_allowed_below_min("收盘按最新热点刷新，移出观察池")


def test_manifest_summary_warn_when_below_min_unchanged():
    pf = {
        "holdings": [],
        "watchlist": [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
        ],
    }
    settings = _settings()
    result = WatchlistAdjustResult(
        applied=False,
        portfolio=pf,
        message="观察池无变更",
        unchanged_reasons=["候选无可补"],
    )
    summary = watchlist_adjust_manifest_summary(
        result,
        enabled=True,
        portfolio=pf,
        settings=settings,
    )
    assert summary["status"] == "warn"
    assert summary["watchlist_below_min"] is True
    assert summary["watchlist_non_held_count"] == 2
    assert summary["watchlist_min_target"] == 5


def test_manifest_summary_partial_when_below_min_after_apply():
    pf = {
        "holdings": [],
        "watchlist": [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
            {"code": "600001", "name": "A"},
        ],
    }
    settings = _settings()
    result = WatchlistAdjustResult(
        applied=True,
        portfolio=pf,
        message="观察池调整 1 项（close）",
        changes=[],
    )
    summary = watchlist_adjust_manifest_summary(
        result,
        enabled=True,
        portfolio=pf,
        settings=settings,
    )
    assert summary["status"] == "partial"
    assert summary["watchlist_below_min"] is True


def test_executive_block_surfaces_watchlist_floor_anomaly():
    metrics = {
        "watchlist_non_held_count": 2,
        "watchlist_min_target": 5,
        "watchlist_below_min": True,
    }
    anomaly = watchlist_floor_executive_anomaly(metrics, adjust_applied=False)
    assert anomaly
    ctx = build_executive_context("close", anomalies=[anomaly])
    settings = load_settings()
    md = format_executive_block(
        report_type="verify",
        settings=settings,
        context=ctx,
        split=False,
        section_count=1,
    )
    assert "观察池 2/5" in md
    assert "**异常:**" in md


def test_close_improvements_high_when_below_min():
    settings = _settings()
    current = {
        "watchlist": [
            {"code": "603986", "name": "兆易创新"},
            {"code": "002273", "name": "水晶光电"},
        ],
        "portfolio": {"holdings": []},
    }
    improvements = generate_close_improvements(
        baseline={},
        current=current,
        verify={},
        settings=settings,
        watchlist_adjust={"applied": False, "message": "观察池无变更"},
    )
    assert isinstance(improvements, CloseImprovements)
    wl_items = [i for i in improvements.items if i.category == "watchlist"]
    assert any(i.priority == "high" and "min_size" in i.title for i in wl_items)