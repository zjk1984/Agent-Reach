# -*- coding: utf-8
"""Weekly trading summary — PnL, holdings, watchlist, hot sectors, sector analysis."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.portfolio_manager import default_ledger_path
from agent_reach.daily_run.portfolio_manager import dedupe_trade_ledger_entries
from agent_reach.daily_run.run_manifest import runs_dir
from agent_reach.daily_run.snapshot_builder import _normalize_code
from agent_reach.daily_run.symbols import build_enriched_symbols
from agent_reach.daily_run.trade_calendar import today_shanghai


@dataclass
class WeeklyReport:
    week_start: date
    week_end: date
    start_total: Optional[float]
    end_total: Optional[float]
    weekly_pnl: Optional[float]
    weekly_pnl_pct: Optional[float]
    realized_pnl: float
    trade_cash_flow: float = 0.0
    start_cash: Optional[float] = None
    end_cash: Optional[float] = None
    start_stock_mv: Optional[float] = None
    end_stock_mv: Optional[float] = None
    stock_pnl: Optional[float] = None
    cash_pnl: Optional[float] = None
    pnl_attribution: dict[str, Any] = field(default_factory=dict)
    trade_pnl_detail: dict[str, Any] = field(default_factory=dict)
    holdings: list[dict[str, Any]] = field(default_factory=list)
    watchlist: list[dict[str, Any]] = field(default_factory=list)
    hot_sectors: list[dict[str, Any]] = field(default_factory=list)
    sector_groups: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    trades: list[dict[str, Any]] = field(default_factory=list)
    mss_summary: list[dict[str, Any]] = field(default_factory=list)
    experience_snippets: list[str] = field(default_factory=list)
    sector_research: list[dict[str, Any]] = field(default_factory=list)
    skill_learning: list[dict[str, Any]] = field(default_factory=list)
    skill_research: list[dict[str, Any]] = field(default_factory=list)
    process_improvements: list[dict[str, Any]] = field(default_factory=list)
    watchlist_candidates_update: dict[str, Any] = field(default_factory=dict)
    hot_topic_diff: dict[str, Any] = field(default_factory=dict)
    market_review_weekly: dict[str, Any] = field(default_factory=dict)
    llm_narrative: dict[str, Any] = field(default_factory=dict)
    decision_reflection: dict[str, Any] = field(default_factory=dict)
    invest_debate_narrative: dict[str, Any] = field(default_factory=dict)
    thesis_evolution: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    cash: Optional[float] = None
    cash_ratio: Optional[float] = None
    daily_totals: list[dict[str, Any]] = field(default_factory=list)
    sell_rules_whatif: Optional[dict[str, Any]] = None
    buy_rules_whatif: Optional[dict[str, Any]] = None
    intraday_friction_whatif: Optional[dict[str, Any]] = None
    intraday_sell_whatif: Optional[dict[str, Any]] = None
    forecast_calibrate_whatif: Optional[dict[str, Any]] = None
    optimizer_whatif: Optional[dict[str, Any]] = None
    kronos_whatif: Optional[dict[str, Any]] = None
    macro_signals: dict[str, Any] = field(default_factory=dict)
    watchlist_intel: dict[str, Any] = field(default_factory=dict)
    weekly_metrics: dict[str, Any] = field(default_factory=dict)
    risk_metrics: dict[str, Any] = field(default_factory=dict)
    trade_log: list[dict[str, Any]] = field(default_factory=list)
    trade_reconciliation: dict[str, Any] = field(default_factory=dict)
    sector_snapshot: dict[str, Any] = field(default_factory=dict)
    holdings_as_of: str = ""
    key_events: list[dict[str, Any]] = field(default_factory=list)
    macro_brief: list[dict[str, Any]] = field(default_factory=list)
    prediction_verification: dict[str, Any] = field(default_factory=dict)
    trade_log_display: list[dict[str, Any]] = field(default_factory=list)
    performance_overview: dict[str, Any] = field(default_factory=dict)
    holdings_contribution: list[dict[str, Any]] = field(default_factory=list)
    position_change: dict[str, Any] = field(default_factory=dict)
    strategy_validation: dict[str, Any] = field(default_factory=dict)
    next_week_outlook: dict[str, Any] = field(default_factory=dict)
    outlook_backtrack: dict[str, Any] = field(default_factory=dict)
    close_loop_meta: dict[str, Any] = field(default_factory=dict)
    four_week_trends: dict[str, Any] = field(default_factory=dict)
    brinson_attribution: dict[str, Any] = field(default_factory=dict)
    strategy_health: dict[str, Any] = field(default_factory=dict)
    pending_issues: dict[str, Any] = field(default_factory=dict)
    overlay_stats: dict[str, Any] = field(default_factory=dict)
    watchlist_excess_digest: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "week_start": self.week_start.isoformat(),
            "week_end": self.week_end.isoformat(),
            "start_total": self.start_total,
            "end_total": self.end_total,
            "weekly_pnl": self.weekly_pnl,
            "weekly_pnl_pct": self.weekly_pnl_pct,
            "realized_pnl": self.realized_pnl,
            "trade_cash_flow": self.trade_cash_flow,
            "start_cash": self.start_cash,
            "end_cash": self.end_cash,
            "start_stock_mv": self.start_stock_mv,
            "end_stock_mv": self.end_stock_mv,
            "stock_pnl": self.stock_pnl,
            "cash_pnl": self.cash_pnl,
            "pnl_attribution": self.pnl_attribution,
            "trade_pnl_detail": self.trade_pnl_detail,
            "holdings": self.holdings,
            "watchlist": self.watchlist,
            "hot_sectors": self.hot_sectors,
            "sector_groups": self.sector_groups,
            "trades": self.trades,
            "mss_summary": self.mss_summary,
            "experience_snippets": self.experience_snippets,
            "sector_research": self.sector_research,
            "skill_learning": self.skill_learning,
            "skill_research": self.skill_research,
            "process_improvements": self.process_improvements,
            "watchlist_candidates_update": self.watchlist_candidates_update,
            "hot_topic_diff": self.hot_topic_diff,
            "market_review_weekly": self.market_review_weekly,
            "llm_narrative": self.llm_narrative,
            "decision_reflection": self.decision_reflection,
            "invest_debate_narrative": self.invest_debate_narrative,
            "thesis_evolution": self.thesis_evolution,
            "notes": self.notes,
            "cash": self.cash,
            "cash_ratio": self.cash_ratio,
            "daily_totals": self.daily_totals,
            "sell_rules_whatif": self.sell_rules_whatif,
            "buy_rules_whatif": self.buy_rules_whatif,
            "intraday_friction_whatif": self.intraday_friction_whatif,
            "intraday_sell_whatif": self.intraday_sell_whatif,
            "forecast_calibrate_whatif": self.forecast_calibrate_whatif,
            "optimizer_whatif": self.optimizer_whatif,
            "kronos_whatif": self.kronos_whatif,
            "macro_signals": self.macro_signals,
            "watchlist_intel": self.watchlist_intel,
            "weekly_metrics": self.weekly_metrics,
            "risk_metrics": self.risk_metrics,
            "trade_log": self.trade_log,
            "trade_reconciliation": self.trade_reconciliation,
            "sector_snapshot": self.sector_snapshot,
            "holdings_as_of": self.holdings_as_of,
            "key_events": self.key_events,
            "macro_brief": self.macro_brief,
            "prediction_verification": self.prediction_verification,
            "trade_log_display": self.trade_log_display,
            "performance_overview": self.performance_overview,
            "holdings_contribution": self.holdings_contribution,
            "position_change": self.position_change,
            "strategy_validation": self.strategy_validation,
            "next_week_outlook": self.next_week_outlook,
            "outlook_backtrack": self.outlook_backtrack,
            "close_loop_meta": self.close_loop_meta,
            "four_week_trends": self.four_week_trends,
            "brinson_attribution": self.brinson_attribution,
            "strategy_health": self.strategy_health,
            "pending_issues": self.pending_issues,
            "overlay_stats": self.overlay_stats,
            "watchlist_excess_digest": self.watchlist_excess_digest,
        }


def trading_week_range(as_of: Optional[date] = None) -> tuple[date, date]:
    """Mon–Fri of the trading week ending on the most recent Friday (Saturday report = just-finished week)."""
    d = as_of or today_shanghai()
    if d.weekday() >= 5:  # Sat/Sun -> most recently finished week
        friday = d - timedelta(days=d.weekday() - 4)
    else:  # Mon-Fri (manual/backfill run) -> this week's Friday
        friday = d + timedelta(days=4 - d.weekday())
    monday = friday - timedelta(days=4)
    return monday, friday


def _date_in_range(ds: str, start: date, end: date) -> bool:
    try:
        d = date.fromisoformat(ds[:10])
    except ValueError:
        return False
    return start <= d <= end


def _iter_manifest_files(start: date, end: date) -> list[tuple[date, Path]]:
    root = runs_dir()
    if not root.exists():
        return []
    out: list[tuple[date, Path]] = []
    for day_dir in sorted(root.iterdir()):
        if not day_dir.is_dir():
            continue
        try:
            day = date.fromisoformat(day_dir.name)
        except ValueError:
            continue
        if not (start <= day <= end):
            continue
        for path in sorted(day_dir.glob("*.json")):
            out.append((day, path))
    return out


def _load_manifest(path: Path) -> Optional[dict[str, Any]]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _snapshot_from_manifest(record: dict[str, Any]) -> Optional[dict[str, Any]]:
    payload = record.get("payload") or {}
    result = payload.get("result") or {}
    snap = result.get("snapshot")
    if isinstance(snap, dict):
        return snap
    symbol_results = payload.get("symbol_results") or []
    for sr in reversed(symbol_results):
        snap = (sr.get("result") or {}).get("snapshot")
        if isinstance(snap, dict):
            return snap
    return None


def _portfolio_summary_from_manifest(record: dict[str, Any]) -> Optional[dict[str, Any]]:
    payload = record.get("payload") or {}
    result = payload.get("result") or {}
    ps = result.get("portfolio_summary")
    if isinstance(ps, dict):
        return ps
    for sr in payload.get("symbol_results") or []:
        ps = (sr.get("result") or {}).get("portfolio_summary")
        if isinstance(ps, dict):
            return ps
    return None


def _merged_enriched_from_manifest(
    record: dict[str, Any],
) -> tuple[Optional[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Base snapshot plus merged live prices from all per-symbol runs in one manifest."""
    payload = record.get("payload") or {}
    symbol_results = payload.get("symbol_results") or []
    if symbol_results:
        base = dict((symbol_results[-1].get("result") or {}).get("snapshot") or {})
        if not base:
            return None, {}
        enriched = build_enriched_symbols(base)
        pf = dict(base.get("portfolio") or {})
        holdings_by_code = {
            _normalize_code(str(h.get("code") or "")): h
            for h in pf.get("holdings") or []
            if _normalize_code(str(h.get("code") or ""))
        }
        for sr in symbol_results:
            snap = (sr.get("result") or {}).get("snapshot") or {}
            code = _normalize_code(str(snap.get("code") or sr.get("code") or ""))
            if not code or snap.get("price") is None:
                continue
            holding = holdings_by_code.get(code) or {}
            sp = float(snap["price"])
            qs = str(snap.get("quote_source") or snap.get("source") or "").strip()
            cost = holding.get("cost")
            if qs == "cost_fallback" and cost is not None and float(cost) == sp:
                continue
            bucket = enriched.setdefault(code, {})
            bucket["price"] = sp
            for field in ("change_pct", "quote_source", "source", "name"):
                if snap.get(field) is not None:
                    bucket[field] = snap[field]
        return base, enriched
    snap = _snapshot_from_manifest(record)
    if snap:
        return snap, build_enriched_symbols(snap)
    return None, {}


