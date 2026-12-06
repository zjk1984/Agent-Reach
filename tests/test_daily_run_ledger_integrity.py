# -*- coding: utf-8
"""TASK-07: trade ledger integrity scan + append guards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_reach.daily_run.ledger_integrity import (
    prepare_trade_ledger_append,
    scan_trade_ledger_integrity,
)
from agent_reach.daily_run.portfolio_manager import TradeAction, append_trade_ledger


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "ledger_integrity_t1_duplicates.jsonl"


def test_scan_detects_duplicate_trade_id_t1():
    report = scan_trade_ledger_integrity(FIXTURE)
    assert report.duplicate_trade_id_groups.get("T1")
    assert len(report.duplicate_trade_id_groups["T1"]) >= 2
    kinds = {a.kind for a in report.anomalies}
    assert "duplicate_trade_id" in kinds or "duplicate_trade_id_same_fill" in kinds
    assert report.anomaly_count >= 2
    assert report.ok is False


def test_append_resolves_trade_id_suffix(tmp_path, monkeypatch):
    ledger = tmp_path / "trade_ledger.jsonl"
    ledger.write_text(
        json.dumps(
            {
                "at": "2026-10-20T01:00:00+00:00",
                "trade_id": "T1",
                "actions": [
                    {
                        "side": "buy",
                        "code": "000725",
                        "shares": 100,
                        "price": 5.0,
                        "amount": 500.0,
                        "commission": 5.0,
                    }
                ],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("agent_reach.daily_run.realized_pnl.default_ledger_path", lambda: ledger)
    monkeypatch.setattr("agent_reach.daily_run.portfolio_manager.default_ledger_path", lambda: ledger)

    actions = [
        TradeAction(
            side="buy",
            code="002583",
            name="海能达",
            shares=100,
            price=8.0,
            amount=800.0,
            commission=5.0,
            reasoning="test",
        )
    ]
    plan = prepare_trade_ledger_append(actions, trade_id="T1", path=ledger)
    assert plan.should_append is True
    assert plan.trade_id == "T1@002583"

    enriched = append_trade_ledger(actions, trade_id="T1", path=ledger)
    assert enriched
    lines = ledger.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    last = json.loads(lines[-1])
    assert last["trade_id"] == "T1@002583"


def test_append_idempotent_same_fingerprint(tmp_path, monkeypatch):
    ledger = tmp_path / "trade_ledger.jsonl"
    monkeypatch.setattr("agent_reach.daily_run.realized_pnl.default_ledger_path", lambda: ledger)
    monkeypatch.setattr("agent_reach.daily_run.portfolio_manager.default_ledger_path", lambda: ledger)
    monkeypatch.setattr(
        "agent_reach.daily_run.trade_calendar.today_shanghai",
        lambda: __import__("datetime").date(2026, 10, 23),
    )

    actions = [
        TradeAction(
            side="buy",
            code="000725",
            name="京东方A",
            shares=200,
            price=5.95,
            amount=1190.0,
            commission=5.0,
            reasoning="test",
        )
    ]
    append_trade_ledger(actions, trade_id="T5", path=ledger)
    append_trade_ledger(actions, trade_id="T5", path=ledger)
    assert len(ledger.read_text(encoding="utf-8").strip().splitlines()) == 1