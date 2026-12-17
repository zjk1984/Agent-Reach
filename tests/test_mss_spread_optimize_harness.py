# -*- coding: utf-8
"""MSS spread optimize harness — grid, persist, weekly hook."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_reach.daily_run.mss_spread_optimize_harness import (
    persist_mss_spread_optimize_closure,
    run_mss_spread_grid,
    spread_optimize_to_harness_evidence,
)


@pytest.fixture
def spread_env(tmp_path, monkeypatch):
    reports = tmp_path / "reports" / "mss_spread_optimize"
    reports.mkdir(parents=True)
    monkeypatch.setattr(
        "agent_reach.daily_run.mss_spread_optimize_harness.spread_optimize_reports_dir",
        lambda: reports,
    )
    return reports


def _forecast_with_mss_misses() -> dict:
    return {
        "week_start": "2026-08-04",
        "week_end": "2026-08-08",
        "actuals": {
            "2026-08-04": {
                "mss_predicted": [48.0, 52.0],
                "mss_actual": 54.0,
                "mss_hit": False,
            },
            "2026-08-05": {
                "mss_predicted": [49.0, 53.0],
                "mss_actual": 54.0,
                "mss_hit": False,
            },
            "2026-08-06": {
                "mss_predicted": [50.0, 54.0],
                "mss_actual": 51.0,
                "mss_hit": True,
            },
        },
    }


def test_spread_grid_disabled_by_default():
    result = run_mss_spread_grid(_forecast_with_mss_misses(), settings={})
    assert result["skipped"] is True


def test_spread_grid_finds_wider_band(spread_env):
    settings = {
        "mss_forecast": {
            "base_spread": 8,
            "vol_multiplier": 6,
            "spread_optimize_harness": {
                "enabled": True,
                "min_hit_improvement_pp": 5.0,
                "base_spread_grid": [8, 10, 12, 14],
                "vol_multiplier_grid": [6, 8, 10],
            },
        }
    }
    result = run_mss_spread_grid(_forecast_with_mss_misses(), settings=settings)
    assert result["skipped"] is False
    assert result["best"]["hit_rate_pct"] > result["current"]["hit_rate_pct"]
    assert result["recommend_harness"] is True
    assert result["trials"] == 12


def test_persist_writes_index(spread_env):
    settings = {
        "mss_forecast": {
            "base_spread": 8,
            "vol_multiplier": 6,
            "spread_optimize_harness": {
                "enabled": True,
                "harness_evolve": False,
                "min_hit_improvement_pp": 0.0,
            },
        }
    }
    with patch(
        "agent_reach.daily_run.mss_spread_optimize_harness.apply_mss_spread_optimize_harness_refinement",
        return_value={"skipped": True},
    ):
        out = persist_mss_spread_optimize_closure(_forecast_with_mss_misses(), settings=settings)
    assert out["skipped"] is False
    week_path = Path(out["path"])
    assert week_path.is_file()
    index = spread_env / "index.json"
    assert index.is_file()
    rows = json.loads(index.read_text(encoding="utf-8"))
    assert len(rows) == 1
    assert rows[0]["week_start"] == "2026-08-04"


def test_harness_evidence_policy_line():
    result = {
        "recommend_harness": True,
        "week_start": "2026-08-04",
        "week_end": "2026-08-08",
        "replay_days": 3,
        "hit_improvement_pp": 33.3,
        "current": {"base_spread": 8, "vol_multiplier": 6, "hit_rate_pct": 33.3},
        "best": {"base_spread": 14, "vol_multiplier": 10, "hit_rate_pct": 66.6},
    }
    ev = spread_optimize_to_harness_evidence(result)
    assert ev["policy"]
    assert "base_spread=14" in ev["policy"][0]


def test_weekly_harness_skips_when_disabled(monkeypatch):
    from agent_reach.daily_run.weekly_harness_skills import run_weekly_harness_refinements

    monkeypatch.setattr(
        "agent_reach.daily_run.mss_spread_optimize_harness.apply_mss_spread_optimize_from_weekly_report",
        lambda *a, **k: {"skipped": True, "reason": "disabled"},
    )
    report = run_weekly_harness_refinements(
        {"week_start": "2026-08-04"},
        settings={"harness": {"jobs": {"mss_spread_optimize": True}}},
    )
    assert report.mss_spread_optimize.get("skipped") is True


def test_weekly_harness_loads_forecast(monkeypatch, spread_env):
    from agent_reach.daily_run.weekly_harness_skills import run_weekly_harness_refinements

    fc = _forecast_with_mss_misses()
    monkeypatch.setattr(
        "agent_reach.daily_run.week_forecast.load_forecast",
        lambda ws: fc if ws == date(2026, 8, 4) else None,
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.harness_skill_base.apply_skill_refinement",
        lambda job, evidence, **kw: {"job": job, "changes": 1, "skipped": False},
    )
    settings = {
        "harness": {"jobs": {"mss_spread_optimize": True}},
        "mss_forecast": {
            "base_spread": 8,
            "vol_multiplier": 6,
            "spread_optimize_harness": {
                "enabled": True,
                "min_hit_improvement_pp": 0.0,
            },
        },
    }
    report = run_weekly_harness_refinements({"week_start": "2026-08-04"}, settings=settings)
    assert report.mss_spread_optimize.get("skipped") is False