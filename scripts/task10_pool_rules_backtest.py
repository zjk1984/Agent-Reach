#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TASK-10 ex-post watchlist pool rules backtest (prod SQLite or JSONL export only)."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator, Optional

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.snapshot_builder import _normalize_code
from agent_reach.daily_run.task10_hist_bars import forward_close_return, load_daily_bars
from agent_reach.daily_run.trade_calendar import is_trading_day, trading_day_on_or_before
from agent_reach.daily_run.watchlist_manager import _sector_for_candidate
from agent_reach.daily_run.watchlist_pool_rules import pool_entry_rejection_reason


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


def export_snapshots_sqlite(sqlite_path: Path, out_path: Path) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out_path.open("w", encoding="utf-8") as fh:
        for snap in iter_portfolio_snapshots_sqlite(sqlite_path):
            fh.write(
                json.dumps({"at": snap.at, "payload": snap.payload}, ensure_ascii=False)
                + "\n"
            )
            n += 1
    return n


def iter_portfolio_snapshots_jsonl(path: Path) -> Iterator[SnapshotRow]:
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        yield SnapshotRow(at=str(row.get("at") or ""), payload=row.get("payload") or {})


def watchlist_codes(payload: dict[str, Any]) -> list[str]:
    codes = []
    for w in payload.get("watchlist") or []:
        c = _normalize_code(str(w.get("code", "")))
        if c:
            codes.append(c)
    return sorted(codes)


def snapshot_trading_date(at: str, settings: dict[str, Any]) -> date:
    text = str(at or "").strip()
    if text:
        try:
            if "T" in text:
                d = datetime.fromisoformat(text.replace("Z", "+00:00")).date()
            else:
                d = date.fromisoformat(text[:10])
            ok, _ = is_trading_day(d, settings=settings)
            if ok:
                return d
            return trading_day_on_or_before(d, settings=settings)
        except ValueError:
            pass
    from agent_reach.daily_run.trade_calendar import today_shanghai

    return today_shanghai()


def enrich_watchlist_row(
    w: dict[str, Any],
    *,
    settings: dict[str, Any],
    bars_by_code: dict[str, list],
    as_of: date,
) -> dict[str, Any]:
    code = _normalize_code(str(w.get("code") or ""))
    out = dict(w)
    cand = {"code": code, "name": w.get("name"), "keywords": w.get("keywords") or []}
    if not out.get("sector"):
        out["sector"] = _sector_for_candidate(cand, settings)
    bars = bars_by_code.get(code) or []
    from agent_reach.daily_run.task10_hist_bars import bar_on_date

    bar = bar_on_date(bars, as_of)
    if bar:
        out["turnover"] = bar.turnover_cny
        out["price"] = bar.close
    return out


