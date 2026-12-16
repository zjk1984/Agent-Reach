# -*- coding: utf-8 -*-
"""
Kaggle Notebook entry: load NeoQuasar/Kronos-base on GPU, emit predictions.json.

缺口：需在 Kaggle T4 环境实跑；本文件为 leader 补跑模板。
不写入任何 API token；模型从公开 Hub 名加载（Kaggle 出站网络）。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

BUNDLE_PATH = Path(os.environ.get("BUNDLE_PATH", "/kaggle/input/ohlcv/ohlcv_bundle.json"))
OUT_PATH = Path(os.environ.get("OUT_PATH", "/kaggle/working/predictions.json"))
FACECAT = Path(os.environ.get("FACECAT_KRONOS_PATH", "/kaggle/working/FaceCat-Kronos"))
TOKENIZER_ID = os.environ.get("KRONOS_TOKENIZER", "NeoQuasar/Kronos-Tokenizer-base")
MODEL_ID = os.environ.get("KRONOS_PREDICTOR", "NeoQuasar/Kronos-base")

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")

DIRECTION_THRESH = 0.3


def _direction_from_change(chg: float) -> str:
    if chg > DIRECTION_THRESH:
        return "up"
    if chg < -DIRECTION_THRESH:
        return "down"
    return "flat"


def _import_predictor(repo: Path):
    root = str(repo.resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    from model import Kronos, KronosPredictor, KronosTokenizer  # type: ignore

    return Kronos, KronosTokenizer, KronosPredictor


def predict_one(
    predictor: Any,
    *,
    ohlcv: list[dict[str, Any]],
    trading_days: list[date],
    base_price: float,
    code: str,
    sample_count: int = 5,
    T: float = 0.6,
    top_p: float = 0.9,
) -> dict[str, Any]:
    df = pd.DataFrame(ohlcv)
    df["timestamps"] = pd.to_datetime(df["ts"])
    x_df = df[["open", "high", "low", "close", "volume", "amount"]]
    x_timestamp = df["timestamps"]
    y_timestamp = pd.Series(
        [datetime(d.year, d.month, d.day, 15, 0, 0) for d in trading_days],
        dtype="datetime64[ns]",
    )
    pred_len = len(trading_days)
    pred_df = predictor.predict(
        df=x_df,
        x_timestamp=x_timestamp,
        y_timestamp=y_timestamp,
        pred_len=pred_len,
        T=T,
        top_p=top_p,
        top_k=0,
        sample_count=sample_count,
        verbose=False,
    )
    anchor = float(base_price or x_df["close"].iloc[-1])
    days: dict[str, Any] = {}
    closes = pred_df["close"].astype(float).tolist()
    prev = anchor
    changes: list[float] = []
    for i, day in enumerate(trading_days):
        close_px = float(closes[i])
        chg_pct = (close_px - prev) / prev * 100 if prev else 0.0
        changes.append(chg_pct)
        payload: dict[str, Any] = {
            "close": round(close_px, 3),
            "change_pct": round(chg_pct, 2),
            "direction": _direction_from_change(chg_pct),
        }
        for col in ("open", "high", "low", "volume", "amount"):
            if col in pred_df.columns:
                val = float(pred_df[col].iloc[i])
                payload[col] = round(val, 3 if col not in {"volume", "amount"} else 0)
        days[day.isoformat()] = payload
        prev = close_px
    cum = (closes[-1] - anchor) / anchor * 100 if anchor else 0.0
    lo = min(changes) if changes else 0.0
    hi = max(changes) if changes else 0.0
    return {
        "available": True,
        "backend": MODEL_ID,
        "code": code,
        "lookback_used": len(x_df),
        "predict_window": pred_len,
        "direction_nd": _direction_from_change(cum),
        "cum_change_pct": round(cum, 2),
        "confidence_band": [round(lo, 2), round(hi, 2)],
        "band_kind": "daily_change",
        "sample_count": sample_count,
        "days": days,
    }


def main() -> None:
    import torch

    torch.set_num_threads(1)
    bundle = json.loads(BUNDLE_PATH.read_text(encoding="utf-8"))
    trading_days = [date.fromisoformat(d) for d in bundle["trading_days"]]
    Kronos, KronosTokenizer, KronosPredictor = _import_predictor(FACECAT)
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    tokenizer = KronosTokenizer.from_pretrained(TOKENIZER_ID)
    model = Kronos.from_pretrained(MODEL_ID)
    predictor = KronosPredictor(model, tokenizer, device=device, max_context=512, clip=5.0)

    out: dict[str, Any] = {}
    for code, sym in (bundle.get("symbols") or {}).items():
        try:
            out[code] = predict_one(
                predictor,
                ohlcv=sym["ohlcv"],
                trading_days=trading_days,
                base_price=float(sym.get("base_price") or 0),
                code=code,
                sample_count=int(bundle.get("inference_sample_count") or 5),
            )
        except Exception as exc:  # noqa: BLE001 — kernel must emit per-symbol errors
            out[code] = {"available": False, "code": code, "error": str(exc)}

    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT_PATH} ({sum(1 for v in out.values() if v.get('available'))}/{len(out)} ok)")


if __name__ == "__main__":
    main()