def _recalc_total_from_enriched(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
) -> float:
    """Mark-to-market total using live enriched prices (not cost basis on holdings)."""
    from agent_reach.daily_run.market_value_stats import compute_market_value_total

    return compute_market_value_total(portfolio, enriched)


def _stock_mv_from_enriched(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
) -> float:
    from agent_reach.daily_run.quote_coverage import mark_price_from_row

    mv = 0.0
    for h in portfolio.get("holdings") or []:
        code = _normalize_code(str(h.get("code", "")))
        row = enriched.get(code) or {}
        price = mark_price_from_row({**h, **row}, enriched)
        if price is None:
            raw = row.get("price") if row.get("price") is not None else h.get("price")
            if _manifest_mark_price_ok(h, row, raw):
                price = float(raw)
        if price is None:
            continue
        mv += int(h.get("shares") or 0) * float(price)
    return round(mv, 2)


def _portfolio_parts_from_manifest(
    record: dict[str, Any],
) -> tuple[Optional[float], Optional[float]]:
    """Return (cash, stock_market_value) from a run manifest."""
    ps = _portfolio_summary_from_manifest(record)
    if ps:
        cash = ps.get("cash")
        stock_mv = ps.get("stock_mv")
        if cash is not None and stock_mv is not None:
            return float(cash), float(stock_mv)

    snap, enriched = _merged_enriched_from_manifest(record)
    if not snap:
        return None, None

    pf = dict(snap.get("portfolio") or {})
    if not pf.get("holdings") and pf.get("cash") is None:
        return None, None

    cash = float(pf.get("cash") or 0)
    return cash, _stock_mv_from_enriched(pf, enriched)


def _start_manifest_record(
    manifests: list[dict[str, Any]],
    morning_totals: list[tuple[str, float]],
    close_totals: list[tuple[str, float]],
    week_start: date,
) -> Optional[dict[str, Any]]:
    if morning_totals:
        day = morning_totals[0][0]
        rows = sorted(
            [m for m in manifests if m.get("_run_date") == day and m.get("job") == "morning"],
            key=_manifest_sort_key,
        )
        if rows:
            return rows[0]
    if close_totals:
        day = close_totals[0][0]
        rows = sorted(
            [m for m in manifests if m.get("_run_date") == day and m.get("job") == "close"],
            key=_manifest_sort_key,
        )
        if rows:
            return rows[0]
    for offset in range(1, 11):
        day = week_start - timedelta(days=offset)
        rows = sorted(
            [m for m in _load_week_manifests(day, day) if m.get("job") == "close"],
            key=_manifest_sort_key,
        )
        if rows:
            return rows[-1]
    return None


def _end_manifest_record(
    manifests: list[dict[str, Any]],
    close_totals: list[tuple[str, float]],
) -> Optional[dict[str, Any]]:
    if not close_totals:
        return None
    day = close_totals[-1][0]
    rows = sorted(
        [m for m in manifests if m.get("_run_date") == day and m.get("job") == "close"],
        key=_manifest_sort_key,
    )
    return rows[-1] if rows else None


def _portfolio_total_from_manifest(record: dict[str, Any]) -> Optional[float]:
    ps = _portfolio_summary_from_manifest(record)
    if ps and ps.get("end_total") is not None:
        return float(ps["end_total"])

    snap, enriched = _merged_enriched_from_manifest(record)
    if not snap:
        return None

    pf = dict(snap.get("portfolio") or {})
    if pf.get("holdings") or pf.get("cash") is not None:
        return _recalc_total_from_enriched(pf, enriched)

    total = pf.get("total")
    if total is not None:
        return float(total)
    if ps and ps.get("start_total") is not None:
        return float(ps["start_total"])
    return None


def _load_prior_close_total(before: date, *, max_days: int = 10) -> Optional[float]:
    """Most recent close manifest total strictly before `before`."""
    for offset in range(1, max_days + 1):
        day = before - timedelta(days=offset)
        day_records = sorted(
            _load_week_manifests(day, day),
            key=_manifest_sort_key,
        )
        for record in reversed(day_records):
            if record.get("job") != "close":
                continue
            total = _portfolio_total_from_manifest(record)
            if total is not None:
                return total
    return None


def _prices_from_snapshot(snap: dict[str, Any]) -> dict[str, float]:
    from agent_reach.daily_run.quote_coverage import mark_price_from_row

    enriched = build_enriched_symbols(snap)
    pf = dict(snap.get("portfolio") or {})
    prices: dict[str, float] = {}
    for h in pf.get("holdings") or []:
        code = _normalize_code(str(h.get("code") or ""))
        if not code:
            continue
        row = enriched.get(code) or {}
        px = mark_price_from_row({**h, **row}, enriched)
        if px is None:
            raw = row.get("price") if row.get("price") is not None else h.get("price")
            if _manifest_mark_price_ok(h, row, raw):
                px = float(raw)
        if px is not None:
            prices[code] = px
    return prices


def _prices_from_manifest_record(record: dict[str, Any]) -> dict[str, float]:
    snap, enriched = _merged_enriched_from_manifest(record)
    if not snap:
        return {}
    from agent_reach.daily_run.close_portfolio_summary import _quoted_prices_from_holdings
    from agent_reach.daily_run.quote_coverage import mark_price_from_row

    pf = dict(snap.get("portfolio") or {})
    codes = [
        _normalize_code(str(h.get("code") or ""))
        for h in pf.get("holdings") or []
        if _normalize_code(str(h.get("code") or ""))
    ]
    prices = _quoted_prices_from_holdings(snap, codes)
    for h in pf.get("holdings") or []:
        code = _normalize_code(str(h.get("code") or ""))
        if not code or code in prices:
            continue
        row = enriched.get(code) or {}
        px = mark_price_from_row({**h, **row}, enriched)
        if px is not None:
            prices[code] = px
    return prices


def _manifest_mark_price_ok(
    holding: dict[str, Any],
    enriched_row: dict[str, Any],
    price_val: Any,
) -> bool:
    """Manifest/historical quote — same validation as daily close mark_price_from_row."""
    if price_val is None:
        return False
    from agent_reach.daily_run.quote_coverage import mark_price_from_row

    probe = {**holding, **enriched_row, "price": price_val}
    probe.pop("quote_source", None)
    probe.pop("source", None)
    probe.pop("change_pct", None)
    if mark_price_from_row(probe, {}) is not None:
        return True
    cost = holding.get("cost")
    try:
        if cost is not None and float(price_val) == float(cost):
            qs = str(holding.get("quote_source") or holding.get("source") or "").strip()
            return qs != "cost_fallback"
    except (TypeError, ValueError):
        pass
    return False


def _validated_manifest_mark_price(
    holding: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    price_val: Any,
) -> Optional[float]:
    if price_val is None:
        return None
    code = _normalize_code(str(holding.get("code") or ""))
    row_enriched = enriched.get(code) or {}
    if not _manifest_mark_price_ok(holding, row_enriched, price_val):
        return None
    return float(price_val)


def compute_weekly_nav_pnl_from_manifests(
    manifests: list[dict[str, Any]],
    week_start: date,
    week_end: date,
) -> dict[str, Any]:
    """Canonical weekly PnL from close/morning manifest NAV (same as weekly report cards)."""
    ws, we = week_start.isoformat(), week_end.isoformat()
    morning_totals: list[tuple[str, float]] = []
    close_totals: list[tuple[str, float]] = []
    for record in manifests:
        day = str(record.get("_run_date") or "")
        if not day or day < ws or day > we:
            continue
        job = record.get("job")
        total = _portfolio_total_from_manifest(record)
        if total is None:
            continue
        if job == "morning":
            morning_totals.append((day, total))
        elif job == "close":
            close_totals.append((day, total))

    start_total: Optional[float] = None
    end_total: Optional[float] = None
    notes: list[str] = []

    if morning_totals:
        morning_totals.sort(key=lambda x: x[0])
        start_total = morning_totals[0][1]
    elif close_totals:
        close_totals.sort(key=lambda x: x[0])
        start_total = close_totals[0][1]
        notes.append("本周无早盘 manifest，周初净值取本周首个收盘 manifest")
    else:
        prior_close = _load_prior_close_total(week_start)
        if prior_close is not None:
            start_total = prior_close
            notes.append("本周 manifest 缺少周初净值，取上周最近收盘")

    if close_totals:
        close_totals.sort(key=lambda x: x[0])
        end_total = close_totals[-1][1]

    weekly_pnl: Optional[float] = None
    weekly_pnl_pct: Optional[float] = None
    if start_total is not None and end_total is not None:
        weekly_pnl = round(end_total - start_total, 2)
        if start_total:
            weekly_pnl_pct = round(weekly_pnl / start_total * 100, 2)

    return {
        "start_total": start_total,
        "end_total": end_total,
        "weekly_pnl": weekly_pnl,
        "weekly_pnl_pct": weekly_pnl_pct,
        "notes": notes,
    }


def _week_start_prices_from_manifests(
    manifests: list[dict[str, Any]],
    week_start: date,
) -> tuple[dict[str, float], Optional[str]]:
    """First Mon–Fri morning/close prices on/after week_start; else prior close."""
    ws = week_start.isoformat()
    morning = sorted(
        [m for m in manifests if m.get("job") == "morning"],
        key=lambda m: str(m.get("_run_date") or ""),
    )
    for record in morning:
        day = str(record.get("_run_date") or "")
        if day and day >= ws:
            prices = _prices_from_manifest_record(record)
            if prices:
                return prices, None

    close_rows = sorted(
        [m for m in manifests if m.get("job") == "close"],
        key=lambda m: str(m.get("_run_date") or ""),
    )
    for record in close_rows:
        day = str(record.get("_run_date") or "")
        if day and day >= ws:
            prices = _prices_from_manifest_record(record)
            if prices:
                return prices, "本周无早盘报价 manifest，持股本周盈亏按本周首个收盘 manifest 估算"

    for offset in range(1, 11):
        day = week_start - timedelta(days=offset)
        day_records = sorted(
            [m for m in _load_week_manifests(day, day) if m.get("job") == "close"],
            key=_manifest_sort_key,
        )
        if not day_records:
            continue
        prices = _prices_from_manifest_record(day_records[-1])
        if prices:
            run_day = str(day_records[-1].get("_run_date") or day.isoformat())
            return prices, f"本周无有效报价 manifest，持股本周盈亏按 {run_day} 收盘价估算"

    return {}, None


def _week_end_prices_from_manifests(
    manifests: list[dict[str, Any]],
    week_end: date,
) -> tuple[dict[str, float], Optional[str]]:
    """Last close prices on/before week_end from week manifests."""
    we = week_end.isoformat()
    close_rows = sorted(
        [m for m in manifests if m.get("job") == "close"],
        key=lambda m: str(m.get("_run_date") or ""),
    )
    candidates = [
        r
        for r in close_rows
        if (day := str(r.get("_run_date") or "")) and day <= we
    ]
    if candidates:
        prices = _prices_from_manifest_record(candidates[-1])
        if prices:
            day = str(candidates[-1].get("_run_date") or "")
            note = None
            if day != we:
                note = f"持股周末收盘价取自 {day} 收盘 manifest"
            return prices, note
    return {}, None


