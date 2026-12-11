#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Export 8-symbol 90d OHLCV bundle for Kaggle (read-only prod settings)."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

_REPO = Path(__file__).resolve().parents[3]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.kronos_predictor import fetch_ohlcv_history, kronos_cfg, resolve_kronos_trading_days


def _portfolio_codes() -> list[tuple[str, str, str]]:
    pf_path = Path.home() / ".agent-reach" / "daily_run" / "portfolio.json"
    pf = json.loads(pf_path.read_text(encoding="utf-8"))
    out: list[tuple[str, str, str]] = []
    for h in pf.get("holdings") or []:
        out.append((str(h["code"]), str(h.get("name") or h["code"]), "holding"))
    held = {c for c, _, _ in out}
    for w in pf.get("watchlist") or []:
        code = str(w.get("code") or "")
        if code and code not in held:
            out.append((code, str(w.get("name") or code), "watchlist"))
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--predict-days", type=int, default=5)
    args = parser.parse_args()

    settings = load_settings()
    cfg = kronos_cfg(settings)
    lookback = int(cfg.get("lookback_window", 90))
    trading_days = resolve_kronos_trading_days(args.predict_days, settings=settings)

    symbols: dict[str, object] = {}
    for code, name, role in _portfolio_codes():
        df = fetch_ohlcv_history(code, lookback=lookback, settings=settings)
        rows = []
        for _, row in df.iterrows():
            ts = row["timestamps"]
            rows.append(
                {
                    "ts": ts.strftime("%Y-%m-%d"),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row["volume"]),
                    "amount": float(row["amount"]),
                }
            )
        symbols[code] = {
            "name": name,
            "role": role,
            "base_price": float(df["close"].iloc[-1]),
            "ohlcv": rows,
        }

    bundle = {
        "version": 1,
        "exported_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
        "lookback": lookback,
        "inference_sample_count": int(cfg.get("inference_sample_count", 5)),
        "trading_days": [d.isoformat() for d in trading_days],
        "symbols": symbols,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.output} symbols={len(symbols)} bars={lookback}")


if __name__ == "__main__":
    main()