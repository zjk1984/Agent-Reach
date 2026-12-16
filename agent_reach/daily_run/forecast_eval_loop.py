# -*- coding: utf-8
"""Forecast eval loop — pending registration, due-day scoring, tri-model calibration."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.snapshot_builder import _normalize_code
from agent_reach.daily_run.trade_calendar import today_shanghai
from agent_reach.daily_run.week_forecast import (
    forecasts_dir,
    load_active_forecast,
    load_calibration_file,
    save_calibration,
    save_forecast,
)
from agent_reach.daily_run.week_forecast_tracker import (
    ForecastDayReview,
    SymbolEval,
    apply_review_to_forecast,
    optimize_calibration,
)


def eval_loop_cfg(settings: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    raw = dict((settings or {}).get("week_forecast") or {})
    block = dict(raw.get("eval_loop") or {})
    return {
        "enabled": block.get("enabled", False) is True,
        "write_calibration_file": block.get("write_calibration_file", True) is not False,
        "write_error_ledger": block.get("write_error_ledger", True) is not False,
    }


def eval_pending_path() -> Path:
    return forecasts_dir() / "eval_pending.json"


def _direction_from_change(chg: float) -> str:
    if chg > 0.3:
        return "up"
    if chg < -0.3:
        return "down"
    return "flat"


def _load_pending_store() -> dict[str, Any]:
    path = eval_pending_path()
    if not path.exists():
        return {"weeks": {}, "schema": "forecast_eval_pending_v1"}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"weeks": {}, "schema": "forecast_eval_pending_v1"}
    if not isinstance(data, dict):
        return {"weeks": {}, "schema": "forecast_eval_pending_v1"}
    data.setdefault("weeks", {})
    return data


def _save_pending_store(data: dict[str, Any]) -> None:
    path = eval_pending_path()
    forecasts_dir().mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def register_eval_pending_after_save(forecast: dict[str, Any]) -> dict[str, Any]:
    """After forecast persist: queue each trading day for later verification."""
    from agent_reach.daily_run.settings import load_settings

    cfg = eval_loop_cfg(load_settings())
    if not cfg["enabled"]:
        return {"skipped": True, "reason": "eval_loop disabled"}

    ws = str(forecast.get("week_start") or "")[:10]
    if not ws:
        return {"skipped": True, "reason": "missing week_start"}

    store = _load_pending_store()
    weeks = store.setdefault("weeks", {})
    days = {ds: "pending" for ds in (forecast.get("trading_days") or [])}
    weeks[ws] = {
        "week_end": forecast.get("week_end"),
        "trading_days": list(forecast.get("trading_days") or []),
        "days": days,
        "forecast_id": forecast.get("forecast_id"),
    }
    _save_pending_store(store)
    return {"skipped": False, "week_start": ws, "days": len(days)}


def _resolve_blend_weight(code: str, settings: Optional[dict[str, Any]]) -> float:
    try:
        from agent_reach.daily_run.kronos_inference_policy import resolve_symbol_blend_weight

        return float(resolve_symbol_blend_weight(code, settings))
    except Exception:
        raw = dict((settings or {}).get("kronos") or {})
        return float(raw.get("week_forecast_blend_weight", 0.35))


def _mc_change_pct_for_day(
    day_pred: dict[str, Any],
    *,
    code: str,
    settings: Optional[dict[str, Any]],
) -> Optional[float]:
    if day_pred.get("mc_change_pct") is not None:
        return float(day_pred["mc_change_pct"])
    if not day_pred.get("blended"):
        exp = day_pred.get("expected_change_pct")
        return float(exp) if exp is not None else None
    k_chg = day_pred.get("kronos_change_pct")
    blended = day_pred.get("expected_change_pct")
    if k_chg is None or blended is None:
        return None
    w = float(day_pred.get("blend_weight") or _resolve_blend_weight(code, settings))
    if w >= 1.0:
        return None
    return round((float(blended) - w * float(k_chg)) / (1.0 - w), 4)


def _model_row(
    *,
    model: str,
    pred_chg: Optional[float],
    pred_dir: Optional[str],
    actual_chg: float,
    actual_dir: str,
    code: str,
    name: str,
    ds: str,
    cum_pred: Optional[float],
    cum_actual: Optional[float],
) -> Optional[dict[str, Any]]:
    if pred_chg is None:
        return None
    p_dir = pred_dir or _direction_from_change(pred_chg)
    return {
        "date": ds,
        "code": _normalize_code(code),
        "name": name,
        "model": model,
        "pred_change_pct": round(float(pred_chg), 2),
        "actual_change_pct": round(actual_chg, 2),
        "error_pct": round(actual_chg - float(pred_chg), 2),
        "direction_hit": p_dir == actual_dir,
        "pred_direction": p_dir,
        "actual_direction": actual_dir,
        "cum_pred_change_pct": round(cum_pred, 2) if cum_pred is not None else None,
        "cum_actual_change_pct": round(cum_actual, 2) if cum_actual is not None else None,
        "cum_error_pct": round(cum_actual - cum_pred, 2)
        if cum_pred is not None and cum_actual is not None
        else None,
    }


def _cumulative_change(forecast: dict[str, Any], code: str, ds: str, *, field: str) -> Optional[float]:
    cum = 0.0
    found = False
    sym = (forecast.get("symbols") or {}).get(code) or {}
    kblock = (forecast.get("kronos_paths") or {}).get(code) or {}
    w = _resolve_blend_weight(code, None)
    for day in forecast.get("trading_days") or []:
        if day > ds:
            break
        day_pred = (sym.get("days") or {}).get(day) or {}
        if field == "blend":
            val = day_pred.get("expected_change_pct")
        elif field == "mc":
            val = _mc_change_pct_for_day(day_pred, code=code, settings=None)
        elif field == "kronos":
            val = ((kblock.get("days") or {}).get(day) or {}).get("change_pct")
        else:
            val = None
        if val is None:
            continue
        cum += float(val)
        found = True
    return round(cum, 2) if found else None


def _cumulative_actual(forecast: dict[str, Any], code: str, ds: str) -> Optional[float]:
    cum = 0.0
    found = False
    for day in forecast.get("trading_days") or []:
        if day > ds:
            break
        actuals = ((forecast.get("actuals") or {}).get(day) or {}).get("symbols") or {}
        row = actuals.get(code) or actuals.get(_normalize_code(code))
        if not row:
            continue
        chg = row.get("change_pct")
        if chg is None:
            continue
        cum += float(chg)
        found = True
    return round(cum, 2) if found else None


def build_tri_model_eval_rows(
    forecast: dict[str, Any],
    ds: str,
    actuals_by_code: dict[str, float],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Score Kronos / MC / blend for one forecast day."""
    rows: list[dict[str, Any]] = []
    for code, sym in (forecast.get("symbols") or {}).items():
        day_pred = (sym.get("days") or {}).get(ds)
        if not day_pred:
            continue
        actual = actuals_by_code.get(_normalize_code(code))
        if actual is None:
            actual = actuals_by_code.get(code)
        if actual is None:
            continue
        actual_dir = _direction_from_change(float(actual))
        name = str(sym.get("name") or code)
        k_day = ((forecast.get("kronos_paths") or {}).get(code) or {}).get("days", {}).get(ds)

        cum_act = _cumulative_actual(forecast, code, ds)
        if cum_act is None:
            cum_act = float(actual)

        for model, pred_chg, pred_dir in (
            (
                "blend",
                day_pred.get("expected_change_pct"),
                day_pred.get("direction"),
            ),
            (
                "mc",
                _mc_change_pct_for_day(day_pred, code=code, settings=settings),
                None,
            ),
            (
                "kronos",
                (k_day or {}).get("change_pct") if k_day else None,
                (k_day or {}).get("direction") if k_day else None,
            ),
        ):
            cum_pred = _cumulative_change(forecast, code, ds, field=model)
            row = _model_row(
                model=model,
                pred_chg=float(pred_chg) if pred_chg is not None else None,
                pred_dir=str(pred_dir) if pred_dir else None,
                actual_chg=float(actual),
                actual_dir=actual_dir,
                code=code,
                name=name,
                ds=ds,
                cum_pred=cum_pred,
                cum_actual=cum_act,
            )
            if row:
                rows.append(row)
    return rows