def filter_watchlist_new_rules(
    wl: list[dict[str, Any]],
    *,
    pf_holdings: list[dict[str, Any]],
    settings: dict[str, Any],
    bars_by_code: dict[str, list],
    as_of: date,
    rejections: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    held_codes = {
        _normalize_code(str(h.get("code") or ""))
        for h in pf_holdings or []
        if int(h.get("shares") or 0) > 0
    }
    kept: list[dict[str, Any]] = []
    for w in wl:
        enriched = enrich_watchlist_row(
            w, settings=settings, bars_by_code=bars_by_code, as_of=as_of
        )
        code = _normalize_code(str(w.get("code") or ""))
        sector = str(enriched.get("sector") or "")
        reason = pool_entry_rejection_reason(
            pf={"holdings": pf_holdings, "watchlist": kept},
            enriched_row=enriched,
            sector=sector,
            held_codes=held_codes,
            settings=settings,
        )
        if reason:
            rejections.append(
                {
                    "code": code,
                    "name": str(w.get("name", code)),
                    "as_of": as_of.isoformat(),
                    "reason": reason,
                }
            )
            continue
        kept.append(enriched)
    return kept


def run_backtest(
    snapshots: list[SnapshotRow],
    *,
    source: str,
    sqlite_path: Optional[Path],
    jsonl_path: Optional[Path],
    cache_dir: Path,
    settings: dict[str, Any],
    horizon: int = 5,
) -> dict[str, Any]:
    composition_changes = 0
    prev: Optional[list[str]] = None
    codes_union: set[str] = set()
    for snap in snapshots:
        codes = watchlist_codes(snap.payload)
        codes_union.update(codes)
        if prev is not None and codes != prev:
            composition_changes += 1
        prev = codes

    bars_by_code: dict[str, list] = {}
    fetch_errors: dict[str, str] = {}
    for code in sorted(codes_union):
        try:
            bars_by_code[code] = load_daily_bars(
                code, cache_dir=cache_dir, settings=settings
            )
        except Exception as exc:
            fetch_errors[code] = str(exc)[:200]

    if fetch_errors:
        raise RuntimeError(
            f"K 线拉取失败 {len(fetch_errors)} 只: "
            + ", ".join(f"{c}" for c in sorted(fetch_errors)[:8])
        )

    old_returns: list[float] = []
    new_returns: list[float] = []
    pool_rejections: list[dict[str, Any]] = []
    skipped_missing_bar = 0

    for snap in snapshots:
        as_of = snapshot_trading_date(snap.at, settings)
        wl = snap.payload.get("watchlist") or []
        holdings = snap.payload.get("holdings") or []
        new_wl = filter_watchlist_new_rules(
            wl,
            pf_holdings=holdings,
            settings=settings,
            bars_by_code=bars_by_code,
            as_of=as_of,
            rejections=pool_rejections,
        )
        for w in wl:
            code = _normalize_code(str(w.get("code") or ""))
            ret = forward_close_return(
                bars_by_code[code], as_of, horizon_trading_days=horizon
            )
            if ret is None:
                skipped_missing_bar += 1
                continue
            old_returns.append(ret)
        for w in new_wl:
            code = _normalize_code(str(w.get("code") or ""))
            ret = forward_close_return(
                bars_by_code[code], as_of, horizon_trading_days=horizon
            )
            if ret is None:
                continue
            new_returns.append(ret)

    def avg(xs: list[float]) -> float:
        return sum(xs) / len(xs) if xs else 0.0

    return {
        "source": source,
        "sqlite_path": str(sqlite_path) if sqlite_path else None,
        "jsonl_path": str(jsonl_path) if jsonl_path else None,
        "snapshot_count": len(snapshots),
        "composition_changes": composition_changes,
        "unique_codes": len(codes_union),
        "methodology": {
            "return": f"equal-weight mean {horizon}-trading-day close-to-close per watchlist member at each snapshot",
            "rebalance_timing": "each portfolio_snapshots row timestamp → trading_day_on_or_before(at)",
            "turnover_enrichment": "snapshot watchlist rows lack turnover; filter-time enrichment from akshare daily 成交额 (runs/task10_backtest_cache/)",
            "sector_enrichment": "sector_map / sector_pools via _sector_for_candidate when row sector missing",
            "missing_turnover": "liquidity_gate.missing_turnover=reject → row excluded from new-rules pool (no min_size refill in this counterfactual)",
            "survivorship": "codes only from observed snapshots; no delisting adjustment",
            "horizon_trading_days": horizon,
        },
        "headline": {
            "old_pool_mean_fwd": round(avg(old_returns), 6),
            "new_rules_mean_fwd": round(avg(new_returns), 6),
            "delta": round(avg(new_returns) - avg(old_returns), 6),
            "old_n": len(old_returns),
            "new_n": len(new_returns),
            "pool_entry_rejections": len(pool_rejections),
            "skipped_fwd_missing_bar": skipped_missing_bar,
        },
        "liquidity_gate": settings.get("watchlist", {}).get("liquidity_gate"),
        "close_refresh_lag": settings.get("watchlist", {}).get("close_refresh_lag"),
        "hard_cap": settings.get("systemic_risk", {}).get(
            "watchlist_concentration_hard_cap"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="TASK-10 pool rules backtest (real data only)")
    parser.add_argument("--sqlite", type=Path, default=None)
    parser.add_argument("--jsonl", type=Path, default=None)
    parser.add_argument(
        "--export-json",
        type=Path,
        default=None,
        help="Export portfolio_snapshots from --sqlite to JSONL then exit",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=REPO / "runs" / "task10_backtest_cache",
    )
    parser.add_argument("-o", "--output", type=Path, required=False)
    parser.add_argument("--horizon", type=int, default=5)
    args = parser.parse_args()

    if args.export_json:
        if not args.sqlite or not args.sqlite.is_file():
            print("export-json requires existing --sqlite path", file=sys.stderr)
            return 2
        n = export_snapshots_sqlite(args.sqlite, args.export_json)
        print(f"exported {n} snapshots → {args.export_json}")
        return 0 if n > 0 else 2

    settings = load_settings()
    snapshots: list[SnapshotRow] = []
    source = ""
    if args.jsonl and args.jsonl.is_file():
        snapshots = list(iter_portfolio_snapshots_jsonl(args.jsonl))
        source = f"jsonl:{args.jsonl.resolve()}"
    elif args.sqlite and args.sqlite.is_file():
        snapshots = list(iter_portfolio_snapshots_sqlite(args.sqlite))
        source = f"sqlite:{args.sqlite.resolve()}"
    else:
        default_sqlite = Path.home() / ".agent-reach/daily_run/daily_run.db"
        if default_sqlite.is_file():
            snapshots = list(iter_portfolio_snapshots_sqlite(default_sqlite))
            source = f"sqlite:{default_sqlite.resolve()}"
            args.sqlite = default_sqlite

    if not snapshots:
        print(
            "BLOCKER: no portfolio_snapshots rows. Provide prod --sqlite or --jsonl export "
            "(leader: python3 scripts/task10_pool_rules_backtest.py --sqlite ~/.agent-reach/daily_run/daily_run.db "
            "--export-json portfolio_snapshots.jsonl)",
            file=sys.stderr,
        )
        return 2

    report = run_backtest(
        snapshots,
        source=source,
        sqlite_path=args.sqlite,
        jsonl_path=args.jsonl,
        cache_dir=args.cache_dir,
        settings=settings,
        horizon=args.horizon,
    )

    out = args.output or REPO / "docs/task-10-pool-rules-backtest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["headline"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())