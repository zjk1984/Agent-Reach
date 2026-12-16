#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Historical hold-out backtest: Kronos-small vs MC vs blend (8 portfolio symbols).

Kronos-base: not run locally; report block marks base_missing_reason.
Windowing: `folds` non-overlapping hold-out slices walking back in calendar time
(see kronos_holdout_backtest); default 6 folds × 5 holdout days = 30 scored days/symbol max.
"""
from __future__ import annotations

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any, Optional

_REPO = Path(__file__).resolve().parents[3]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.kronos_predictor import (
    _direction_from_change,
    blend_symbol_days_with_kronos,
    fetch_ohlcv_history,
    kronos_cfg,
    predict_from_ohlcv_frames,
)
from agent_reach.daily_run.week_forecast import _predict_symbol_days


def _portfolio_codes() -> list[tuple[str, str]]:
    pf_path = Path.home() / ".agent-reach" / "daily_run" / "portfolio.json"
    pf = json.loads(pf_path.read_text(encoding="utf-8"))
    out: list[tuple[str, str]] = []
    for h in pf.get("holdings") or []:
        out.append((str(h["code"]), str(h.get("name") or h["code"])))
    held = {c for c, _ in out}
    for w in pf.get("watchlist") or []:
        code = str(w.get("code") or "")
        if code and code not in held:
            out.append((code, str(w.get("name") or code)))
    return out


def _actual_direction(prev_close: float, close: float) -> str:
    if prev_close <= 0:
        return "flat"
    chg = (close - prev_close) / prev_close * 100
    return _direction_from_change(chg)


def _score_predictions(
    model: str,
    predicted: dict[str, Any],
    actual_df: Any,
    *,
    anchor_close: float,
    blend_weight: float = 0.35,
) -> list[dict[str, Any]]:
    """Return per-day rows with direction_hit and change errors."""
    rows: list[dict[str, Any]] = []
    prev = anchor_close
    pred_days = predicted.get("days") or {}

    for _, row in actual_df.iterrows():
        ts = row["timestamps"]
        ds = ts.date().isoformat() if hasattr(ts, "date") else str(ts)[:10]
        actual_close = float(row["close"])
        actual_chg = (actual_close - prev) / prev * 100 if prev else 0.0
        actual_dir = _actual_direction(prev, actual_close)

        if model == "mc":
            pred_chg = float((predicted.get("days") or {}).get(ds, {}).get("expected_change_pct") or 0)
        elif model == "blend":
            pred_chg = float((predicted.get("days") or {}).get(ds, {}).get("expected_change_pct") or 0)
        else:
            pred_chg = float((pred_days.get(ds) or {}).get("change_pct") or 0)

        pred_dir = _direction_from_change(pred_chg)
        rows.append(
            {
                "model": model,
                "date": ds,
                "actual_change_pct": round(actual_chg, 2),
                "predicted_change_pct": round(pred_chg, 2),
                "direction_hit": pred_dir == actual_dir,
                "abs_change_error": round(abs(actual_chg - pred_chg), 2),
            }
        )
        prev = actual_close

    if rows and model in ("kronos_small", "kronos_base", "mc", "blend"):
        actual_cum = (prev - anchor_close) / anchor_close * 100 if anchor_close else 0.0
        if model in ("kronos_small", "kronos_base"):
            pred_cum = float(predicted.get("cum_change_pct") or 0)
        elif model == "mc":
            pred_cum = sum(
                float((predicted.get("days") or {}).get(r["date"], {}).get("expected_change_pct") or 0)
                for r in rows
            )
        else:
            pred_cum = sum(r["predicted_change_pct"] for r in rows)
        rows[-1]["fold_actual_cum_pct"] = round(actual_cum, 2)
        rows[-1]["fold_pred_cum_pct"] = round(pred_cum, 2)
        rows[-1]["fold_cum_abs_error"] = round(abs(actual_cum - pred_cum), 2)
    return rows


def run_symbol_backtest(
    code: str,
    name: str,
    *,
    settings: dict[str, Any],
    folds: int,
    holdout_days: int,
    sample_count: Optional[int],
    blend_weight: float,
) -> dict[str, Any]:
    cfg = kronos_cfg(settings)
    lookback = int(cfg.get("lookback_window", 90))
    pred_window = int(cfg.get("predict_window", 10))
    holdout = min(holdout_days, pred_window)
    total_bars = lookback + holdout * folds

    run_settings = settings
    if sample_count is not None:
        run_settings = deepcopy(settings)
        run_settings["kronos"] = {**cfg, "inference_sample_count": sample_count}

    try:
        df = fetch_ohlcv_history(code, lookback=total_bars, settings=run_settings)
    except Exception as exc:
        return {"code": code, "name": name, "available": False, "error": str(exc)}

    calibration = {"vol_scale": 1.0, "bias_pct": 0}
    all_rows: list[dict[str, Any]] = []
    fold_meta: list[dict[str, Any]] = []

    for fold in range(folds):
        holdout_end = len(df) - fold * holdout
        holdout_start = holdout_end - holdout
        if holdout_start < lookback:
            break
        train = df.iloc[:holdout_start]
        actual = df.iloc[holdout_start:holdout_end]
        use_len = min(len(train), lookback)
        x_df = train.iloc[-use_len:][["open", "high", "low", "close", "volume", "amount"]]
        x_timestamp = train.iloc[-use_len:]["timestamps"]
        anchor = float(train["close"].iloc[-1])
        trading_days = [ts.date() for ts in actual["timestamps"]]

        kronos = predict_from_ohlcv_frames(
            x_df,
            x_timestamp,
            trading_days,
            base_price=anchor,
            settings=run_settings,
            code=code,
        )
        if not kronos or not kronos.get("available"):
            fold_meta.append({"fold": fold + 1, "error": (kronos or {}).get("error", "kronos failed")})
            continue

        prev_chg = 0.0
        if len(train) >= 2:
            prev_chg = (float(train["close"].iloc[-1]) - float(train["close"].iloc[-2])) / float(
                train["close"].iloc[-2]
            ) * 100
        mc_entry = _predict_symbol_days(
            code,
            {"name": name, "price": anchor, "change_pct": prev_chg},
            "holding",
            trading_days,
            calibration,
            run_settings,
        )
        blend_entry = blend_symbol_days_with_kronos(dict(mc_entry), kronos, blend_weight=blend_weight)

        for model, pred in (
            ("kronos_small", kronos),
            ("mc", mc_entry),
            ("blend", blend_entry),
        ):
            scored = _score_predictions(model, pred, actual, anchor_close=anchor, blend_weight=blend_weight)
            for r in scored:
                r["code"] = code
                r["fold"] = fold + 1
            all_rows.extend(scored)
        fold_meta.append(
            {
                "fold": fold + 1,
                "holdout_start": trading_days[0].isoformat(),
                "holdout_end": trading_days[-1].isoformat(),
            }
        )

    return {"code": code, "name": name, "available": bool(all_rows), "rows": all_rows, "folds": fold_meta}


def aggregate(rows: list[dict[str, Any]], model: str) -> dict[str, Any]:
    subset = [r for r in rows if r.get("model") == model]
    if not subset:
        return {"n": 0}
    hits = sum(1 for r in subset if r.get("direction_hit"))
    return {
        "n": len(subset),
        "direction_hit_rate": round(hits / len(subset), 4),
        "change_mae_pct": round(sum(r["abs_change_error"] for r in subset) / len(subset), 2),
        "cum_change_mae_pct": round(
            sum(r.get("fold_cum_abs_error", 0) for r in subset if "fold_cum_abs_error" in r)
            / max(1, sum(1 for r in subset if "fold_cum_abs_error" in r)),
            2,
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--folds", type=int, default=6)
    parser.add_argument("--holdout-days", type=int, default=5)
    parser.add_argument("--sample-count", type=int, default=None, help="override inference_sample_count")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()

    settings = load_settings()
    blend_w = float(kronos_cfg(settings).get("week_forecast_blend_weight", 0.35))
    per_symbol: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []

    for code, name in _portfolio_codes():
        result = run_symbol_backtest(
            code,
            name,
            settings=settings,
            folds=args.folds,
            holdout_days=args.holdout_days,
            sample_count=args.sample_count,
            blend_weight=blend_w,
        )
        per_symbol.append({k: v for k, v in result.items() if k != "rows"})
        all_rows.extend(result.get("rows") or [])

    models = {
        "kronos_small": aggregate(all_rows, "kronos_small"),
        "mc": aggregate(all_rows, "mc"),
        "blend": aggregate(all_rows, "blend"),
        "kronos_base": {
            "n": 0,
            "missing_reason": "Kaggle T4 base inference not executed in this environment",
        },
    }

    report = {
        "method": "walk-back hold-out; actuals from AKShare qfq daily bars",
        "folds": args.folds,
        "holdout_days": args.holdout_days,
        "symbols": len(_portfolio_codes()),
        "blend_weight": blend_w,
        "inference_sample_count": args.sample_count or kronos_cfg(settings).get("inference_sample_count", 5),
        "models": models,
        "per_symbol": per_symbol,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(models, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()