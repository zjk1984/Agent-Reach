# -*- coding: utf-8
from __future__ import annotations

import json
from datetime import date

from agent_reach.daily_run.forecast_eval_loop import (
    aggregate_model_metrics,
    build_tri_model_eval_rows,
    eval_loop_cfg,
    register_eval_pending_after_save,
    run_eval_loop_at_close,
)


def test_eval_loop_disabled_by_default():
    assert eval_loop_cfg({})["enabled"] is False
    assert eval_loop_cfg({"week_forecast": {"eval_loop": {"enabled": True}}})["enabled"] is True


def test_register_pending_when_enabled(monkeypatch, tmp_path):
    monkeypatch.setattr("agent_reach.daily_run.forecast_eval_loop.forecasts_dir", lambda: tmp_path)
    monkeypatch.setattr(
        "agent_reach.daily_run.forecast_eval_loop.load_settings",
        lambda: {"week_forecast": {"eval_loop": {"enabled": True}}},
        raising=False,
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.settings.load_settings",
        lambda: {"week_forecast": {"eval_loop": {"enabled": True}}},
    )
    fc = {
        "week_start": "2026-07-14",
        "week_end": "2026-07-18",
        "trading_days": ["2026-07-14", "2026-07-15"],
        "symbols": {},
    }
    out = register_eval_pending_after_save(fc)
    assert out["skipped"] is False
    pending = json.loads((tmp_path / "eval_pending.json").read_text(encoding="utf-8"))
    assert "2026-07-14" in pending["weeks"]["2026-07-14"]["days"]


def test_tri_model_rows_and_metrics():
    forecast = {
        "week_start": "2026-07-14",
        "trading_days": ["2026-07-14"],
        "symbols": {
            "688008": {
                "name": "澜起",
                "days": {
                    "2026-07-14": {
                        "direction": "up",
                        "expected_change_pct": 0.8,
                        "mc_change_pct": 1.0,
                        "kronos_change_pct": 0.5,
                        "blended": True,
                        "blend_weight": 0.35,
                    }
                },
            }
        },
        "kronos_paths": {
            "688008": {
                "available": True,
                "days": {"2026-07-14": {"change_pct": 0.5, "direction": "up"}},
            }
        },
    }
    rows = build_tri_model_eval_rows(forecast, "2026-07-14", {"688008": 1.2})
    assert len(rows) == 3
    metrics = aggregate_model_metrics(rows)
    assert metrics["blend"]["n"] == 1
    assert metrics["kronos"]["direction_hit_rate"] == 1.0


def test_run_eval_loop_skipped_when_disabled():
    out = run_eval_loop_at_close({}, settings={"week_forecast": {"eval_loop": {"enabled": False}}})
    assert out["skipped"] is True