def _mss_from_manifest(record: dict[str, Any]) -> Optional[float]:
    payload = record.get("payload") or {}
    result = payload.get("result") or {}
    snap = result.get("snapshot") or {}
    if snap.get("mss_final") is not None:
        return float(snap["mss_final"])
    verify = result.get("verify") or {}
    if verify.get("mss_current") is not None:
        return float(verify["mss_current"])
    evaluation = result.get("evaluation") or {}
    report = evaluation.get("report") or {}
    if report.get("mss_final") is not None:
        return float(report["mss_final"])
    for sr in payload.get("symbol_results") or []:
        inner = sr.get("result") or {}
        snap = inner.get("snapshot") or {}
        if snap.get("mss_final") is not None:
            return float(snap["mss_final"])
        verify = inner.get("verify") or {}
        if verify.get("mss_current") is not None:
            return float(verify["mss_current"])
    return None


def _manifest_sort_key(record: dict[str, Any]) -> str:
    path = record.get("_path") or ""
    if path:
        return path
    return str(record.get("at") or "")


def build_mss_trajectory(
    manifests: list[dict[str, Any]],
    week_start: date,
    week_end: date,
) -> list[dict[str, Any]]:
    """
    One MSS point per trading day (Mon–Fri): morning open + close EOD.

    Uses last close manifest per day; falls back to last intraday scan MSS.
    Avoids truncating to the last N raw manifests (which skews to the final day).
    """
    by_day: dict[str, list[dict[str, Any]]] = {}
    for record in manifests:
        day = str(record.get("_run_date") or "")
        if not day:
            continue
        mss = _mss_from_manifest(record)
        if mss is None:
            continue
        job = record.get("job")
        if job not in ("morning", "close", "intraday"):
            continue
        by_day.setdefault(day, []).append({**record, "_mss": mss})

    out: list[dict[str, Any]] = []
    d = week_start
    while d <= week_end:
        if d.weekday() >= 5:
            d += timedelta(days=1)
            continue
        ds = d.isoformat()
        rows = sorted(by_day.get(ds, []), key=_manifest_sort_key)
        morning_mss: Optional[float] = None
        close_mss: Optional[float] = None
        intraday_mss: Optional[float] = None
        for row in rows:
            job = row.get("job")
            mss = float(row["_mss"])
            if job == "morning" and morning_mss is None:
                morning_mss = mss
            elif job == "close":
                close_mss = mss
            elif job == "intraday":
                intraday_mss = mss
        eod = close_mss if close_mss is not None else intraday_mss
        if morning_mss is not None:
            out.append({"date": ds, "job": "morning", "mss_final": morning_mss})
        if eod is not None:
            out.append(
                {
                    "date": ds,
                    "job": "close" if close_mss is not None else "intraday",
                    "mss_final": eod,
                }
            )
        d += timedelta(days=1)
    return out


def _load_week_manifests(start: date, end: date) -> list[dict[str, Any]]:
    from agent_reach.daily_run.run_manifest import load_run_manifests_for_range

    return load_run_manifests_for_range(start, end)


def _load_trade_ledger_range(start: date, end: date) -> list[dict[str, Any]]:
    from agent_reach.daily_run.realized_pnl import load_ledger_entries

    return load_ledger_entries(start=start, end=end)


