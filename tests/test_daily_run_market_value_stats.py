# -*- coding: utf-8
"""TASK-13: market-value total, weights, drawdown, ledger gap."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_reach.daily_run.market_value_stats import (
    LEGACY_BOOK_PEAK_NAV,
    build_market_value_snapshot,
    compute_market_value_total,
    lifetime_drawdown_pct,
    reconcile_book_vs_market,
)

_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "market_value_stats_2026-12-06.json"


def _load_fixture() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def test_jack_2026_12_06_offline_verification():
    data = _load_fixture()
    pf = data["portfolio"]
    truth = data["jack_truth"]
    enriched: dict = {}

    mtm = compute_market_value_total(pf, enriched)
    assert mtm == pytest.approx(truth["market_value_total"], abs=2.0)

    snap = build_market_value_snapshot(pf, enriched, as_of=data["as_of"])
    assert snap.book_total_stored == pytest.approx(truth["book_total_stored"], abs=0.01)
    assert snap.book_vs_market_gap == pytest.approx(truth["book_vs_market_gap"], abs=2.0)
    assert snap.cash_weight_pct == pytest.approx(truth["weights_pct"]["cash"], abs=0.15)

    by_code = {r.code: r.weight_pct for r in snap.holdings}
    assert by_code["000725"] == pytest.approx(truth["weights_pct"]["000725"], abs=0.15)
    assert by_code["002583"] == pytest.approx(truth["weights_pct"]["002583"], abs=0.15)
    assert by_code["688008"] == pytest.approx(truth["weights_pct"]["688008"], abs=0.15)

    dd = lifetime_drawdown_pct(mtm, legacy_peak=truth["legacy_peak_nav"])
    assert dd["peak_nav"] == pytest.approx(truth["legacy_peak_nav"], abs=0.01)
    assert dd["drawdown_pct"] == pytest.approx(truth["drawdown_pct"], abs=0.1)

    gap = reconcile_book_vs_market(pf, enriched)
    assert gap["book_vs_market_gap"] == pytest.approx(truth["book_vs_market_gap"], abs=2.0)


def test_missing_mark_not_filled_with_cost():
    pf = {
        "cash": 10000.0,
        "total": 50000.0,
        "holdings": [{"code": "000725", "name": "京东方A", "shares": 1000, "cost": 5.0}],
    }
    mtm = compute_market_value_total(pf, {})
    assert mtm == pytest.approx(10000.0)


def test_legacy_peak_constant():
    assert LEGACY_BOOK_PEAK_NAV == pytest.approx(184182.47, abs=0.01)