def aggregate_model_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Overall direction hit rate and MAE (daily + cumulative) per model."""
    by_model: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_model.setdefault(str(row.get("model")), []).append(row)

    out: dict[str, Any] = {}
    for model, items in by_model.items():
        dir_hits = sum(1 for r in items if r.get("direction_hit"))
        abs_err = [abs(float(r["error_pct"])) for r in items if r.get("error_pct") is not None]
        cum_err = [
            abs(float(r["cum_error_pct"]))
            for r in items
            if r.get("cum_error_pct") is not None
        ]
        by_code: dict[str, dict[str, Any]] = {}
        for r in items:
            code = str(r.get("code") or "")
            stat = by_code.setdefault(
                code,
                {"name": r.get("name"), "n": 0, "dir_hits": 0, "abs_err": [], "cum_abs_err": []},
            )
            stat["n"] += 1
            if r.get("direction_hit"):
                stat["dir_hits"] += 1
            if r.get("error_pct") is not None:
                stat["abs_err"].append(abs(float(r["error_pct"])))
            if r.get("cum_error_pct") is not None:
                stat["cum_abs_err"].append(abs(float(r["cum_error_pct"])))
        symbols = {
            code: {
                "name": s["name"],
                "direction_hit_rate": round(s["dir_hits"] / s["n"], 3) if s["n"] else None,
                "change_mae_pct": round(sum(s["abs_err"]) / len(s["abs_err"]), 2) if s["abs_err"] else None,
                "cum_change_mae_pct": round(sum(s["cum_abs_err"]) / len(s["cum_abs_err"]), 2)
                if s["cum_abs_err"]
                else None,
            }
            for code, s in by_code.items()
        }
        out[model] = {
            "n": len(items),
            "direction_hit_rate": round(dir_hits / len(items), 3) if items else None,
            "change_mae_pct": round(sum(abs_err) / len(abs_err), 2) if abs_err else None,
            "cum_change_mae_pct": round(sum(cum_err) / len(cum_err), 2) if cum_err else None,
            "direction_rule": "pred_dir vs actual_dir; flat if |change|<=0.3%",
            "symbols": symbols,
        }
    return out


def _merge_calibration_model_eval(
    calibration: dict[str, Any],
    metrics: dict[str, Any],
    *,
    as_of: str,
) -> dict[str, Any]:
    cal = dict(calibration)
    block = dict(cal.get("forecast_model_eval") or {})
    block["updated_at"] = as_of
    block["models"] = metrics
    history = list(block.get("history") or [])
    history.append({"at": as_of, "models": metrics})
    block["history"] = history[-52:]
    cal["forecast_model_eval"] = block
    return cal


def _actual_change_from_history(code: str, ds: str, *, settings: Optional[dict[str, Any]]) -> Optional[float]:
    try:
        from agent_reach.daily_run.kronos_predictor import fetch_ohlcv_history
    except ImportError:
        return None
    try:
        target = date.fromisoformat(ds)
    except ValueError:
        return None
    df = fetch_ohlcv_history(code, lookback=30, settings=settings)
    if df is None or df.empty:
        return None
    prev_close: Optional[float] = None
    for _, row in df.iterrows():
        ts = row["timestamps"]
        d = ts.date() if hasattr(ts, "date") else date.fromisoformat(str(ts)[:10])
        close = float(row["close"])
        if d < target:
            prev_close = close
            continue
        if d == target and prev_close and prev_close > 0:
            return round((close - prev_close) / prev_close * 100, 2)
        if d > target:
            break
    return None


def _process_overdue_days(
    forecast: dict[str, Any],
    *,
    as_of: date,
    settings: Optional[dict[str, Any]],
    loop_cfg: dict[str, Any],
) -> dict[str, Any]:
    ws = str(forecast.get("week_start") or "")[:10]
    tri_all: list[dict[str, Any]] = []
    processed: list[str] = []
    data = dict(forecast)

    for ds in forecast.get("trading_days") or []:
        if ds >= as_of.isoformat():
            continue
        if (data.get("actuals") or {}).get(ds):
            continue
        actuals_by_code: dict[str, float] = {}
        for code in (forecast.get("symbols") or {}):
            chg = _actual_change_from_history(code, ds, settings=settings)
            if chg is not None:
                actuals_by_code[_normalize_code(code)] = chg
        if not actuals_by_code:
            continue
        tri_rows = build_tri_model_eval_rows(data, ds, actuals_by_code, settings=settings)
        tri_all.extend(tri_rows)

        evals = []
        hits = 0
        for code, sym in (data.get("symbols") or {}).items():
            day_pred = (sym.get("days") or {}).get(ds) or {}
            actual = actuals_by_code.get(_normalize_code(code))
            if actual is None:
                continue
            exp = day_pred.get("expected_change_pct")
            error = float(actual) - float(exp) if exp is not None else None
            pred_dir = str(day_pred.get("direction") or "flat")
            act_dir = _direction_from_change(float(actual))
            hit = pred_dir == act_dir
            if hit:
                hits += 1
            evals.append(
                SymbolEval(
                    code=code,
                    name=str(sym.get("name") or code),
                    role=str(sym.get("role") or ""),
                    predicted_direction=pred_dir,
                    predicted_range=[float(x) for x in (day_pred.get("change_pct_range") or [0, 0])],
                    actual_change_pct=float(actual),
                    hit=hit,
                    error_pct=round(error, 2) if error is not None else None,
                )
            )
        review = ForecastDayReview(
            date=ds,
            symbol_evals=evals,
            symbol_hits=hits,
            symbol_total=len(evals),
            accuracy=round(hits / len(evals), 3) if evals else 0.0,
            calibration_before=load_calibration_file(),
        )
        cal = optimize_calibration(review, review.calibration_before, settings)
        if loop_cfg["write_calibration_file"]:
            save_calibration(_merge_calibration_model_eval(cal, aggregate_model_metrics(tri_rows), as_of=ds))
        data = apply_review_to_forecast(data, review)
        processed.append(ds)

        if loop_cfg["write_error_ledger"]:
            try:
                from agent_reach.daily_run.kronos_calibration import append_kronos_error_ledger

                append_kronos_error_ledger(review, data, settings=settings)
            except Exception:
                pass

    if processed:
        save_forecast(data)
        store = _load_pending_store()
        week_entry = (store.get("weeks") or {}).get(ws) or {}
        days_map = dict(week_entry.get("days") or {})
        for ds in processed:
            days_map[ds] = "scored"
        if ws:
            store.setdefault("weeks", {})[ws] = {**week_entry, "days": days_map}
            _save_pending_store(store)

    return {"week_start": ws, "processed": processed, "tri_rows": tri_all}


def run_eval_loop_at_close(
    snapshot: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
    trading_date: Optional[date] = None,
    mss_actual: Optional[float] = None,
) -> dict[str, Any]:
    """Close hook: catch-up overdue days + tri-model metrics; does not replace close_review."""
    loop_cfg = eval_loop_cfg(settings)
    if not loop_cfg["enabled"]:
        return {"skipped": True, "reason": "eval_loop disabled"}

    as_of = trading_date or today_shanghai()
    tri_rows: list[dict[str, Any]] = []
    overdue_reports: list[dict[str, Any]] = []

    root = forecasts_dir()
    if root.exists():
        for path in sorted(root.glob("20*.json")):
            if path.name in {"calibration.json", "tracking.json"}:
                continue
            try:
                fc = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            register_eval_pending_after_save(fc)
            rep = _process_overdue_days(fc, as_of=as_of, settings=settings, loop_cfg=loop_cfg)
            if rep.get("processed"):
                overdue_reports.append(rep)
                tri_rows.extend(rep.get("tri_rows") or [])

    active = load_active_forecast(as_of)
    today_scored = False
    ds_today = as_of.isoformat()
    if active and (active.get("actuals") or {}).get(ds_today):
        actuals_day = ((active.get("actuals") or {}).get(ds_today) or {}).get("symbols") or {}
        actuals_by_code: dict[str, float] = {}
        for code, row in actuals_day.items():
            chg = row.get("change_pct")
            if chg is not None:
                actuals_by_code[_normalize_code(code)] = float(chg)
        day_rows = build_tri_model_eval_rows(active, ds_today, actuals_by_code, settings=settings)
        if day_rows:
            tri_rows.extend(day_rows)
            today_scored = True
            if loop_cfg["write_calibration_file"]:
                cal = load_calibration_file()
                save_calibration(
                    _merge_calibration_model_eval(
                        cal,
                        aggregate_model_metrics(tri_rows),
                        as_of=ds_today,
                    )
                )
    metrics = aggregate_model_metrics(tri_rows) if tri_rows else {}
    return {
        "skipped": False,
        "as_of": as_of.isoformat(),
        "overdue": overdue_reports,
        "today_tri_model": today_scored,
        "tri_model_metrics": metrics,
    }