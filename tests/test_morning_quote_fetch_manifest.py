# -*- coding: utf-8
"""AR-54 / M8: D1 quote_fetch on morning run manifests."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from agent_reach.daily_run.morning_catchup import morning_manifest_needs_catchup
from agent_reach.daily_run.schedule import _attach_morning_quote_fetch_manifest_fields


@pytest.fixture
def portfolio():
    return {
        "primary_code": "688008",
        "total": 100000,
        "cash_ratio": 0.5,
        "holdings": [{"code": "688008", "name": "澜起科技", "shares": 100, "cost": 255.0}],
        "watchlist": [{"code": "002273", "name": "水晶光电"}],
    }


def test_morning_manifest_needs_catchup_reads_schedule_nested_snapshot():
    """08:05 catchup must see quote_fetch under payload.result.snapshot (schedule shape)."""
    record = {
        "payload": {
            "job": "morning",
            "result": {
                "snapshot": {
                    "code": "688008",
                    "quote_fetch": {
                        "coverage_pct": 0.0,
                        "errors": {"002273": "no quote from configured sources"},
                        "sources_used": ["eastmoney"],
                    },
                },
                "evaluation": {"audit": {"passed": True}, "gate": {"passed": True}},
            },
        }
    }
    need, reason = morning_manifest_needs_catchup(record)
    assert need is True
    assert "quote_fetch coverage 0%" in reason
    assert "quote errors" in reason


def test_morning_manifest_needs_catchup_reads_top_level_quote_fetch():
    record = {
        "payload": {
            "job": "morning",
            "quote_fetch": {
                "coverage_pct": 0.0,
                "errors": {"600519": "eastmoney: timeout"},
            },
            "result": {"snapshot": {"code": "600519"}},
        }
    }
    need, reason = morning_manifest_needs_catchup(record)
    assert need is True
    assert "600519" not in reason  # count hint only
    assert "quote_fetch coverage 0%" in reason


def test_attach_morning_quote_fetch_manifest_fields():
    payload = {
        "job": "morning",
        "result": {
            "snapshot": {
                "quote_fetch": {
                    "coverage_pct": 66.7,
                    "errors": {"000001": "missing"},
                    "sources_used": ["xueqiu"],
                }
            }
        },
    }
    _attach_morning_quote_fetch_manifest_fields(payload)
    assert payload["quote_fetch"]["coverage_pct"] == 66.7
    assert "000001" in payload["quote_fetch"]["errors"]


@patch("agent_reach.daily_run.run_guard.check_duplicate_job", return_value=None)
@patch("agent_reach.daily_run.intraday.record_morning_scan", return_value={"scan": {"scan_id": "S1"}})
@patch("agent_reach.daily_run.trade_calendar.is_trading_day", return_value=(True, ""))
@patch("agent_reach.daily_run.workflows.save_morning_baseline")
@patch("agent_reach.daily_run.workflows.run_morning")
@patch("agent_reach.daily_run.snapshot_builder.build_and_save")
@patch("agent_reach.daily_run.snapshot_builder.load_portfolio")
@patch("agent_reach.daily_run.schedule._uses_per_symbol_jobs", return_value=False)
def test_morning_run_manifest_persists_quote_fetch_errors(
    mock_per_symbol,
    mock_load,
    mock_build,
    mock_morning,
    mock_save_baseline,
    mock_trading_day,
    mock_morning_scan,
    _mock_dedupe,
    portfolio,
    tmp_path,
    monkeypatch,
):
    mock_load.return_value = portfolio
    mock_build.return_value = ({"code": "688008"}, tmp_path / "snap.json")
    quote_fetch = {
        "coverage_pct": 50.0,
        "errors": {"002273": "no quote from configured sources"},
        "sources_used": ["eastmoney", "xueqiu"],
        "fallback_used": True,
    }
    mock_morning.return_value = {
        "snapshot": {"code": "688008", "quote_fetch": quote_fetch},
        "evaluation": {"audit": {"passed": True}, "gate": {"passed": True}},
    }
    monkeypatch.setattr(
        "agent_reach.daily_run.run_manifest.runs_dir",
        lambda: tmp_path / "runs",
    )

    from agent_reach.daily_run.schedule import run_scheduled

    run_scheduled("morning", push=False)
    manifest_files = list((tmp_path / "runs").rglob("morning_*.json"))
    assert manifest_files
    data = json.loads(manifest_files[0].read_text(encoding="utf-8"))
    payload = data["payload"]
    snap_qf = (payload["result"]["snapshot"]["quote_fetch"])
    assert snap_qf["errors"]["002273"]
    assert payload["quote_fetch"]["coverage_pct"] == 50.0
    assert payload["quote_fetch"]["errors"]["002273"]