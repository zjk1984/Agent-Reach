#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cloud / local harness: Kronos-base hold-out backtest (8 symbols, 6×5 symbol-days).

Reuses scoring from run_portfolio_tri_model_backtest; does not touch prod forecast paths.
Fixed small/MC/blend baselines are recorded for TASK-11 comparison (ubuntu small run).
"""
from __future__ import annotations

import argparse
import json
import platform
import resource
import sys
import time
from copy import deepcopy
from pathlib import Path
from typing import Any, Optional

_REPO = Path(__file__).resolve().parents[2]
_SCRIPTS = Path(__file__).resolve().parent / "scripts"
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from run_portfolio_tri_model_backtest import (  # noqa: E402
    _portfolio_codes,
    _score_predictions,
    aggregate,
    run_symbol_backtest,
)
from agent_reach.daily_run.kronos_predictor import (  # noqa: E402
    _PREDICTOR_CACHE,
    fetch_ohlcv_history,
    get_kronos_predictor,
    kronos_cfg,
    predict_from_ohlcv_frames,
)
from agent_reach.daily_run.settings import load_settings  # noqa: E402

# TASK-11 ubuntu reference (do not re-run small on cloud unless --verify-small)
FIXED_BASELINES = {
    "kronos_small": {
        "n": 240,
        "direction_hit_rate": 0.425,
        "change_mae_pct": 3.9,
        "cum_change_mae_pct": 7.38,
        "source": "experiments/kaggle/reports/tri_model_backtest.json (ubuntu TASK-11)",
    },
    "mc": {
        "n": 240,
        "direction_hit_rate": 0.3625,
        "change_mae_pct": 3.87,
        "cum_change_mae_pct": 9.92,
    },
    "blend": {
        "n": 240,
        "direction_hit_rate": 0.3583,
        "change_mae_pct": 3.74,
        "cum_change_mae_pct": 8.3,
    },
}

SMALL_TIMING_REF = {
    "portfolio8_sequential_seconds": 260.2,
    "source": "experiments/kaggle/reports/small_timing.json (ubuntu)",
}


def _base_settings(settings: dict[str, Any], *, predictor_model: str) -> dict[str, Any]:
    out = deepcopy(settings)
    cfg = kronos_cfg(settings)
    repo = Path.home() / ".agent-reach" / "vendor" / "FaceCat-Kronos"
    out["kronos"] = {
        **cfg,
        "enabled": True,
        "device": "cpu",
        "predictor_model": predictor_model,
        "tokenizer_model": str(cfg.get("tokenizer_model", "NeoQuasar/Kronos-Tokenizer-base")),
        "repo_path": str(repo),
        "inference_sample_count": 5,
        "inference_T": 0.6,
        "inference_top_p": 0.9,
        "daily_cache": False,
    }
    return out


def run_symbol_base_backtest(
    code: str,
    name: str,
    *,
    settings: dict[str, Any],
    folds: int,
    holdout_days: int,
    predictor_model: str,
    timing_out: Optional[dict[str, float]] = None,
) -> dict[str, Any]:
    base_settings = _base_settings(settings, predictor_model=predictor_model)
    cfg = kronos_cfg(base_settings)
    lookback = int(cfg.get("lookback_window", 90))
    pred_window = int(cfg.get("predict_window", 10))
    holdout = min(holdout_days, pred_window)
    total_bars = lookback + holdout * folds

    try:
        df = fetch_ohlcv_history(code, lookback=total_bars, settings=base_settings)
    except Exception as exc:
        return {"code": code, "name": name, "available": False, "error": str(exc)}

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

        t0 = time.time()
        kronos = predict_from_ohlcv_frames(
            x_df,
            x_timestamp,
            trading_days,
            base_price=anchor,
            settings=base_settings,
            code=code,
        )
        elapsed = time.time() - t0
        if timing_out is not None:
            timing_out.setdefault("per_fold_seconds", []).append(elapsed)

        if not kronos or not kronos.get("available"):
            fold_meta.append({"fold": fold + 1, "error": (kronos or {}).get("error", "kronos base failed")})
            continue

        scored = _score_predictions("kronos_base", kronos, actual, anchor_close=anchor)
        for r in scored:
            r["code"] = code
            r["fold"] = fold + 1
        all_rows.extend(scored)
        fold_meta.append(
            {
                "fold": fold + 1,
                "holdout_start": trading_days[0].isoformat(),
                "holdout_end": trading_days[-1].isoformat(),
                "inference_seconds": round(elapsed, 2),
            }
        )

    return {"code": code, "name": name, "available": bool(all_rows), "rows": all_rows, "folds": fold_meta}


def _hardware_snapshot() -> dict[str, Any]:
    import os

    try:
        with open("/proc/cpuinfo") as f:
            model = next(
                (line.split(":", 1)[1].strip() for line in f if "model name" in line),
                platform.processor() or "unknown",
            )
    except OSError:
        model = platform.processor() or "unknown"
    mem_kb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") if hasattr(os, "sysconf") else 0
    import shutil

    disk = shutil.disk_usage("/")
    return {
        "hostname": platform.node(),
        "cpu_model": model,
        "vcpu": os.cpu_count(),
        "ram_gib": round(mem_kb / (1024**3), 1) if mem_kb else None,
        "disk_root_avail_gib": round(disk.free / (1024**3), 1),
        "nvidia_smi": False,
        "device": "cpu",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Kronos-base cloud backtest harness")
    parser.add_argument("--folds", type=int, default=6)
    parser.add_argument("--holdout-days", type=int, default=5)
    parser.add_argument(
        "--predictor-model",
        default="NeoQuasar/Kronos-base",
        help="HF id or local snapshot path",
    )
    parser.add_argument("--max-folds", type=int, default=None, help="cap folds (OOM/slow fallback)")
    parser.add_argument("--verify-small", action="store_true", help="re-run small on this host")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()

    folds = args.folds if args.max_folds is None else min(args.folds, args.max_folds)
    settings = load_settings()
    _PREDICTOR_CACHE.clear()
    load_t0 = time.time()
    base_settings = _base_settings(settings, predictor_model=args.predictor_model)
    get_kronos_predictor(base_settings)
    model_load_seconds = round(time.time() - load_t0, 2)

    per_symbol: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    per_symbol_seconds: dict[str, float] = {}

    for code, name in _portfolio_codes():
        sym_t0 = time.time()
        fold_times: dict[str, Any] = {}
        result = run_symbol_base_backtest(
            code,
            name,
            settings=settings,
            folds=folds,
            holdout_days=args.holdout_days,
            predictor_model=args.predictor_model,
            timing_out=fold_times,
        )
        per_symbol_seconds[code] = round(time.time() - sym_t0, 2)
        per_symbol.append({k: v for k, v in result.items() if k != "rows"})
        all_rows.extend(result.get("rows") or [])

    base_agg = aggregate(all_rows, "kronos_base")
    base_agg["predictor_model"] = args.predictor_model
    if folds < args.folds:
        base_agg["extrapolation"] = {
            "requested_folds": args.folds,
            "ran_folds": folds,
            "note": "partial run; scale n proportionally if needed",
        }

    portfolio8_sequential = round(sum(per_symbol_seconds.values()), 2)
    timing = {
        "model_load_seconds": model_load_seconds,
        "per_symbol_seconds": per_symbol_seconds,
        "portfolio8_sequential_seconds": portfolio8_sequential,
        "small_reference_seconds": SMALL_TIMING_REF["portfolio8_sequential_seconds"],
        "ratio_vs_small": round(portfolio8_sequential / SMALL_TIMING_REF["portfolio8_sequential_seconds"], 3)
        if SMALL_TIMING_REF["portfolio8_sequential_seconds"]
        else None,
        "inference_sample_count": 5,
        "inference_T": 0.6,
        "inference_top_p": 0.9,
    }

    models: dict[str, Any] = dict(FIXED_BASELINES)
    models["kronos_base"] = base_agg

    if args.verify_small:
        _PREDICTOR_CACHE.clear()
        blend_w = float(kronos_cfg(settings).get("week_forecast_blend_weight", 0.35))
        small_rows: list[dict[str, Any]] = []
        for code, name in _portfolio_codes():
            r = run_symbol_backtest(
                code,
                name,
                settings=settings,
                folds=folds,
                holdout_days=args.holdout_days,
                sample_count=5,
                blend_weight=blend_w,
            )
            small_rows.extend(r.get("rows") or [])
        for key in ("kronos_small", "mc", "blend"):
            models[key] = aggregate(small_rows, key)

    peak_rss_mib = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)

    report = {
        "method": "walk-back hold-out; actuals from AKShare qfq daily bars",
        "environment": "cursor_cloud",
        "hardware": _hardware_snapshot(),
        "folds": folds,
        "holdout_days": args.holdout_days,
        "symbols": len(_portfolio_codes()),
        "models": models,
        "timing": timing,
        "peak_rss_mib": peak_rss_mib,
        "per_symbol": per_symbol,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"kronos_base": base_agg, "timing": timing}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()