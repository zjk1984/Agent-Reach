#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Benchmark local CPU Kronos-small per-symbol and portfolio-8 sequential timing."""
from __future__ import annotations

import argparse
import json
import sys
import time
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.kronos_predictor import (
    get_kronos_predictor,
    kronos_cfg,
    predict_symbol_paths,
)


def _codes() -> list[str]:
    import json as _json

    pf = _json.loads((Path.home() / ".agent-reach" / "daily_run" / "portfolio.json").read_text())
    codes: list[str] = []
    for h in pf.get("holdings") or []:
        codes.append(str(h["code"]))
    held = set(codes)
    for w in pf.get("watchlist") or []:
        c = str(w.get("code") or "")
        if c and c not in held:
            codes.append(c)
    return codes


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--predict-days", type=int, default=5)
    args = parser.parse_args()

    settings = deepcopy(load_settings())
    k = dict(settings.get("kronos") or {})
    k["daily_cache"] = False
    settings["kronos"] = k
    cfg = kronos_cfg(settings)
    # Unique span avoids accidental cache hits from prior Sunday runs.
    base = date.today() + timedelta(days=120)
    trading_days = [base + timedelta(days=i) for i in range(1, args.predict_days + 1)]

    t0 = time.perf_counter()
    get_kronos_predictor(settings)
    load_s = time.perf_counter() - t0

    per: dict[str, float] = {}
    total_infer = 0.0
    for code in _codes():
        t1 = time.perf_counter()
        predict_symbol_paths(code, trading_days, settings=settings)
        dt = time.perf_counter() - t1
        per[code] = round(dt, 2)
        total_infer += dt

    report = {
        "device": cfg.get("device") or "cpu (auto)",
        "predictor_field": "kronos.predictor_model",
        "inference_sample_count": cfg.get("inference_sample_count", 5),
        "predict_days": args.predict_days,
        "model_load_seconds": round(load_s, 2),
        "per_symbol_seconds": per,
        "portfolio8_sequential_seconds": round(total_infer, 2),
        "note_task08": "Whole Sunday forecast job ~736s manifest duration_ms includes MC/Exa/MSS, not Kronos-only",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()