def _holdings_shares_map(portfolio: dict[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for h in portfolio.get("holdings") or []:
        code = _normalize_code(str(h.get("code", "")))
        if code:
            out[code] = int(h.get("shares") or 0)
    return out


def _holdings_shares_from_manifest(record: dict[str, Any]) -> dict[str, int]:
    snap, _ = _merged_enriched_from_manifest(record)
    if not snap:
        return {}
    return _holdings_shares_map(snap.get("portfolio") or {})


def _compute_trade_cash_flow(trades: list[dict[str, Any]]) -> float:
    from agent_reach.daily_run.realized_pnl import compute_trade_cash_flow

    return compute_trade_cash_flow(trades)


def _compute_realized_pnl(trades: list[dict[str, Any]]) -> float:
    from agent_reach.daily_run.realized_pnl import compute_realized_pnl

    return compute_realized_pnl(trades)


def _resolve_weekly_balance_parts(
    *,
    start_record: Optional[dict[str, Any]],
    end_record: Optional[dict[str, Any]],
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    end_total: Optional[float],
) -> tuple[
    Optional[float],
    Optional[float],
    Optional[float],
    Optional[float],
]:
    """Return (start_cash, start_stock_mv, end_cash, end_stock_mv) from manifests / portfolio."""
    start_cash: Optional[float] = None
    start_stock_mv: Optional[float] = None
    end_cash: Optional[float] = None
    end_stock_mv: Optional[float] = None

    if start_record:
        start_cash, start_stock_mv = _portfolio_parts_from_manifest(start_record)
    if end_record:
        end_cash, end_stock_mv = _portfolio_parts_from_manifest(end_record)
    elif portfolio.get("cash") is not None:
        end_cash = float(portfolio.get("cash") or 0)
        end_stock_mv = _stock_mv_from_enriched(portfolio, enriched)
        if end_total is not None and end_cash is not None:
            implied_stock = round(float(end_total) - end_cash, 2)
            if end_stock_mv is not None and abs(implied_stock - end_stock_mv) >= 1.0:
                end_stock_mv = implied_stock

    return start_cash, start_stock_mv, end_cash, end_stock_mv


def _compute_weekly_stock_cash_pnl(
    *,
    weekly_pnl: Optional[float],
    start_cash: Optional[float],
    end_cash: Optional[float],
    start_stock_mv: Optional[float],
    end_stock_mv: Optional[float],
    holdings_changed: bool,
    trades: list[dict[str, Any]],
    manifest_cash_pnl: Optional[float],
) -> tuple[Optional[float], Optional[float], list[str]]:
    """Balance-sheet stock/cash split: actual cash & stock MV deltas, not ledger trade flow."""
    notes: list[str] = []
    cash_pnl: Optional[float] = None
    stock_pnl: Optional[float] = None

    if (
        not holdings_changed
        and manifest_cash_pnl is not None
        and abs(manifest_cash_pnl) < 0.01
    ):
        cash_pnl = 0.0
        if trades:
            notes.append("ledger 有成交记录但本周持仓/现金未变，盈亏分解不含成交流水")
    elif start_cash is not None and end_cash is not None:
        cash_pnl = round(end_cash - start_cash, 2)
    elif manifest_cash_pnl is not None:
        cash_pnl = manifest_cash_pnl

    if start_stock_mv is not None and end_stock_mv is not None:
        stock_pnl = round(end_stock_mv - start_stock_mv, 2)
    elif weekly_pnl is not None and cash_pnl is not None:
        stock_pnl = round(weekly_pnl - cash_pnl, 2)

    if (
        weekly_pnl is not None
        and cash_pnl is not None
        and stock_pnl is not None
        and abs(round(cash_pnl + stock_pnl - weekly_pnl, 2)) >= 0.02
    ):
        notes.append(
            "盈亏分解与净值差 "
            f"¥{round(cash_pnl + stock_pnl - weekly_pnl, 2):+.2f}（周初/周末 manifest 口径差）"
        )

    return cash_pnl, stock_pnl, notes


def build_weekly_pnl_attribution(
    *,
    weekly_pnl: Optional[float],
    cash_pnl: Optional[float],
    stock_pnl: Optional[float],
    realized_pnl: float,
    trade_cash_flow: float,
    holdings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Source attribution: held price move, realized exits, rebalance residual."""
    week_rows = [h for h in holdings if h.get("week_chg") is not None]
    held_week_chg = (
        round(sum(float(h["week_chg"]) for h in week_rows), 2) if week_rows else None
    )
    rebalance_pnl: Optional[float] = None
    if weekly_pnl is not None:
        rebalance_pnl = round(
            float(weekly_pnl) - float(held_week_chg or 0) - float(realized_pnl or 0),
            2,
        )
    out: dict[str, Any] = {
        "realized_pnl": round(float(realized_pnl or 0), 2),
        "trade_cash_flow": round(float(trade_cash_flow or 0), 2),
    }
    if held_week_chg is not None:
        out["held_week_chg"] = held_week_chg
    if rebalance_pnl is not None:
        out["rebalance_pnl"] = rebalance_pnl
    if cash_pnl is not None:
        out["cash_pnl"] = cash_pnl
    if stock_pnl is not None:
        out["stock_pnl"] = stock_pnl
    return out


def _holding_pnl_rows(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    week_start_prices: dict[str, float],
    week_end_prices: Optional[dict[str, float]] = None,
) -> list[dict[str, Any]]:
    end_prices = week_end_prices or {}
    from agent_reach.daily_run.portfolio_manager import effective_days_held

    rows: list[dict[str, Any]] = []
    from agent_reach.daily_run.quote_coverage import holding_close_mark_price, mark_price_from_row

    for h in portfolio.get("holdings") or []:
        code = _normalize_code(str(h.get("code", "")))
        name = h.get("name") or code
        shares = int(h.get("shares") or 0)
        cost = float(h.get("cost") or 0)
        row = enriched.get(code, {})
        merged = {**h, **row}

        end_probe = dict(merged)
        if end_prices.get(code) is not None:
            end_probe["week_end_price"] = end_prices[code]
        week_end_price = holding_close_mark_price(end_probe, enriched)
        if week_end_price is None:
            week_end_price = _validated_manifest_mark_price(h, enriched, end_prices.get(code))

        week_start_price = _validated_manifest_mark_price(h, enriched, week_start_prices.get(code))

        mark = mark_price_from_row(merged, enriched)
        price = week_end_price if week_end_price is not None else mark
        if week_end_price is None and week_start_price and week_start_price > 0 and row.get("change_pct") is not None:
            candidate = round(week_start_price * (1 + float(row["change_pct"]) / 100.0), 4)
            chg_probe = {**merged, "price": candidate}
            chg_probe.pop("quote_source", None)
            chg_probe.pop("source", None)
            if mark_price_from_row(chg_probe, {}) is not None:
                week_end_price = candidate
                if price is None:
                    price = week_end_price
        mv = round(shares * week_end_price, 2) if week_end_price is not None else None
        cost_basis = round(shares * cost, 2)
        unrealized = round(mv - cost_basis, 2) if mv is not None else None
        unrealized_pct = (
            round(unrealized / cost_basis * 100, 2) if cost_basis and unrealized is not None else None
        )
        week_chg = None
        week_chg_pct = None
        if week_start_price and week_start_price > 0 and week_end_price is not None:
            week_chg = round((week_end_price - week_start_price) * shares, 2)
            week_chg_pct = round((week_end_price - week_start_price) / week_start_price * 100, 2)
        rows.append(
            {
                "code": code,
                "name": name,
                "shares": shares,
                "price": price,
                "week_end_price": week_end_price,
                "cost": cost,
                "market_value": mv,
                "unrealized_pnl": unrealized,
                "unrealized_pct": unrealized_pct,
                "week_start_price": week_start_price,
                "week_chg": week_chg,
                "week_chg_pct": week_chg_pct,
                "change_pct": row.get("change_pct"),
                "sector": row.get("sector") or row.get("industry") or h.get("sector") or h.get("industry"),
                "acquired_date": h.get("acquired_date"),
                "days_held": effective_days_held(h),
            }
        )
    rows.sort(key=lambda x: x.get("market_value") or 0, reverse=True)
    return rows


def _watchlist_rows(portfolio: dict[str, Any], enriched: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    held = {
        _normalize_code(str(h.get("code", "")))
        for h in portfolio.get("holdings") or []
        if _normalize_code(str(h.get("code", "")))
    }
    rows: list[dict[str, Any]] = []
    for w in portfolio.get("watchlist") or []:
        code = _normalize_code(str(w.get("code", "")))
        if not code or code in held:
            continue
        row = {**dict(w), **enriched.get(code, {})}
        rows.append(
            {
                "code": code,
                "name": row.get("name") or code,
                "price": row.get("price"),
                "change_pct": row.get("change_pct"),
                "sector": row.get("sector") or row.get("industry"),
                "reason": row.get("reason"),
                "source": row.get("source"),
            }
        )
    rows.sort(
        key=lambda x: float(x["change_pct"]) if x.get("change_pct") is not None else -999,
        reverse=True,
    )
    return rows


def _identify_hot_sectors(enriched: dict[str, dict[str, Any]], *, min_change: float = 1.0, limit: int = 8) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for code, row in enriched.items():
        chg = row.get("change_pct")
        if chg is None:
            continue
        chg_f = float(chg)
        if chg_f >= min_change:
            items.append(
                {
                    "code": code,
                    "name": row.get("name") or code,
                    "change_pct": chg_f,
                    "sector": row.get("sector") or row.get("industry") or "未分类",
                }
            )
    items.sort(key=lambda x: x["change_pct"], reverse=True)
    return items[:limit]


def _group_by_sector(enriched: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for code, row in enriched.items():
        sector = row.get("sector") or row.get("industry") or "综合"
        groups.setdefault(str(sector), []).append({**row, "code": code})
    for sector in groups:
        groups[sector].sort(
            key=lambda x: float(x.get("change_pct") or 0),
            reverse=True,
        )
    return dict(sorted(groups.items(), key=lambda kv: -max(float(x.get("change_pct") or 0) for x in kv[1])))


def build_sector_research_queries(sector_groups: dict[str, list[dict[str, Any]]], *, limit: int = 3) -> list[dict[str, str]]:
    queries: list[dict[str, str]] = []
    for sector, symbols in list(sector_groups.items())[:limit]:
        if sector == "综合":
            continue
        top = symbols[0] if symbols else {}
        label = f"{sector} 板块"
        names = " ".join(str(s.get("name") or s.get("code")) for s in symbols[:3])
        queries.append(
            {
                "type": "sector",
                "query": f"China A-share {sector} sector outlook weekly analysis 2026 {names}",
                "label": label,
            }
        )
    return queries


def run_sector_research(
    queries: list[dict[str, str]],
    settings: dict[str, Any],
) -> list[dict[str, Any]]:
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from agent_reach.daily_run.exa_client import ExaError, is_exa_available, summarize_hits, web_search_exa

    cfg = settings.get("weekly_report") or {}
    if cfg.get("exa_sector_research", True) is False:
        return []
    if not is_exa_available():
        return []

    plugin_cfg = settings.get("plugins") or {}
    timeout = int(plugin_cfg.get("exa_timeout", 45))
    max_q = int(cfg.get("max_sector_queries", 3))
    queries = queries[:max_q]
    if not queries:
        return []

    def _run_one(q: dict[str, str]) -> dict[str, Any]:
        try:
            hits = web_search_exa(q["query"], num_results=3, timeout=timeout)
            return {**q, "hits": hits, "summary": summarize_hits(hits), "success": True}
        except ExaError as exc:
            return {**q, "hits": [], "summary": str(exc), "success": False}

    workers = min(len(queries), 3)
    ordered: list[Optional[dict[str, Any]]] = [None] * len(queries)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_run_one, q): i for i, q in enumerate(queries)}
        for fut in as_completed(futures):
            ordered[futures[fut]] = fut.result()
    return [r for r in ordered if r is not None]


def _portfolio_has_positions(portfolio: dict[str, Any]) -> bool:
    return bool(portfolio.get("holdings") or portfolio.get("watchlist"))


def _portfolio_from_morning_baseline() -> Optional[dict[str, Any]]:
    from agent_reach.daily_run.workflows import load_morning_baseline

    try:
        baseline = load_morning_baseline()
    except FileNotFoundError:
        return None
    pf = dict(baseline.get("portfolio") or {})
    watchlist = baseline.get("watchlist") or pf.get("watchlist") or []
    if watchlist:
        pf["watchlist"] = [dict(w) for w in watchlist]
    if _portfolio_has_positions(pf):
        return pf
    return None


def _portfolio_from_manifests(
    manifests: list[dict[str, Any]],
    *,
    prefer_date: Optional[date] = None,
) -> Optional[dict[str, Any]]:
    """Recover holdings/watchlist from the latest snapshot embedded in run manifests."""

    def _from_snapshot(snap: dict[str, Any]) -> Optional[dict[str, Any]]:
        pf = dict(snap.get("portfolio") or {})
        watchlist = snap.get("watchlist") or pf.get("watchlist") or []
        if watchlist:
            pf["watchlist"] = [dict(w) for w in watchlist]
        if _portfolio_has_positions(pf):
            return pf
        return None

    if prefer_date is not None:
        ds = prefer_date.isoformat()
        day_rows = sorted(
            [m for m in manifests if m.get("_run_date") == ds],
            key=_manifest_sort_key,
        )
        for record in reversed(day_rows):
            snap = _snapshot_from_manifest(record)
            if snap:
                pf = _from_snapshot(snap)
                if pf:
                    return pf

    for record in sorted(manifests, key=_manifest_sort_key, reverse=True):
        snap = _snapshot_from_manifest(record)
        if snap:
            pf = _from_snapshot(snap)
            if pf:
                return pf
    return None


def resolve_weekly_portfolio(
    snapshot: dict[str, Any],
    portfolio: Optional[dict[str, Any]],
    manifests: list[dict[str, Any]],
    *,
    week_end: date,
) -> tuple[dict[str, Any], list[str]]:
    """Use portfolio.json when present; otherwise fall back to morning baseline or manifests."""
    pf = dict(portfolio or snapshot.get("portfolio") or {})
    if _portfolio_has_positions(pf):
        return pf, []

    notes: list[str] = []
    baseline_pf = _portfolio_from_morning_baseline()
    if baseline_pf:
        notes.append("持仓/观察池来自 last_morning.json（portfolio.json 为空或缺失）")
        return baseline_pf, notes

    manifest_pf = _portfolio_from_manifests(manifests, prefer_date=week_end)
    if manifest_pf:
        notes.append(f"持仓/观察池来自 {week_end.isoformat()} 运行 manifest（portfolio.json 为空）")
        return manifest_pf, notes

    manifest_pf = _portfolio_from_manifests(manifests)
    if manifest_pf:
        notes.append("持仓/观察池来自本周 manifest（portfolio.json 为空）")
        return manifest_pf, notes

    return pf, notes


def _load_experience_snippets(start: date, end: date, limit: int = 5) -> list[str]:
    from agent_reach.daily_run.experience import load_weekly_experience_snippets

    return load_weekly_experience_snippets(start, end, limit=limit)


def generate_weekly_report(
    snapshot: dict[str, Any],
    settings: dict[str, Any],
    *,
    as_of: Optional[date] = None,
    portfolio: Optional[dict[str, Any]] = None,
) -> WeeklyReport:
    """Aggregate Mon–Fri manifests, ledger, portfolio into a weekly summary."""
    week_start, week_end = trading_week_range(as_of)
    manifests = _load_week_manifests(week_start, week_end)
    pf, pf_notes = resolve_weekly_portfolio(snapshot, portfolio, manifests, week_end=week_end)

    snap_for_symbols = snapshot
    if pf_notes:
        from agent_reach.daily_run.symbols import sync_snapshot_portfolio

        snap_for_symbols = dict(snapshot)
        sync_snapshot_portfolio(snap_for_symbols, pf)

    enriched = build_enriched_symbols(snap_for_symbols, settings=settings)
    from agent_reach.daily_run.bar_alignment import annotate_enriched_bar_quality

    enriched = annotate_enriched_bar_quality(enriched, settings=settings)
    trades = _load_trade_ledger_range(week_start, week_end)
    trade_cash_flow = _compute_trade_cash_flow(trades)
    realized = _compute_realized_pnl(trades)

    start_total: Optional[float] = None
    end_total: Optional[float] = None
    notes: list[str] = list(pf_notes)

    nav = compute_weekly_nav_pnl_from_manifests(manifests, week_start, week_end)
    start_total = nav.get("start_total")
    end_total = nav.get("end_total")
    weekly_pnl = nav.get("weekly_pnl")
    weekly_pnl_pct = nav.get("weekly_pnl_pct")
    notes.extend(nav.get("notes") or [])

    mss_summary = build_mss_trajectory(manifests, week_start, week_end)

    if end_total is None:
        end_total = _recalc_total_from_enriched(pf, enriched) or None

    if start_total is None:
        notes.append("缺少周初净值基线，无法计算周度组合盈亏")

    morning_totals: list[tuple[str, float]] = []
    close_totals: list[tuple[str, float]] = []
    ws, we = week_start.isoformat(), week_end.isoformat()
    for record in manifests:
        day = str(record.get("_run_date") or "")
        if not day or day < ws or day > we:
            continue
        job = record.get("job")
        total = _portfolio_total_from_manifest(record)
        if total is None:
            continue
        if job == "morning":
            morning_totals.append((day, total))
        elif job == "close":
            close_totals.append((day, total))

    daily_totals: list[dict[str, Any]] = []
    for day, total in sorted(morning_totals, key=lambda x: x[0]):
        daily_totals.append({"date": day, "total": total, "job": "morning"})
    for day, total in sorted(close_totals, key=lambda x: x[0]):
        daily_totals.append({"date": day, "total": total, "job": "close"})

    cash_raw = pf.get("cash")
    cash = float(cash_raw) if cash_raw is not None else None
    ratio_raw = pf.get("cash_ratio")
    cash_ratio = float(ratio_raw) if ratio_raw is not None else None

    if weekly_pnl is None and start_total is not None and end_total is not None:
        weekly_pnl = round(end_total - start_total, 2)
        if start_total:
            weekly_pnl_pct = round(weekly_pnl / start_total * 100, 2)

    start_cash: Optional[float] = None
    end_cash: Optional[float] = None
    start_stock_mv: Optional[float] = None
    end_stock_mv: Optional[float] = None
    stock_pnl: Optional[float] = None
    cash_pnl: Optional[float] = None

    start_record = _start_manifest_record(manifests, morning_totals, close_totals, week_start)
    end_record = _end_manifest_record(manifests, close_totals)

    from agent_reach.daily_run.weekly_close_loop import resolve_friday_close_portfolio

    pf, _friday_holdings, holdings_source = resolve_friday_close_portfolio(end_record, pf)
    holdings_as_of = f"截至 {week_end.isoformat()} 周五收盘（{holdings_source}）"

    if end_record:
        snap_end, enriched_end = _merged_enriched_from_manifest(end_record)
        if snap_end:
            from agent_reach.daily_run.symbols import sync_snapshot_portfolio

            snap_for_symbols = dict(snapshot)
            sync_snapshot_portfolio(snap_for_symbols, pf)
            enriched = build_enriched_symbols(snap_for_symbols)
            for code, row in enriched_end.items():
                dest = enriched.setdefault(code, {})
                for field in ("price", "change_pct", "quote_source", "source", "name"):
                    if row.get(field) is not None:
                        dest[field] = row[field]
                if row.get("price") is not None:
                    dest["price"] = float(row["price"])
            cash_raw = pf.get("cash")
            cash = float(cash_raw) if cash_raw is not None else cash
            ratio_raw = pf.get("cash_ratio")
            cash_ratio = float(ratio_raw) if ratio_raw is not None else cash_ratio

    start_cash, start_stock_mv, end_cash, end_stock_mv = _resolve_weekly_balance_parts(
        start_record=start_record,
        end_record=end_record,
        portfolio=pf,
        enriched=enriched,
        end_total=end_total,
    )

    start_shares = (
        _holdings_shares_from_manifest(start_record)
        if start_record
        else _holdings_shares_map(pf)
    )
    end_shares = _holdings_shares_map(pf)
    holdings_changed = start_shares != end_shares

    manifest_cash_pnl: Optional[float] = None
    if start_cash is not None and end_cash is not None:
        manifest_cash_pnl = round(end_cash - start_cash, 2)

    cash_pnl, stock_pnl, pnl_notes = _compute_weekly_stock_cash_pnl(
        weekly_pnl=weekly_pnl,
        start_cash=start_cash,
        end_cash=end_cash,
        start_stock_mv=start_stock_mv,
        end_stock_mv=end_stock_mv,
        holdings_changed=holdings_changed,
        trades=trades,
        manifest_cash_pnl=manifest_cash_pnl,
    )
    notes.extend(pnl_notes)

    week_start_prices, week_price_note = _week_start_prices_from_manifests(manifests, week_start)
    if week_price_note:
        notes.append(week_price_note)
    elif not week_start_prices and morning_totals:
        notes.append("本周无早盘报价 manifest，持股本周盈亏仅显示当日数据")

    week_end_prices, week_end_price_note = _week_end_prices_from_manifests(manifests, week_end)
    if week_end_price_note:
        notes.append(week_end_price_note)
    elif not week_end_prices:
        notes.append("本周无收盘 manifest，持股周末收盘价取当前报价")

    holdings = _holding_pnl_rows(pf, enriched, week_start_prices, week_end_prices)
    from agent_reach.daily_run.weekly_card_metrics import normalize_holdings_mark_prices

    holdings = normalize_holdings_mark_prices(holdings, enriched)
    pnl_attribution = build_weekly_pnl_attribution(
        weekly_pnl=weekly_pnl,
        cash_pnl=cash_pnl,
        stock_pnl=stock_pnl,
        realized_pnl=realized,
        trade_cash_flow=trade_cash_flow,
        holdings=holdings,
    )

    from agent_reach.daily_run.realized_pnl import (
        build_weekly_trade_pnl_detail,
        load_ledger_entries,
        opening_costs_from_portfolio,
    )

    prior_trades = load_ledger_entries(end=week_start - timedelta(days=1))
    start_pf: dict[str, Any] = {}
    if start_record:
        snap_start, _ = _merged_enriched_from_manifest(start_record)
        start_pf = dict((snap_start or {}).get("portfolio") or {})
    opening_costs = opening_costs_from_portfolio(start_pf or pf)
    trade_pnl_detail = build_weekly_trade_pnl_detail(
        trades,
        week_start=week_start,
        week_end=week_end,
        prior_trades=prior_trades,
        opening_costs=opening_costs or None,
        holdings=holdings,
    )
    if trade_pnl_detail.get("sell_count"):
        realized = float(trade_pnl_detail.get("realized_pnl") or realized)

    watchlist = _watchlist_rows(pf, enriched)
    hot_sectors = _identify_hot_sectors(enriched)
    sector_groups = _group_by_sector(enriched)
    experience_snippets = _load_experience_snippets(week_start, week_end)

    sector_queries = build_sector_research_queries(sector_groups)
    sector_research = run_sector_research(sector_queries, settings)

    from agent_reach.daily_run.weekly_insights import (
        generate_skill_learning,
        generate_weekly_improvements,
    )

    skill_items, skill_research = generate_skill_learning(
        settings=settings,
        hot_sectors=hot_sectors,
        holdings=holdings,
        experience_snippets=experience_snippets,
        manifests=manifests,
    )
    process_items = generate_weekly_improvements(
        settings=settings,
        week_start=week_start,
        week_end=week_end,
        manifests=manifests,
        weekly_pnl=weekly_pnl,
        weekly_pnl_pct=weekly_pnl_pct,
        holdings=holdings,
        watchlist=watchlist,
        trades=trades,
        mss_summary=mss_summary,
        experience_snippets=experience_snippets,
        hot_sectors=hot_sectors,
    )

    from agent_reach.daily_run.redfox_weekly import (
        build_hot_topic_diff,
        summarize_week_market_reviews,
    )

    hot_topic_diff = build_hot_topic_diff(pf, settings=settings)
    from agent_reach.daily_run.isq_lite import enrich_weekly_isq

    hot_sectors, sector_research, hot_topic_diff = enrich_weekly_isq(
        hot_sectors,
        sector_research,
        hot_topic_diff,
        settings=settings,
    )
    market_review_weekly = summarize_week_market_reviews(
        week_start, week_end, settings=settings
    )

    from agent_reach.daily_run.sell_rules_whatif import (
        build_weekly_buy_rules_whatif,
        build_weekly_intraday_friction_whatif,
        build_weekly_intraday_sell_whatif,
        build_weekly_sell_rules_whatif,
    )

    sell_rules_whatif = build_weekly_sell_rules_whatif(
        week_start=week_start,
        week_end=week_end,
        trades=trades,
        manifests=manifests,
        settings=settings,
    ).to_dict()
    buy_rules_whatif = build_weekly_buy_rules_whatif(
        week_start=week_start,
        week_end=week_end,
        trades=trades,
        manifests=manifests,
        settings=settings,
    ).to_dict()
    intraday_friction_whatif = build_weekly_intraday_friction_whatif(
        week_start=week_start,
        week_end=week_end,
        manifests=manifests,
        settings=settings,
    ).to_dict()
    intraday_sell_whatif = build_weekly_intraday_sell_whatif(
        week_start=week_start,
        week_end=week_end,
        manifests=manifests,
        settings=settings,
    ).to_dict()

    from agent_reach.daily_run.weekly_extended_whatif import (
        build_weekly_forecast_calibrate_whatif,
        build_weekly_kronos_whatif,
        build_weekly_optimizer_whatif,
    )

    forecast_calibrate_whatif = build_weekly_forecast_calibrate_whatif(
        week_start=week_start,
        week_end=week_end,
        settings=settings,
    ).to_dict()
    optimizer_whatif = build_weekly_optimizer_whatif(
        week_start=week_start,
        week_end=week_end,
        mss_summary=mss_summary,
        daily_totals=daily_totals,
        settings=settings,
    ).to_dict()
    kronos_whatif = build_weekly_kronos_whatif(
        week_start=week_start,
        week_end=week_end,
        manifests=manifests,
        buy_rules_whatif=buy_rules_whatif,
        intraday_friction_whatif=intraday_friction_whatif,
        settings=settings,
    ).to_dict()

    from agent_reach.daily_run.macro_collector import fetch_xueqiu_hot_signals

    macro_signals = fetch_xueqiu_hot_signals(pf, settings=settings)
    if not macro_signals:
        cached = snapshot.get("macro_signals")
        if isinstance(cached, dict) and (
            cached.get("sentiment_posts") or cached.get("hot_stocks")
        ):
            macro_signals = cached

    watchlist_intel = dict(snapshot.get("watchlist_intel") or {})
    if not watchlist_intel:
        from agent_reach.daily_run.watchlist_intel import collect_watchlist_intel

        watchlist_intel = collect_watchlist_intel(pf, settings=settings)

    from agent_reach.daily_run.weekly_card_metrics import (
        build_holdings_sector_snapshot,
        build_weekly_return_metrics,
        build_weekly_risk_metrics,
        flatten_ledger_trades,
        reconcile_week_trades,
    )

    weekly_metrics = build_weekly_return_metrics(
        week_start=week_start,
        week_end=week_end,
        start_total=start_total,
        end_total=end_total,
        weekly_pnl=weekly_pnl,
        weekly_pnl_pct=weekly_pnl_pct,
        settings=settings,
    )
    from agent_reach.daily_run.weekly_card_metrics import enrich_weekly_metrics_benchmark_alpha

    weekly_metrics = enrich_weekly_metrics_benchmark_alpha(
        weekly_metrics,
        week_start=week_start,
        week_end=week_end,
        settings=settings,
    )
    risk_metrics = build_weekly_risk_metrics(
        week_start=week_start,
        week_end=week_end,
        daily_totals=daily_totals,
        settings=settings,
    )
    try:
        from agent_reach.daily_run.risk_panel import merge_risk_panel_into_metrics

        risk_metrics = merge_risk_panel_into_metrics(
            risk_metrics,
            daily_totals=daily_totals,
            settings=settings,
        )
    except Exception:
        pass
    trade_log = flatten_ledger_trades(trades)
    from agent_reach.daily_run.weekly_close_loop import (
        aggregate_close_card_trades,
        build_close_loop_position_change,
        load_outlook_plan_for_backtrack,
        merge_weekly_trade_sources,
        render_close_loop_trade_log_note,
        resolve_target_week_holdings_for_backtrack,
        summarize_close_card_predictions,
        verify_outlook_plan_execution,
    )

    close_trades = aggregate_close_card_trades(
        manifests,
        week_start=week_start,
        week_end=week_end,
    )
    ledger_trades = list(trade_log)
    trade_log = merge_weekly_trade_sources(close_trades, ledger_trades)
    close_card_days = len({str(t.get("date") or "")[:10] for t in close_trades if t.get("date")})
    trade_log_days = len({str(t.get("date") or "")[:10] for t in trade_log if t.get("date")})
    close_loop_meta = {
        "close_card_days": close_card_days,
        "holdings_source": holdings_source,
        "trade_source_note": render_close_loop_trade_log_note(
            close_card_days,
            ledger_fallback=len(trade_log) > len(close_trades),
            trade_log_days=trade_log_days,
        ),
    }
    trade_reconciliation = reconcile_week_trades(
        trades=trades,
        start_cash=start_cash,
        end_cash=end_cash,
        start_stock_mv=start_stock_mv,
        end_stock_mv=end_stock_mv,
    )
    sector_snapshot = build_holdings_sector_snapshot(holdings, settings=settings, enriched=enriched)

    from agent_reach.daily_run.weekly_content_scope import (
        build_weekly_macro_brief,
        enrich_trade_log_with_pnl,
        summarize_week_key_events,
    )

    trade_log_display = enrich_trade_log_with_pnl(trade_log, trade_pnl_detail)
    key_events = summarize_week_key_events(manifests, trades=trades)
    macro_brief = build_weekly_macro_brief(
        portfolio=pf,
        macro_signals=macro_signals,
        sources=snap_for_symbols.get("sources") if isinstance(snap_for_symbols, dict) else None,
        sector_snapshot=sector_snapshot,
        holdings=holdings,
        market_review_weekly=market_review_weekly,
        benchmark_excess_pct=weekly_metrics.get("excess_return_pct"),
    )
    prediction_verification = summarize_close_card_predictions(
        manifests,
        week_start=week_start,
        week_end=week_end,
        settings=settings,
    )

    from agent_reach.daily_run.weekly_signals import (
        build_holdings_contribution_table,
        build_next_week_outlook,
        build_performance_overview_table,
        build_strategy_validation,
        _prior_week_win_rate,
    )

    performance_overview = build_performance_overview_table(
        week_start=week_start,
        week_end=week_end,
        start_total=start_total,
        end_total=end_total,
        weekly_metrics=weekly_metrics,
        settings=settings,
    )
    holdings_contribution = build_holdings_contribution_table(holdings, start_total=start_total)
    position_change = build_close_loop_position_change(
        manifests,
        week_start=week_start,
        week_end=week_end,
        start_record=start_record,
        end_record=end_record,
        close_trades=close_trades,
    )
    strategy_validation = build_strategy_validation(
        trade_log=trade_log,
        trade_pnl_detail=trade_pnl_detail,
        prediction_verification=prediction_verification,
        sell_rules_whatif=sell_rules_whatif,
        buy_rules_whatif=buy_rules_whatif,
        prior_week_win_rate=_prior_week_win_rate(week_start, settings=settings),
        daily_totals=daily_totals,
    )
    next_week_outlook = build_next_week_outlook(
        week_end=week_end,
        holdings=holdings,
        watchlist=watchlist,
        settings=settings,
        watchlist_intel=watchlist_intel,
    )
    from agent_reach.daily_run.close_morning_handoff import load_close_handoff

    handoff = load_close_handoff(close_day=week_end, settings=settings) or {}
    saved_outlook = handoff.get("next_week_outlook")
    if isinstance(saved_outlook, dict) and saved_outlook.get("operation_plan"):
        next_week_outlook = {
            "operation_plan": list(saved_outlook.get("operation_plan") or []),
            "risk_calendar": list(saved_outlook.get("risk_calendar") or []),
            "next_week_start": saved_outlook.get("next_week_start") or next_week_outlook.get("next_week_start"),
            "next_week_end": saved_outlook.get("next_week_end") or next_week_outlook.get("next_week_end"),
            "source": "close_handoff",
        }

    outlook_backtrack: dict[str, Any] = {}
    from agent_reach.daily_run.weekly_close_loop import (
        load_outlook_plan_for_backtrack,
        synthesize_outlook_plan_for_backtrack,
    )

    plan = load_outlook_plan_for_backtrack(week_start)
    if not plan:
        plan = synthesize_outlook_plan_for_backtrack(
            week_start,
            week_end,
            settings=settings,
            holdings=holdings,
            watchlist_intel=watchlist_intel,
        )
    if plan:
        target_start = date.fromisoformat(str(plan["target_week_start"]))
        target_end = date.fromisoformat(str(plan["target_week_end"]))
        target_manifests = _load_week_manifests(target_start, target_end)
        target_holdings = resolve_target_week_holdings_for_backtrack(
            target_manifests,
            target_start=target_start,
            target_end=target_end,
        )
        outlook_backtrack = verify_outlook_plan_execution(
            plan,
            manifests=target_manifests,
            holdings=target_holdings,
        )

    from agent_reach.daily_run.weekly_analytics import (
        build_brinson_attribution,
        build_four_week_trends,
        build_pending_issues,
        build_strategy_parameter_health,
        load_prior_weekly_issues,
    )

    four_week_trends = build_four_week_trends(
        week_end=week_end,
        settings=settings,
        current_return_pct=weekly_pnl_pct,
        current_risk=risk_metrics,
        current_strategy_win_rate=strategy_validation.get("win_rate_pct"),
    )
    brinson_attribution = build_brinson_attribution(
        holdings=holdings,
        start_total=start_total,
        weekly_pnl_pct=weekly_pnl_pct,
        sector_snapshot=sector_snapshot,
        prediction_verification=prediction_verification,
        trade_pnl_detail=trade_pnl_detail,
        pnl_attribution=pnl_attribution,
    )
    strategy_health = build_strategy_parameter_health(
        holdings=holdings,
        sector_snapshot=sector_snapshot,
        trade_log=trade_log,
        start_total=start_total,
        end_total=end_total,
        strategy_validation=strategy_validation,
        settings=settings,
    )
    prior_issues = load_prior_weekly_issues(week_start)
    pending_issues = build_pending_issues(
        week_end=week_end,
        process_improvements=[i.to_dict() for i in process_items],
        strategy_health=strategy_health,
        strategy_validation=strategy_validation,
        prior_snapshot=prior_issues,
    )

    watchlist_excess_digest: dict[str, Any] = {}
    try:
        from agent_reach.daily_run.trade_calendar import trading_day_before
        from agent_reach.daily_run.watchlist_excess_digest import (
            build_watchlist_excess_digest,
            watchlist_excess_digest_cfg,
            watchlist_excess_digest_enabled,
        )

        if watchlist_excess_digest_enabled(settings):
            lookback = int(watchlist_excess_digest_cfg(settings).get("lookback_trading_days") or 30)
            ext_start = trading_day_before(week_end, lookback, settings=settings)
            ext_manifests = _load_week_manifests(ext_start, week_end)
            wl_codes = {
                _normalize_code(str(w.get("code", "")))
                for w in watchlist
                if _normalize_code(str(w.get("code", "")))
            }
            watchlist_excess_digest = build_watchlist_excess_digest(
                manifests=ext_manifests,
                as_of=week_end,
                settings=settings,
                current_watchlist_codes=wl_codes,
            ).to_dict()
    except Exception:
        watchlist_excess_digest = {}

    report = WeeklyReport(
        week_start=week_start,
        week_end=week_end,
        start_total=start_total,
        end_total=end_total,
        weekly_pnl=weekly_pnl,
        weekly_pnl_pct=weekly_pnl_pct,
        realized_pnl=realized,
        trade_cash_flow=trade_cash_flow,
        start_cash=start_cash,
        end_cash=end_cash,
        start_stock_mv=start_stock_mv,
        end_stock_mv=end_stock_mv,
        stock_pnl=stock_pnl,
        cash_pnl=cash_pnl,
        pnl_attribution=pnl_attribution,
        trade_pnl_detail=trade_pnl_detail,
        holdings=holdings,
        watchlist=watchlist,
        hot_sectors=hot_sectors,
        sector_groups=sector_groups,
        trades=trades,
        mss_summary=mss_summary,
        experience_snippets=experience_snippets,
        sector_research=sector_research,
        skill_learning=[s.to_dict() for s in skill_items],
        skill_research=skill_research,
        process_improvements=[i.to_dict() for i in process_items],
        hot_topic_diff=hot_topic_diff,
        market_review_weekly=market_review_weekly,
        notes=notes,
        cash=cash,
        cash_ratio=cash_ratio,
        daily_totals=daily_totals,
        sell_rules_whatif=sell_rules_whatif,
        buy_rules_whatif=buy_rules_whatif,
        intraday_friction_whatif=intraday_friction_whatif,
        intraday_sell_whatif=intraday_sell_whatif,
        forecast_calibrate_whatif=forecast_calibrate_whatif,
        optimizer_whatif=optimizer_whatif,
        kronos_whatif=kronos_whatif,
        macro_signals=macro_signals,
        watchlist_intel=watchlist_intel,
        weekly_metrics=weekly_metrics,
        risk_metrics=risk_metrics,
        trade_log=trade_log,
        trade_reconciliation=trade_reconciliation,
        sector_snapshot=sector_snapshot,
        holdings_as_of=holdings_as_of,
        key_events=key_events,
        macro_brief=macro_brief,
        prediction_verification=prediction_verification,
        trade_log_display=trade_log_display,
        performance_overview=performance_overview,
        holdings_contribution=holdings_contribution,
        position_change=position_change,
        strategy_validation=strategy_validation,
        next_week_outlook=next_week_outlook,
        outlook_backtrack=outlook_backtrack,
        close_loop_meta=close_loop_meta,
        four_week_trends=four_week_trends,
        brinson_attribution=brinson_attribution,
        strategy_health=strategy_health,
        pending_issues=pending_issues,
        watchlist_excess_digest=watchlist_excess_digest,
    )
    try:
        from agent_reach.daily_run.overlay_telemetry import aggregate_week_overlay_stats

        report.overlay_stats = aggregate_week_overlay_stats(week_start, week_end, settings=settings)
    except Exception:
        report.overlay_stats = {
            "days": 0,
            "log_days": 0,
            "data_quality": "error",
            "source": "empty",
        }
    return report


@dataclass
class WeeklySection:
    """One Feishu card body when split_push is enabled."""

    label: str
    markdown: str


def _join_section_lines(lines: list[str]) -> str:
    return "\n".join(lines).strip()


def _period_header_lines(report: WeeklyReport, *, continuation: bool = False) -> list[str]:
    ws, we = report.week_start.isoformat(), report.week_end.isoformat()
    if continuation:
        return [f"_📅 {ws} ~ {we}（续）_", ""]
    return [f"**📅 周期：** {ws} ~ {we}", ""]


def _summarize_week_trades(trades: list[dict[str, Any]], *, limit: int = 3) -> str:
    parts: list[str] = []
    for entry in trades[-limit:]:
        date_s = str(entry.get("at") or "")[:10]
        for action in entry.get("actions") or []:
            side = "买入" if action.get("side") == "buy" else "卖出"
            name = action.get("name") or action.get("code") or "?"
            shares = action.get("shares")
            price = action.get("price")
            if shares and price:
                parts.append(f"{date_s} {side}{name} {shares}股 @ ¥{float(price):.2f}")
            elif shares:
                parts.append(f"{date_s} {side}{name} {shares}股")
            else:
                amount = action.get("amount")
                if amount:
                    parts.append(f"{date_s} {side}{name} ¥{float(amount):,.0f}")
    return "；".join(parts)


def _weekly_report_data(report: WeeklyReport | dict[str, Any]) -> dict[str, Any]:
    if isinstance(report, WeeklyReport):
        return report.to_dict()
    return report


def build_weekly_pnl_source_attribution_lines(report: WeeklyReport | dict[str, Any]) -> list[str]:
    """Held / realized / rebalance breakdown of weekly portfolio P&L."""
    data = _weekly_report_data(report)
    attr = dict(data.get("pnl_attribution") or {})
    if not attr and data.get("weekly_pnl") is None:
        return []

    held = attr.get("held_week_chg")
    realized = attr.get("realized_pnl")
    rebalance = attr.get("rebalance_pnl")
    trade_flow = attr.get("trade_cash_flow")

    if held is None and rebalance is None and (realized is None or abs(float(realized)) < 0.01):
        return []

    parts: list[str] = []
    if held is not None:
        sign = "+" if float(held) >= 0 else ""
        parts.append(f"现持仓价格 {sign}¥{float(held):,.2f}")
    if realized is not None and abs(float(realized)) >= 0.01:
        sign = "+" if float(realized) >= 0 else ""
        parts.append(f"已清仓已实现 {sign}¥{float(realized):,.2f}")
    if rebalance is not None and (
        abs(float(rebalance)) >= 0.01
        or held is not None
        or (realized is not None and abs(float(realized)) >= 0.01)
    ):
        sign = "+" if float(rebalance) >= 0 else ""
        parts.append(f"换仓及其它 {sign}¥{float(rebalance):,.2f}")

    lines: list[str] = []
    if parts:
        lines.append("- **归因明细：** " + " · ".join(parts))
        lines.append(
            "  - _现持仓=周末仍持有标的的周初→周末价差；"
            "已清仓=本周卖出 FIFO 已实现；"
            "换仓及其它=组合净值变动扣除前两项，"
            "包含本周内买入又卖出（非跨周持有）标的的全部价格波动、买卖摩擦成本等，"
            "并非单纯的\"调仓操作损益\"_"
        )

    cash_pnl = attr.get("cash_pnl", data.get("cash_pnl"))
    if (
        trade_flow is not None
        and cash_pnl is not None
        and abs(float(trade_flow) - float(cash_pnl)) >= 1000
    ):
        sign = "+" if float(trade_flow) >= 0 else ""
        lines.append(
            f"- **成交净现金流（ledger）：** {sign}¥{float(trade_flow):,.2f} "
            f"（≠ 现金余额变动 ¥{float(cash_pnl):+,.2f}，前者为买卖流水，后者为余额差）"
        )
    return lines


def build_weekly_pnl_attribution_lines(report: WeeklyReport | dict[str, Any]) -> list[str]:
    """Stock vs cash decomposition of weekly portfolio change."""
    data = _weekly_report_data(report)
    lines: list[str] = []

    stock_pnl = data.get("stock_pnl")
    cash_pnl = data.get("cash_pnl")
    start_stock_mv = data.get("start_stock_mv")
    end_stock_mv = data.get("end_stock_mv")
    start_cash = data.get("start_cash")
    end_cash = data.get("end_cash")

    if stock_pnl is None and cash_pnl is None:
        return lines

    parts: list[str] = []
    if stock_pnl is not None:
        sign = "+" if float(stock_pnl) >= 0 else ""
        parts.append(f"股票市值 {sign}¥{float(stock_pnl):,.2f}")
    if cash_pnl is not None:
        sign = "+" if float(cash_pnl) >= 0 else ""
        parts.append(f"持有现金 {sign}¥{float(cash_pnl):,.2f}")
    if parts:
        lines.append("- **盈亏分解：** " + " · ".join(parts))

    if start_stock_mv is not None and end_stock_mv is not None:
        stock_pct = None
        if float(start_stock_mv) > 0 and stock_pnl is not None:
            stock_pct = round(float(stock_pnl) / float(start_stock_mv) * 100, 2)
        pct_s = f"（{stock_pct:+.2f}%）" if stock_pct is not None else ""
        lines.append(
            f"- **股票市值：** ¥{float(start_stock_mv):,.2f} → ¥{float(end_stock_mv):,.2f}{pct_s}"
        )
    if start_cash is not None and end_cash is not None:
        cash_pct = None
        if float(start_cash) > 0 and cash_pnl is not None:
            cash_pct = round(float(cash_pnl) / float(start_cash) * 100, 2)
        pct_s = f"（{cash_pct:+.2f}%）" if cash_pct is not None else ""
        lines.append(
            f"- **持有现金：** ¥{float(start_cash):,.2f} → ¥{float(end_cash):,.2f}{pct_s}"
        )

    lines.extend(build_weekly_pnl_source_attribution_lines(data))
    return lines


def build_weekly_pnl_explanation(report: WeeklyReport | dict[str, Any]) -> list[str]:
    """Narrative breakdown of weekly P&L for Saturday review cards and skill writeback."""
    data = _weekly_report_data(report)
    lines: list[str] = []

    pnl = data.get("weekly_pnl")
    pct = data.get("weekly_pnl_pct")
    holdings = data.get("holdings") or []
    trades = data.get("trades") or []
    realized = float(data.get("realized_pnl") or 0)
    trade_cash_flow = float(data.get("trade_cash_flow") if data.get("trade_cash_flow") is not None else realized)
    notes = data.get("notes") or []
    daily_totals = data.get("daily_totals") or []

    if pnl is None:
        lines.append("- **情况说明：** 缺少完整净值轨迹，以下以当前持仓与 ledger 估算。")
    else:
        pnl_f = float(pnl)
        pct_f = float(pct) if pct is not None else 0.0
        if pnl_f > 0 and pct_f >= 1:
            verdict = f"本周组合盈利 **{pct_f:+.1f}%**（+¥{pnl_f:,.2f}）"
        elif pnl_f < 0 and pct_f <= -1:
            verdict = f"本周组合回撤 **{pct_f:.1f}%**（¥{pnl_f:,.2f}）"
        else:
            verdict = f"本周组合净值基本 **持平**（{pnl_f:+,.2f} 元，{pct_f:+.1f}%）"
        lines.append(f"- **情况说明：** {verdict}。")

    lines.extend(build_weekly_pnl_attribution_lines(data))

    close_totals = sorted(
        [row for row in daily_totals if row.get("job") == "close" and row.get("total") is not None],
        key=lambda x: str(x.get("date") or ""),
    )
    if len(close_totals) >= 2:
        first, last = close_totals[0], close_totals[-1]
        lines.append(
            "- **收盘净值轨迹：** "
            f"{first['date']} ¥{float(first['total']):,.2f} → "
            f"{last['date']} ¥{float(last['total']):,.2f}"
        )
    elif close_totals:
        row = close_totals[-1]
        lines.append(f"- **最近收盘净值：** {row['date']} ¥{float(row['total']):,.2f}")

    if holdings:
        total_unrealized = sum(float(h.get("unrealized_pnl") or 0) for h in holdings)
        lines.append(f"- **持仓浮盈合计：** ¥{total_unrealized:+,.0f}（{len(holdings)} 只）")
        week_rows = [h for h in holdings if h.get("week_chg") is not None]
        if week_rows:
            week_chg_total = sum(float(h["week_chg"]) for h in week_rows)
            lines.append(
                "- **持股周度市值变动：** "
                f"¥{week_chg_total:+,.2f}（按周初价估算，不含新开仓成本口径）"
            )
            top = sorted(week_rows, key=lambda x: abs(float(x["week_chg"])), reverse=True)[:3]
            contrib = "、".join(
                f"{h.get('name') or h.get('code')} {float(h['week_chg']):+,.0f}元" for h in top
            )
            lines.append(f"- **周内贡献前列：** {contrib}")

    cash = data.get("cash")
    cash_ratio = data.get("cash_ratio")
    if cash is not None and cash_ratio is not None:
        lines.append(f"- **现金仓位：** {float(cash_ratio):.1%}（¥{float(cash):,.0f}）")

    if trades:
        sign = "+" if trade_cash_flow >= 0 else ""
        lines.append(
            f"- **成交现金流（ledger，去重后）：** {sign}¥{trade_cash_flow:,.2f}，共 {len(trades)} 笔"
        )
        if abs(realized) > 0.01:
            rsign = "+" if realized >= 0 else ""
            lines.append(f"- **已实现盈亏（FIFO）：** {rsign}¥{realized:,.2f}")
        trade_summary = _summarize_week_trades(trades)
        if trade_summary:
            lines.append(f"  - {trade_summary}")

    if (
        pnl is not None
        and abs(float(pnl)) < 1
        and trades
        and abs(trade_cash_flow) > 1000
    ):
        lines.append(
            "- _净值变动接近 0 但 ledger 有大额成交：可能缺少周初净值基线，"
            "或买入使用既有现金、市值波动与成交相互抵消。_"
        )

    for note in notes:
        if "无早盘 manifest" in note or "周初净值" in note or "缺少周初" in note:
            lines.append(f"- _{note}_")
            break

    return lines


def _render_overview_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_card_metrics import render_weekly_risk_markdown
    from agent_reach.daily_run.weekly_content_scope import (
        build_weekly_pnl_brief,
        render_week_key_events_markdown,
    )
    from agent_reach.daily_run.weekly_signals import (
        render_performance_overview_markdown,
        render_position_change_markdown,
    )
    from agent_reach.daily_run.weekly_analytics import (
        render_four_week_trends_markdown,
        render_strategy_health_markdown,
    )

    lines: list[str] = []
    if report.performance_overview:
        lines.extend(render_performance_overview_markdown(report.performance_overview))
    else:
        from agent_reach.daily_run.weekly_card_metrics import render_weekly_return_markdown

        lines.extend(render_weekly_return_markdown(report.weekly_metrics))
    lines.extend(render_four_week_trends_markdown(report.four_week_trends))
    lines.extend(build_weekly_pnl_brief(report.to_dict()))
    lines.extend(render_position_change_markdown(report.position_change))
    lines.extend(render_weekly_risk_markdown(report.risk_metrics))
    lines.extend(render_strategy_health_markdown(report.strategy_health))
    lines.extend(render_week_key_events_markdown(report.key_events))
    from agent_reach.daily_run.sell_rules_whatif import render_trade_rules_whatif_markdown

    whatif_md = render_trade_rules_whatif_markdown(
        sell=report.sell_rules_whatif,
        buy=report.buy_rules_whatif,
        intraday=report.intraday_friction_whatif,
        intraday_sell=report.intraday_sell_whatif,
    )
    if whatif_md.strip():
        lines.extend(whatif_md.splitlines())
        lines.append("")
    for note in report.notes:
        if "无早盘 manifest" in note or "周初净值" in note or "缺少周初" in note:
            lines.append(f"- _{note}_")
            break
    lines.append("")
    return lines


def _render_holdings_ledger_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.close_cards import render_holdings_ledger_markdown_from_summary

    total_unrealized = sum(float(h.get("unrealized_pnl") or 0) for h in (report.holdings or []))
    summary = {
        "holdings": list(report.holdings or []),
        "stock_mv": report.end_stock_mv,
        "cash": report.end_cash if report.end_cash is not None else report.cash,
        "end_total": report.end_total,
        "cash_ratio": report.cash_ratio,
        "total_unrealized": total_unrealized,
        "watchlist_count": len(report.watchlist or []),
    }
    body = render_holdings_ledger_markdown_from_summary(
        summary,
        as_of=report.holdings_as_of,
        change_col="周涨跌",
        pnl_col="本周盈亏",
        total_label="周五净值",
        watchlist_hint="见「观察池」卡，非本台账",
    )
    if not body:
        return []
    return ["## 📒 持仓台账", body, ""]


def _render_holdings_review_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_content_scope import (
        render_holdings_stock_logic_markdown,
        render_weekly_trade_log_compact_markdown,
    )
    from agent_reach.daily_run.weekly_signals import render_holdings_contribution_markdown

    lines: list[str] = []
    lines.extend(_render_holdings_ledger_lines(report))
    lines.extend(
        render_holdings_contribution_markdown(
            report.holdings_contribution,
            as_of=report.holdings_as_of,
        )
    )
    bench = (report.weekly_metrics or {}).get("benchmark") or {}
    bench_pct = bench.get("return_pct") if bench.get("ok") else None
    lines.extend(
        render_holdings_stock_logic_markdown(
            report.holdings,
            holdings_as_of="",
            benchmark_return_pct=bench_pct,
        )
    )
    lines.extend(
        render_weekly_trade_log_compact_markdown(
            report.trade_log_display or report.trade_log,
            report.trade_reconciliation,
            source_note=(report.close_loop_meta or {}).get("trade_source_note") or "",
        )
    )
    return lines


def _render_strategy_validation_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_signals import render_strategy_validation_markdown

    return render_strategy_validation_markdown(report.strategy_validation)


def _render_attribution_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_analytics import render_brinson_attribution_markdown

    return render_brinson_attribution_markdown(report.brinson_attribution)


def _render_pending_issues_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_analytics import render_pending_issues_markdown

    return render_pending_issues_markdown(report.pending_issues)


def _render_outlook_backtrack_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_close_loop import render_outlook_backtrack_markdown

    return render_outlook_backtrack_markdown(report.outlook_backtrack)


def _render_outlook_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_signals import render_next_week_outlook_markdown

    return render_next_week_outlook_markdown(report.next_week_outlook)


def _render_pnl_lines(report: WeeklyReport) -> list[str]:
    """Legacy alias — overview card body."""
    return _render_overview_lines(report)


def _render_holdings_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_content_scope import render_holdings_stock_logic_markdown

    bench = (report.weekly_metrics or {}).get("benchmark") or {}
    bench_pct = bench.get("return_pct") if bench.get("ok") else None
    return render_holdings_stock_logic_markdown(
        report.holdings,
        holdings_as_of=report.holdings_as_of,
        benchmark_return_pct=bench_pct,
    )


def _render_watchlist_lines(report: WeeklyReport) -> list[str]:
    lines = ["## 👀 观察池"]
    if report.watchlist:
        for w in report.watchlist:
            chg = w.get("change_pct")
            chg_s = f" {float(chg):+.2f}%" if chg is not None else ""
            price_s = f"¥{float(w['price']):.2f} " if w.get("price") else ""
            lines.append(f"- **{w['name']}** ({w['code']}) {price_s}{chg_s}")
    else:
        lines.append("- 观察池为空或标的已在持仓中")
    lines.append("")
    return lines


def _render_market_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.redfox_weekly import render_hot_topic_diff_markdown
    from agent_reach.daily_run.isq_lite import render_isq_hot_sectors_markdown, render_isq_hot_topic_markdown
    from agent_reach.daily_run.thesis_evolution import render_thesis_diff_markdown
    from agent_reach.daily_run.weekly_content_scope import render_market_environment_markdown

    bench = (report.weekly_metrics or {}).get("benchmark")
    lines = render_market_environment_markdown(
        macro_brief=report.macro_brief,
        market_review_weekly=report.market_review_weekly,
        sector_snapshot=report.sector_snapshot,
        benchmark=bench,
    )
    diff_md = render_hot_topic_diff_markdown(report.hot_topic_diff or {})
    if diff_md:
        lines.extend(["", *diff_md.splitlines()])
    isq_topic_md = render_isq_hot_topic_markdown(report.hot_topic_diff or {})
    if isq_topic_md:
        lines.extend(["", *isq_topic_md.splitlines()])
    isq_sector_md = render_isq_hot_sectors_markdown(report.hot_sectors or [])
    if isq_sector_md:
        lines.extend(["", *isq_sector_md.splitlines()])
    thesis_md = render_thesis_diff_markdown(report.thesis_evolution or {})
    if thesis_md:
        lines.extend(["", *thesis_md.splitlines()])
    return lines


def _render_prediction_verify_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_content_scope import render_weekly_prediction_verify_markdown

    return render_weekly_prediction_verify_markdown(report.prediction_verification)


def _render_mss_lines(report: WeeklyReport) -> list[str]:
    if not report.mss_summary:
        return []
    lines = ["## 📈 MSS 本周轨迹"]
    weekday_cn = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    by_date: dict[str, dict[str, float]] = {}
    for row in report.mss_summary:
        ds = row["date"]
        by_date.setdefault(ds, {})[row["job"]] = float(row["mss_final"])
    for ds in sorted(by_date.keys()):
        slots = by_date[ds]
        wd = weekday_cn[date.fromisoformat(ds).weekday()]
        short = ds[5:]
        parts: list[str] = []
        if "morning" in slots:
            parts.append(f"早 {slots['morning']:.1f}")
        if "close" in slots:
            parts.append(f"收 {slots['close']:.1f}")
        elif "intraday" in slots:
            parts.append(f"盘 {slots['intraday']:.1f}")
        if parts:
            lines.append(f"- **{short} {wd}** " + " → ".join(parts))
    lines.append("")
    return lines


def _render_experience_lines(report: WeeklyReport) -> list[str]:
    """Skip MSS/prediction snippets — covered by 预测验证 card."""
    return []


def _render_insights_lines(report: WeeklyReport) -> list[str]:
    from agent_reach.daily_run.weekly_insights import (
        InsightItem,
        SkillLearningItem,
        render_improvements_markdown,
        render_skill_learning_markdown,
    )

    lines: list[str] = []
    skill_md = render_skill_learning_markdown(
        [SkillLearningItem(**s) for s in report.skill_learning],
        report.skill_research,
    )
    if skill_md:
        lines.extend(skill_md.splitlines())
        lines.append("")

    imp_md = render_improvements_markdown(
        [InsightItem(**i) for i in report.process_improvements]
    )
    if imp_md:
        lines.extend(imp_md.splitlines())
    return lines


def render_weekly_sections(report: WeeklyReport) -> list[WeeklySection]:
    """Split weekly report into Feishu-friendly sections (one card each)."""
    sections: list[WeeklySection] = []

    overview_lines = _period_header_lines(report) + _render_overview_lines(report)
    sections.append(WeeklySection("总览", _join_section_lines(overview_lines)))

    backtrack_lines = _period_header_lines(report, continuation=True) + _render_outlook_backtrack_lines(report)
    if any(line.strip() for line in backtrack_lines):
        sections.append(WeeklySection("计划回溯", _join_section_lines(backtrack_lines)))

    holdings_lines = (
        _period_header_lines(report, continuation=True) + _render_holdings_review_lines(report)
    )
    sections.append(WeeklySection("持仓复盘", _join_section_lines(holdings_lines)))

    attr_lines = _period_header_lines(report, continuation=True) + _render_attribution_lines(report)
    if any(line.strip() for line in attr_lines):
        sections.append(WeeklySection("归因分析", _join_section_lines(attr_lines)))

    strategy_lines = _period_header_lines(report, continuation=True) + _render_strategy_validation_lines(report)
    if any(line.strip() for line in strategy_lines):
        sections.append(WeeklySection("策略验证", _join_section_lines(strategy_lines)))

    from agent_reach.daily_run.overlay_telemetry import render_week_overlay_stats_markdown

    overlay_body = render_week_overlay_stats_markdown(report.overlay_stats or {})
    if overlay_body:
        overlay_lines = _period_header_lines(report, continuation=True) + overlay_body
        sections.append(WeeklySection("量化Overlay", _join_section_lines(overlay_lines)))

    market_lines = _period_header_lines(report, continuation=True) + _render_market_lines(report)
    from agent_reach.daily_run.xueqiu_hot_display import render_xueqiu_hot_markdown

    xueqiu_md = render_xueqiu_hot_markdown(report.macro_signals or {})
    if xueqiu_md.strip():
        market_lines.append("")
        market_lines.append(xueqiu_md)
    wl_update = report.watchlist_candidates_update or {}
    if wl_update.get("candidates") or wl_update.get("message"):
        from agent_reach.daily_run.watchlist_candidates import render_weekly_candidates_markdown

        market_lines.append("")
        market_lines.append(render_weekly_candidates_markdown(wl_update))
    sections.append(WeeklySection("市场环境", _join_section_lines(market_lines)))

    pred_lines = _period_header_lines(report, continuation=True) + _render_prediction_verify_lines(report)
    if any(line.strip() for line in pred_lines):
        sections.append(WeeklySection("预测验证", _join_section_lines(pred_lines)))

    issues_lines = _period_header_lines(report, continuation=True) + _render_pending_issues_lines(report)
    if any(line.strip() for line in issues_lines):
        sections.append(WeeklySection("待办事项", _join_section_lines(issues_lines)))

    watchlist_lines = _period_header_lines(report, continuation=True) + _render_watchlist_lines(report)
    if any(line.strip() for line in watchlist_lines if line.startswith("- **") or line.startswith("- 观察")):
        sections.append(WeeklySection("观察池", _join_section_lines(watchlist_lines)))

    from agent_reach.daily_run.watchlist_intel import render_watchlist_intel_markdown

    intel_md = render_watchlist_intel_markdown(
        report.watchlist_intel or {},
        watchlist=report.watchlist,
        limit=5,
    )
    if intel_md.strip():
        intel_lines = _period_header_lines(report, continuation=True) + [intel_md]
        sections.append(WeeklySection("观察池情报", _join_section_lines(intel_lines)))

    wl_excess = report.watchlist_excess_digest or {}
    if wl_excess.get("enabled") and wl_excess.get("events"):
        from agent_reach.daily_run.watchlist_excess_digest import render_watchlist_excess_markdown

        excess_md = render_watchlist_excess_markdown(
            wl_excess,
            table_limit=int(wl_excess.get("table_limit") or 12),
        )
        if excess_md.strip():
            excess_lines = _period_header_lines(report, continuation=True) + excess_md.splitlines()
            sections.append(WeeklySection("观察池超额", _join_section_lines(excess_lines)))

    track_body = _render_mss_lines(report)
    if track_body:
        track_lines = _period_header_lines(report, continuation=True) + track_body
        sections.append(WeeklySection("MSS·经验", _join_section_lines(track_lines)))

    insight_body = _render_insights_lines(report)
    if insight_body:
        insight_lines = _period_header_lines(report, continuation=True) + insight_body
        sections.append(WeeklySection("学习·改进", _join_section_lines(insight_lines)))

    from agent_reach.daily_run.deepseek_interpretation_cards import render_deepseek_interpretation_markdown

    try:
        from agent_reach.daily_run.settings import load_settings

        wf_settings = load_settings()
    except Exception:
        wf_settings = {}
    narrative_md = render_deepseek_interpretation_markdown(
        report.llm_narrative or {},
        job="weekly",
        settings=wf_settings,
    )
    if narrative_md.strip():
        label = (
            "DeepSeek解读"
            if str((report.llm_narrative or {}).get("planner") or "") == "llm"
            else "规则解读"
        )
        sections.append(WeeklySection(label, narrative_md))

    return sections


def render_weekly_markdown(report: WeeklyReport) -> str:
    """Render full weekly summary markdown (all sections joined)."""
    parts = [s.markdown for s in render_weekly_sections(report) if s.markdown]
    return "\n\n".join(parts).strip()


def weekly_section_title(
    report: WeeklyReport,
    index: int,
    total: int,
    label: str,
) -> str:
    range_part = f"{report.week_start:%m/%d}–{report.week_end:%m/%d}"
    title = f"📋 周报 {index}/{total} · {label} · {range_part}"
    if index == 1 and report.weekly_pnl is not None:
        sign = "+" if report.weekly_pnl >= 0 else ""
        title += f" · {sign}¥{report.weekly_pnl:,.0f}"
    return title


def weekly_report_title(report: WeeklyReport) -> str:
    pnl_part = ""
    if report.weekly_pnl is not None:
        sign = "+" if report.weekly_pnl >= 0 else ""
        pnl_part = f" · {sign}¥{report.weekly_pnl:,.0f}"
    return f"📋 周报总结 · {report.week_start:%m/%d}–{report.week_end:%m/%d}{pnl_part}"
