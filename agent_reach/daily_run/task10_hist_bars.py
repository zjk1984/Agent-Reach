# -*- coding: utf-8
"""Daily OHLCV + turnover (成交额 CNY) for TASK-10 backtest with on-disk cache."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.akshare_adapter import AKShareError, normalize_symbol


def default_cache_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "runs" / "task10_backtest_cache"


@dataclass(frozen=True)
class DailyBar:
    trade_date: date
    close: float
    turnover_cny: float


def _bar_from_row(date_str: str, close: Any, amount: Any) -> Optional[DailyBar]:
    try:
        d = date.fromisoformat(str(date_str)[:10])
        c = float(close)
        amt = float(amount)
    except (TypeError, ValueError):
        return None
    if c <= 0 or amt < 0:
        return None
    return DailyBar(trade_date=d, close=c, turnover_cny=amt)


def _fetch_hist_df(code: str, *, settings: Optional[dict[str, Any]] = None):
    from agent_reach.daily_run.akshare_adapter import _import_akshare

    ak_cfg = dict((settings or {}).get("akshare") or {})
    adj = str(ak_cfg.get("adjust", "qfq"))
    symbol, _market = normalize_symbol(code)
    ak = _import_akshare()
    try:
        return ak.stock_zh_a_hist(symbol=symbol, period="daily", adjust=adj)
    except Exception:
        market = "sh" if symbol.startswith(("5", "6", "9")) else "sz"
        return ak.stock_zh_a_hist_tx(symbol=f"{market}{symbol}", adjust=adj)


def load_daily_bars(
    code: str,
    *,
    cache_dir: Optional[Path] = None,
    settings: Optional[dict[str, Any]] = None,
    refresh: bool = False,
) -> list[DailyBar]:
    """Return ascending daily bars; cache JSON at runs/task10_backtest_cache/{code}.json."""
    symbol, _ = normalize_symbol(code)
    cache_dir = cache_dir or default_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"{symbol}.json"
    if cache_path.is_file() and not refresh:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        bars = [
            DailyBar(
                trade_date=date.fromisoformat(str(r["trade_date"])[:10]),
                close=float(r["close"]),
                turnover_cny=float(r["turnover_cny"]),
            )
            for r in raw
            if r.get("trade_date")
        ]
        if bars:
            return sorted(bars, key=lambda b: b.trade_date)

    hist = _fetch_hist_df(code, settings=settings)
    if hist is None or len(hist) < 5:
        raise AKShareError(f"历史 K 线不足：{symbol}")

    if "日期" in hist.columns:
        date_col, close_col, amt_col = "日期", "收盘", "成交额"
    else:
        date_col, close_col, amt_col = "date", "close", "amount"

    bars: list[DailyBar] = []
    for _, row in hist.iterrows():
        b = _bar_from_row(row.get(date_col), row.get(close_col), row.get(amt_col))
        if b:
            bars.append(b)
    bars.sort(key=lambda b: b.trade_date)
    if not bars:
        raise AKShareError(f"无法解析 K 线：{symbol}")

    cache_path.write_text(
        json.dumps(
            [
                {
                    "trade_date": b.trade_date.isoformat(),
                    "close": b.close,
                    "turnover_cny": b.turnover_cny,
                }
                for b in bars
            ],
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return bars


def bar_on_date(bars: list[DailyBar], d: date) -> Optional[DailyBar]:
    for b in reversed(bars):
        if b.trade_date <= d:
            if b.trade_date == d:
                return b
            break
    by_date = {b.trade_date: b for b in bars}
    return by_date.get(d)


def forward_close_return(
    bars: list[DailyBar],
    start: date,
    *,
    horizon_trading_days: int = 5,
) -> Optional[float]:
    """Close-to-close return over N trading sessions after start (inclusive close at start)."""
    dates = [b.trade_date for b in bars]
    if start not in dates:
        idx = max((i for i, td in enumerate(dates) if td <= start), default=-1)
        if idx < 0:
            return None
        start = dates[idx]
    try:
        i0 = dates.index(start)
    except ValueError:
        return None
    i1 = i0 + horizon_trading_days
    if i1 >= len(bars):
        return None
    c0 = bars[i0].close
    c1 = bars[i1].close
    if c0 <= 0:
        return None
    return (c1 - c0) / c0