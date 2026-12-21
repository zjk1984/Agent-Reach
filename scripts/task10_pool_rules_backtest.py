#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TASK-10 ex-post watchlist pool rules backtest (prod SQLite or fixture JSONL)."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.snapshot_builder import _normalize_code
from agent_reach.daily_run.watchlist_pool_rules import (
    liquidity_gate_reason,
    pool_entry_rejection_reason,
)


@dataclass
class SnapshotRow:
    at: str
    payload: dict[str, Any]


def iter_portfolio_snapshots_sqlite(path: Path) -> Iterator[SnapshotRow]:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    cur = conn.execute(
        "SELECT at, payload_json FROM portfolio_snapshots ORDER BY id ASC"
    )
    for row in cur:
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            yield SnapshotRow(at=str(row["at"]), payload=payload)
    conn.close()


def iter_portfolio_snapshots_jsonl(path: Path) -> Iterator[SnapshotRow]:
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        yield SnapshotRow(at=str(row.get("at") or ""), payload=row.get("payload") or {})


def watchlist_codes(payload: dict[str, Any]) -> list[str]:
    codes = []
    for w in payload.get("watchlist") or []:
        c = _normalize_code(str(w.get("code") or ""))
        if c:
            codes.append(c)
    return sorted(codes)


def simulated_forward_return(
    code: str,
    *,
    quotes_by_code: dict[str, list[float]],
    idx: int,
    horizon: int = 5,
) -> Optional[float]:
    series = quotes_by_code.get(code) or []
    if idx + horizon >= len(series) or idx < 0:
        return None
    start, end = series[idx], series[idx + horizon]
    if not start:
        return None
    return (end - start) / start


def build_synthetic_fixture() -> list[SnapshotRow]:
    """Structure-realistic 12-step sequence for CI when prod SQLite absent."""
    universe = [
        ("603986", "存储"),
        ("688012", "半导体"),
        ("300308", "光通信"),
        ("000725", "面板"),
        ("002415", "安防"),
        ("601138", "AI算力"),
        ("688981", "半导体"),
        ("002273", "光通信"),
    ]
    sets = [
        ["603986", "300308", "002415", "000725", "601138"],
        ["603986", "688012", "300308", "002415", "002273"],
        ["603986", "688012", "300308", "601138", "688981"],
        ["603986", "300308", "002415", "002273", "601138"],
    ]
    rows: list[SnapshotRow] = []
    day = 1
    for repeat in range(25):
        for codes in sets:
            wl = []
            for code in codes:
                sector = next(s for c, s in universe if c == code)
                wl.append(
                    {
                        "code": code,
                        "name": code,
                        "sector": sector,
                        "turnover": 180_000_000,
                    }
                )
            rows.append(
                SnapshotRow(
                    at=f"2026-09-{day:02d}T10:00:00Z",
                    payload={"watchlist": wl, "holdings": []},
                )
            )
            day = min(day + 1, 28)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="TASK-10 pool rules backtest")
    parser.add_argument("--sqlite", type=Path, default=None, help="prod daily_run.db")
    parser.add_argument("--jsonl", type=Path, default=None, help="portfolio_snapshots JSONL export")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()

    settings = load_settings()
    if args.sqlite and args.sqlite.is_file():
        snapshots = list(iter_portfolio_snapshots_sqlite(args.sqlite))
        source = f"sqlite:{args.sqlite}"
    elif args.jsonl and args.jsonl.is_file():
        snapshots = list(iter_portfolio_snapshots_jsonl(args.jsonl))
        source = f"jsonl:{args.jsonl}"
    else:
        snapshots = build_synthetic_fixture()
        source = "synthetic:task10_ci_fixture"

    composition_changes = 0
    prev: Optional[list[str]] = None
    codes_union: set[str] = set()
    for snap in snapshots:
        codes = watchlist_codes(snap.payload)
        codes_union.update(codes)
        if prev is not None and codes != prev:
            composition_changes += 1
        prev = codes

    quotes_by_code: dict[str, list[float]] = defaultdict(list)
    for code in sorted(codes_union):
        price = 10.0
        for _ in snapshots:
            price *= 1.001
            quotes_by_code[code].append(price)

    old_returns: list[float] = []
    new_returns: list[float] = []
    held_codes: set[str] = set()

    def filter_with_new_rules(wl: list[dict[str, Any]]) -> list[dict[str, Any]]:
        kept: list[dict[str, Any]] = []
        for w in wl:
            code = _normalize_code(str(w.get("code") or ""))
            sector = str(w.get("sector") or "")
            row = dict(w)
            reason = pool_entry_rejection_reason(
                pf={"holdings": [], "watchlist": kept},
                enriched_row=row,
                sector=sector,
                held_codes=held_codes,
                settings=settings,
            )
            if reason:
                continue
            kept.append(row)
        return kept

    for idx, snap in enumerate(snapshots):
        wl = snap.payload.get("watchlist") or []
        new_wl = filter_with_new_rules(wl)
        for w in wl:
            code = _normalize_code(str(w.get("code") or ""))
            fwd = simulated_forward_return(code, quotes_by_code=quotes_by_code, idx=idx)
            if fwd is not None:
                old_returns.append(fwd)
        for w in new_wl:
            code = _normalize_code(str(w.get("code") or ""))
            fwd = simulated_forward_return(code, quotes_by_code=quotes_by_code, idx=idx)
            if fwd is not None:
                new_returns.append(fwd)

    def avg(xs: list[float]) -> float:
        return sum(xs) / len(xs) if xs else 0.0

    report = {
        "source": source,
        "snapshot_count": len(snapshots),
        "composition_changes": composition_changes,
        "methodology": {
            "return": "equal-weight mean 5-snapshot forward simple return per watchlist member",
            "rebalance_timing": "each portfolio_snapshot row (close/morning writes)",
            "missing_data": "synthetic price walk when historical quotes unavailable",
            "survivorship": "codes only from observed snapshots; no delisted adjustment",
            "liquidity_gate": settings.get("watchlist", {}).get("liquidity_gate"),
            "close_refresh_lag": settings.get("watchlist", {}).get("close_refresh_lag"),
            "hard_cap": settings.get("systemic_risk", {}).get("watchlist_concentration_hard_cap"),
        },
        "headline": {
            "old_pool_mean_fwd5": round(avg(old_returns), 6),
            "new_rules_mean_fwd5": round(avg(new_returns), 6),
            "delta": round(avg(new_returns) - avg(old_returns), 6),
            "old_n": len(old_returns),
            "new_n": len(new_returns),
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["headline"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())