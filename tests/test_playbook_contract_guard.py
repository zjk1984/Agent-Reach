# -*- coding: utf-8
"""Tests for playbook contract guards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_reach.daily_run.playbook_contract_guard import (
    auto_total_stock_weight_cap_pct,
    playbook_contract_active,
    playbook_contract_buy_block,
    playbook_contract_cap_buy_shares,
    playbook_contract_sell_block,
    resolve_single_name_weight_ceiling_pct,
    resolve_symbol_contract,
    stock_weight_pct,
    watchlist_pool_codes,
)
from agent_reach.daily_run.settings import validate_settings


@pytest.fixture
def playbook_settings():
    return {
        "finance_close": {
            "max_position_pct": 35,
            "min_cash_pct": 5,
            "max_gross_exposure_pct": 100,
        },
        "playbook_contract": {
            "enabled": True,
            "require_morning_handoff": True,
            "total_stock_weight_cap_pct": None,
            "target_tolerance_pp": 2.0,
            "hard_stop_prices": {"002583": 8.0},
            "symbols": {
                "688008": {"block_add": True, "target_weight_pct": 19.0},
                "002583": {"min_weight_pct": 7.0, "target_weight_pct": 10.0},
                "002415": {"block_add": True, "max_weight_pct": 13.0, "target_weight_pct": 13.0},
            },
        },
        "trading": {"commission_rate": 0.0015},
        "thresholds": {"min_cash_ratio": 0.05, "max_snapshot_age_hours": 24},
        "mss_weights": {},
        "position": {"deploy_ratio": 0.25, "max_position_pct": 25.0},
    }


@pytest.fixture
def morning_handoff(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_REACH_PLAYBOOK_USE_HANDOFF", "1")
    payload = {
        "morning_date": "2026-09-22",
        "action_checklist": [
            {
                "code": "002415",
                "name": "海康威视",
                "operation": "持有",
                "target_weight_pct": 13.0,
                "current_weight_pct": 12.6,
            },
            {
                "code": "688008",
                "name": "澜起科技",
                "operation": "观望",
                "target_weight_pct": 20.0,
                "current_weight_pct": 20.3,
            },
        ],
    }
    handoff_dir = tmp_path / "handoff"
    handoff_dir.mkdir()
    path = handoff_dir / "morning_2026-09-22.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    last = handoff_dir / "last_morning_handoff.json"
    last.write_text(json.dumps(payload), encoding="utf-8")

    import agent_reach.daily_run.close_morning_handoff as cmh

    monkeypatch.setattr(cmh, "_HANDOFF_DIR", handoff_dir)
    monkeypatch.setattr(
        "agent_reach.daily_run.trade_calendar.today_shanghai",
        lambda: __import__("datetime").date(2026, 9, 22),
    )
    return payload


@pytest.fixture
def close_handoff_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_REACH_PLAYBOOK_USE_HANDOFF", "1")
    payload = {
        "close_date": "2026-09-21",
        "positions": {
            "002415": {
                "name": "海康威视",
                "weight_pct": 12.6,
                "shares": 400,
                "close_price": 32.58,
            },
            "688008": {
                "name": "澜起科技",
                "weight_pct": 20.3,
                "shares": 100,
                "close_price": 210.0,
            },
        },
    }
    handoff_dir = tmp_path / "handoff"
    handoff_dir.mkdir()
    close_path = handoff_dir / "close_2026-09-21.json"
    close_path.write_text(json.dumps(payload), encoding="utf-8")
    last = handoff_dir / "last_close_handoff.json"
    last.write_text(json.dumps(payload), encoding="utf-8")

    import agent_reach.daily_run.close_morning_handoff as cmh

    monkeypatch.setattr(cmh, "_HANDOFF_DIR", handoff_dir)
    monkeypatch.setattr(
        "agent_reach.daily_run.trade_calendar.today_shanghai",
        lambda: __import__("datetime").date(2026, 9, 22),
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.prior_close.prev_trading_day",
        lambda day, **_: __import__("datetime").date(2026, 9, 21),
    )
    return payload


def test_inactive_without_morning_handoff(playbook_settings):
    portfolio = {
        "total": 103_000,
        "cash": 57_000,
        "holdings": [{"code": "002415", "shares": 400, "price": 32.58}],
    }
    block = playbook_contract_buy_block(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot={"code": "002415", "price": 33.23},
        code="002415",
    )
    assert block is None


def test_close_fallback_inactive_by_default_without_morning(playbook_settings, close_handoff_fallback):
    assert playbook_contract_active(playbook_settings) is False


def test_close_fallback_active_when_opted_in(playbook_settings, close_handoff_fallback):
    playbook_settings["playbook_contract"]["morning_handoff_close_fallback"] = True
    assert playbook_contract_active(playbook_settings) is True


def test_close_fallback_merges_static_symbol_contract(playbook_settings, close_handoff_fallback):
    playbook_settings["playbook_contract"]["morning_handoff_close_fallback"] = True
    row = resolve_symbol_contract("002415", settings=playbook_settings)
    assert row["block_add"] is True
    assert row["target_weight_pct"] == 13.0


def test_close_fallback_blocks_buy_like_morning(playbook_settings, close_handoff_fallback):
    playbook_settings["playbook_contract"]["morning_handoff_close_fallback"] = True
    portfolio = {
        "total": 103_000,
        "cash": 57_000,
        "holdings": [
            {"code": "002415", "name": "海康", "shares": 400, "price": 32.58, "cost": 32.57},
            {"code": "688008", "name": "澜起", "shares": 100, "price": 210.0, "cost": 255.87},
        ],
    }
    snapshot = {"code": "002415", "name": "海康威视", "price": 33.23}
    block = playbook_contract_buy_block(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot=snapshot,
        code="002415",
    )
    assert block is not None
    assert block.block_kind == "playbook_no_add"


def test_resolve_symbol_contract_merges_handoff(playbook_settings, morning_handoff):
    row = resolve_symbol_contract("002415", settings=playbook_settings)
    assert row["operation"] == "持有"
    assert row["block_add"] is True
    assert row["target_weight_pct"] == 13.0


def test_buy_blocked_for_hold_operation(playbook_settings, morning_handoff):
    portfolio = {
        "total": 103_000,
        "cash": 57_000,
        "holdings": [
            {"code": "002415", "name": "海康", "shares": 400, "price": 32.58, "cost": 32.57},
            {"code": "688008", "name": "澜起", "shares": 100, "price": 210.0, "cost": 255.87},
        ],
    }
    snapshot = {"code": "002415", "name": "海康威视", "price": 33.23}
    block = playbook_contract_buy_block(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot=snapshot,
        code="002415",
    )
    assert block is not None
    assert block.block_kind == "playbook_no_add"


def test_sell_blocked_below_playbook_floor(playbook_settings):
    portfolio = {
        "total": 104_000,
        "cash": 50_000,
        "holdings": [
            {"code": "002583", "name": "海能达", "shares": 1200, "price": 8.17, "cost": 12.618},
        ],
    }
    snapshot = {"code": "002583", "price": 8.17}
    block = playbook_contract_sell_block(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot=snapshot,
        code="002583",
        sell_shares=400,
        sell_kind="defensive_trim",
        price=8.17,
    )
    assert block is not None
    assert block.block_kind == "playbook_weight_floor"


def test_sell_allowed_at_hard_stop(playbook_settings):
    portfolio = {
        "total": 104_000,
        "cash": 50_000,
        "holdings": [
            {"code": "002583", "name": "海能达", "shares": 1200, "price": 7.95, "cost": 12.618},
        ],
    }
    block = playbook_contract_sell_block(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot={"code": "002583", "price": 7.95},
        code="002583",
        sell_shares=400,
        sell_kind="defensive_trim",
        price=7.95,
    )
    assert block is None


def test_weight_ceiling_downsizes_instead_of_whole_order_block(playbook_settings, morning_handoff):
    playbook_settings["playbook_contract"]["symbols"]["002415"]["block_add"] = False
    playbook_settings["position"] = {"deploy_ratio": 0.25, "max_position_pct": 50.0}
    playbook_settings["trading"] = {"commission_rate": 0.0015}
    playbook_settings["thresholds"]["min_cash_ratio"] = 0.0
    playbook_settings["playbook_contract"]["symbols"]["002415"].pop("max_weight_pct", None)
    portfolio = {
        "total": 103_000,
        "cash": 57_000,
        "holdings": [
            {"code": "002415", "name": "海康", "shares": 200, "price": 32.58, "cost": 32.57},
        ],
    }
    snapshot = {"code": "002415", "name": "海康威视", "price": 33.23}
    enriched = {"002415": {"code": "002415", "price": 33.23}}
    size = playbook_contract_cap_buy_shares(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot=snapshot,
        enriched=enriched,
        code="002415",
        requested_shares=500,
        price=33.23,
        session_active=True,
    )
    assert size.block is None
    assert size.shares > 0
    assert size.shares < 500
    ceiling = resolve_single_name_weight_ceiling_pct(
        resolve_symbol_contract("002415", settings=playbook_settings),
        settings=playbook_settings,
    )
    assert ceiling == pytest.approx(15.0)


def test_watchlist_on_snapshot_root_allows_new_buy(playbook_settings, morning_handoff):
    """Regression: intraday snapshots keep watchlist on root, not portfolio sub-dict."""
    portfolio = {
        "total": 102_496.79,
        "cash": 76_958.79,
        "holdings": [
            {"code": "002583", "name": "海能达", "shares": 600, "price": 8.46, "cost": 8.0},
        ],
    }
    snapshot = {
        "code": "002236",
        "name": "大华股份",
        "price": 15.25,
        "watchlist": [
            {"code": "002236", "name": "大华股份"},
            {"code": "000100", "name": "TCL科技"},
        ],
    }
    block = playbook_contract_buy_block(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot=snapshot,
        code="002236",
    )
    assert block is None


def test_total_cap_auto_from_finance_close(playbook_settings):
    assert auto_total_stock_weight_cap_pct(playbook_settings) == pytest.approx(95.0)


def test_empty_watchlist_pool_blocks_new_buy(playbook_settings, morning_handoff):
    portfolio = {"total": 100_000, "cash": 90_000, "holdings": []}
    snapshot = {"code": "002236", "price": 15.0, "watchlist": []}
    assert watchlist_pool_codes(portfolio, snapshot) == []
    block = playbook_contract_buy_block(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot=snapshot,
        code="002236",
    )
    assert block is not None
    assert block.block_kind == "playbook_empty_pool"


def test_headroom_below_one_lot_rejects_with_reason(playbook_settings, morning_handoff):
    playbook_settings["playbook_contract"]["total_stock_weight_cap_pct"] = 23.0
    portfolio = {
        "total": 100_000,
        "cash": 30_000,
        "holdings": [{"code": "688008", "shares": 100, "price": 220.0}],
    }
    enriched = {"688008": {"code": "688008", "price": 220.0}}
    size = playbook_contract_cap_buy_shares(
        settings=playbook_settings,
        portfolio=portfolio,
        snapshot={"watchlist": [{"code": "688008"}]},
        enriched=enriched,
        code="688008",
        requested_shares=200,
        price=220.0,
        session_active=True,
    )
    assert size.block is not None
    assert size.block.block_kind == "playbook_headroom_lot"
    assert "不足一手" in size.block.reason


def test_single_name_hard_cap_never_above_finance_close(playbook_settings):
    contract = resolve_symbol_contract("002415", settings=playbook_settings)
    ceiling = resolve_single_name_weight_ceiling_pct(contract, settings=playbook_settings)
    assert ceiling <= 35.0
    assert ceiling == pytest.approx(13.0)
    playbook_settings["playbook_contract"]["symbols"]["002415"].pop("max_weight_pct", None)
    contract2 = resolve_symbol_contract("002415", settings=playbook_settings)
    assert resolve_single_name_weight_ceiling_pct(contract2, settings=playbook_settings) == pytest.approx(15.0)


def test_validate_settings_rejects_cap_above_auto(playbook_settings):
    bad = dict(playbook_settings)
    bad["playbook_contract"] = dict(bad["playbook_contract"])
    bad["playbook_contract"]["total_stock_weight_cap_pct"] = 99.0
    with pytest.raises(ValueError, match="exceeds risk-framework auto cap"):
        validate_settings(bad)


def test_validate_settings_rejects_symbol_max_above_35(playbook_settings):
    bad = dict(playbook_settings)
    bad["playbook_contract"] = dict(bad["playbook_contract"])
    bad["playbook_contract"]["symbols"] = {"999001": {"max_weight_pct": 40.0}}
    with pytest.raises(ValueError, match="max_weight_pct"):
        validate_settings(bad)
