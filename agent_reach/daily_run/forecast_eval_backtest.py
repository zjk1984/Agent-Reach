# -*- coding: utf-8
"""Read-only backtest of stored week forecasts vs realized daily moves (tri-model)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.forecast_eval_loop import (
    aggregate_model_metrics,
    build_tri_model_eval_rows,
    eval_loop_cfg,
)
from agent_reach.daily_run.trade_calendar import is_trading_day, today_shanghai
from agent_reach.daily_run.week_forecast import forecasts_dir


def _actual_change_from_history(code: str, ds: str, *, settings: Optional[dict[str, Any]]) -> Optional[float]:
    from agent_reach.daily_run.forecast_eval_loop import _actual_change_from_history as _hist

    return _hist(code, ds, settings=settings)


def collect_verifiable_forecast_rows(
    *,
    settings: Optional[dict[str, Any]] = None,
    as_of: Optional[date] = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Load all on-disk week forecasts; score days strictly before as_of."""
    notes: list[str] = []
    as_of = as_of or today_shanghai()
    root = forecasts_dir()
    if not root.exists():
        return [], ["forecasts_dir missing"]

    all_rows: list[dict[str, Any]] = []
    for path in sorted(root.glob("20*.json")):
        if path.name in {"calibration.json", "tracking.json"}:
            continue
        try:
            forecast = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            notes.append(f"skip unreadable {path.name}")
            continue
        missing_mc = 0
        for ds in forecast.get("trading_days") or []:
            if ds >= as_of.isoformat():
                continue
            try:
                day = date.fromisoformat(ds)
            except ValueError:
                continue
            ok, _ = is_trading_day(day, settings=settings)
            if not ok:
                continue
            actuals_by_code: dict[str, float] = {}
            for code in (forecast.get("symbols") or {}):
                chg = _actual_change_from_history(code, ds, settings=settings)
                if chg is not None:
                    actuals_by_code[code] = chg
            if not actuals_by_code:
                notes.append(f"{path.name} {ds}: no actual quotes")
                continue
            for code, sym in (forecast.get("symbols") or {}).items():
                day_pred = (sym.get("days") or {}).get(ds) or {}
                if day_pred.get("blended") and day_pred.get("mc_change_pct") is None:
                    missing_mc += 1
            rows = build_tri_model_eval_rows(forecast, ds, actuals_by_code, settings=settings)
            all_rows.extend(rows)
        if missing_mc:
            notes.append(
                f"{path.name}: {missing_mc} blended day rows lack mc_change_pct "
                "(MC backfilled via blend_weight反推 when possible)"
            )
    return all_rows, notes


def run_forecast_eval_backtest(
    *,
    settings: Optional[dict[str, Any]] = None,
    as_of: Optional[date] = None,
) -> dict[str, Any]:
    rows, notes = collect_verifiable_forecast_rows(settings=settings, as_of=as_of)
    metrics = aggregate_model_metrics(rows)
    return {
        "as_of": (as_of or today_shanghai()).isoformat(),
        "eval_loop_cfg": eval_loop_cfg(settings),
        "verifiable_rows": len(rows),
        "notes": notes,
        "models": metrics,
    }


def render_backtest_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Kronos / MC / Blend forecast eval baseline",
        "",
        f"- As of: **{report.get('as_of')}**",
        f"- Verifiable symbol-day rows: **{report.get('verifiable_rows', 0)}**",
        "",
        "## Direction rule",
        "",
        "每个模型使用各自 `direction`（或由 `change_pct` 按 ±0.3% 阈值派生的 up/down/flat）"
        "与实盘日线涨跌幅方向对比；flat 为 |change|≤0.3%。",
        "",
        "## Overall metrics",
        "",
    ]
    models = report.get("models") or {}
    for name in ("kronos", "mc", "blend"):
        block = models.get(name) or {}
        lines.append(
            f"- **{name}**: n={block.get('n', 0)} "
            f"direction_hit_rate={block.get('direction_hit_rate')} "
            f"change_MAE={block.get('change_mae_pct')}% "
            f"cum_change_MAE={block.get('cum_change_mae_pct')}%"
        )
    if report.get("notes"):
        lines.extend(["", "## Notes", ""])
        for note in report["notes"]:
            lines.append(f"- {note}")

    extremes: list[tuple[str, str, float, str]] = []
    for model, block in models.items():
        for code, stat in (block.get("symbols") or {}).items():
            rate = stat.get("direction_hit_rate")
            if rate is not None:
                extremes.append((model, code, float(rate), str(stat.get("name") or code)))
    if extremes:
        extremes.sort(key=lambda x: x[2])
        lines.extend(["", "## Per-symbol extremes (direction hit rate)", ""])
        lines.append(f"- Lowest: {extremes[0]}")
        lines.append(f"- Highest: {extremes[-1]}")

    lines.append("")
    blend_w = dict((report.get("settings_hint") or {}))
    return "\n".join(lines)