# -*- coding: utf-8
"""Tests for close daily report persistence (11-field TASK-05 format)."""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import patch

from agent_reach.daily_run.close_daily_report import (
    CloseDailyReportPayload,
    build_close_daily_report,
    close_daily_json_path,
    close_daily_report_path,
    persist_close_daily_report,
    render_close_daily_report_markdown,
    resolve_inception_date,
)


def test_resolve_inception_from_settings():
    inc, src = resolve_inception_date(settings={"ops": {"close_daily_report": {"inception_date": "2026-08-01"}}})
    assert inc == date(2026, 8, 1)
    assert "inception_date" in src


def test_build_report_missing_benchmark_and_history(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "agent_reach.daily_run.close_daily_report.today_shanghai",
        lambda: date(2026, 12, 7),
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.close_daily_report.resolve_inception_date",
        lambda **_: (None, "no history"),
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.close_daily_report._benchmark_index_day",
        lambda *a, **k: (None, "沪深300", "缺：无 market_review"),
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.close_daily_report._current_drawdown_block",
        lambda **_: "缺：pnl_history 无净值序列",
    )
    with patch(
        "agent_reach.daily_run.close_daily_report._cumulative_realized_block",
        return_value="¥1,000.00（来源：FIFO · close_portfolio_summary / 系统轨）",
    ):
        summary = {
            "as_of": "2026-12-07",
            "end_total": 100000,
            "cash": 40000,
            "daily_pnl_pct": 0.5,
            "realized_pnl": 0,
            "stock_pnl": 500,
            "holdings_count": 3,
            "watchlist_count": 5,
            "position_change": "无调仓",
        }
        payload = build_close_daily_report(portfolio_summary=summary, settings={})

    fields = payload.fields
    assert fields["date"] == "2026-12-07"
    assert "缺" in fields["benchmark_daily"]
    assert "缺" in fields["cumulative_excess"]
    assert fields["holdings_count"].startswith("3 只")
    md = render_close_daily_report_markdown(payload)
    assert "收盘日报 · 2026-12-07" in md
    assert "系统轨" in md


def test_persist_writes_markdown_and_json(tmp_path, monkeypatch):
    payload = CloseDailyReportPayload(
        session_date="2026-12-07",
        title="收盘日报 · 2026-12-07（北京时间）",
        fields={"date": "2026-12-07", "anomalies": "无"},
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.close_daily_report.build_close_daily_report",
        lambda **_: payload,
    )
    out = persist_close_daily_report(
        portfolio_summary={"as_of": "2026-12-07"},
        settings={"ops": {"close_daily_report": {"enabled": True}}},
        base_dir=tmp_path,
    )
    assert out["ok"]
    assert close_daily_report_path("2026-12-07", base_dir=tmp_path).is_file()
    assert close_daily_json_path("2026-12-07", base_dir=tmp_path).is_file()
    data = json.loads(close_daily_json_path("2026-12-07", base_dir=tmp_path).read_text(encoding="utf-8"))
    assert data["schema_version"] == 1


def test_schema_version_constant():
    from agent_reach.daily_run.close_daily_report import CLOSE_DAILY_REPORT_SCHEMA_VERSION

    assert CLOSE_DAILY_REPORT_SCHEMA_VERSION == 1