# -*- coding: utf-8
"""Read-only ledger ↔ portfolio reconciliation (AR-6)."""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.portfolio_manager import default_ledger_path
from agent_reach.daily_run.realized_pnl import (
    _apply_buy,
    _apply_sell,
    _lot_shares,
    _lot_tuple,
    compute_trade_cash_flow,
    load_ledger_entries,
    opening_costs_from_portfolio,
)
from agent_reach.daily_run.snapshot_builder import default_portfolio_path, load_portfolio
from agent_reach.daily_run.snapshot_builder import _normalize_code
from agent_reach.daily_run.trade_calendar import today_shanghai


@dataclass
class HoldingVariance:
    code: str
    name: str
    portfolio_shares: int
    ledger_shares: int
    portfolio_cost: Optional[float]
    ledger_avg_cost: Optional[float]
    shares_match: bool
    cost_match: bool
    cost_delta: Optional[float]
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "portfolio_shares": self.portfolio_shares,
            "ledger_shares": self.ledger_shares,
            "portfolio_cost": self.portfolio_cost,
            "ledger_avg_cost": self.ledger_avg_cost,
            "shares_match": self.shares_match,
            "cost_match": self.cost_match,
            "cost_delta": self.cost_delta,
            "notes": list(self.notes),
        }


@dataclass
class CostMarkRow:
    code: str
    name: str
    day: str
    portfolio_cost: Optional[float]
    portfolio_price: Optional[float]
    quote_source: Optional[str]
    manifest_close: Optional[float]
    mark_price: Optional[float]
    cost_equals_price: bool
    cost_fallback: bool
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if k != "notes"} | {"notes": list(self.notes)}


@dataclass
class WeeklyRealizedReconcile:
    week_start: str
    week_end: str
    system_realized: float
    ledger_fifo_realized: float
    delta_cny: float
    within_tolerance: bool
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "week_start": self.week_start,
            "week_end": self.week_end,
            "system_realized": self.system_realized,
            "ledger_fifo_realized": self.ledger_fifo_realized,
            "delta_cny": self.delta_cny,
            "within_tolerance": self.within_tolerance,
            "source": self.source,
        }


@dataclass
class LedgerReconcileResult:
    as_of: str
    dry_run: bool
    ledger_path: str
    portfolio_path: str
    seed_source: str
    seed_holdings_count: int
    ledger_entries: int
    holdings: list[HoldingVariance]
    cash_portfolio: Optional[float]
    cash_ledger_expected: Optional[float]
    cash_drift: Optional[float]
    trade_cash_flow_total: float
    journal: dict[str, Any]
    cost_marks: list[CostMarkRow]
    ledger_pnl_dual: dict[str, Any]
    weekly_realized: Optional[WeeklyRealizedReconcile]
    ledger_integrity: dict[str, Any]
    warnings: list[str]
    ok: bool
    book_vs_market: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of,
            "dry_run": self.dry_run,
            "ledger_path": self.ledger_path,
            "portfolio_path": self.portfolio_path,
            "seed_source": self.seed_source,
            "seed_holdings_count": self.seed_holdings_count,
            "ledger_entries": self.ledger_entries,
            "holdings": [h.to_dict() for h in self.holdings],
            "cash_portfolio": self.cash_portfolio,
            "cash_ledger_expected": self.cash_ledger_expected,
            "cash_drift": self.cash_drift,
            "trade_cash_flow_total": self.trade_cash_flow_total,
            "journal": self.journal,
            "cost_marks": [r.to_dict() for r in self.cost_marks],
            "ledger_pnl_dual": dict(self.ledger_pnl_dual),
            "weekly_realized": self.weekly_realized.to_dict() if self.weekly_realized else None,
            "ledger_integrity": dict(self.ledger_integrity),
            "warnings": list(self.warnings),
            "ok": self.ok,
            "book_vs_market": dict(self.book_vs_market or {}),
        }


def _seed_lots_from_holdings(holdings: list[dict[str, Any]]) -> dict[str, deque]:
    lots: dict[str, deque] = {}
    for h in holdings:
        code = _normalize_code(str(h.get("code") or ""))
        shares = int(h.get("shares") or 0)
        cost = float(h.get("cost") or 0)
        if code and shares > 0 and cost > 0:
            lots.setdefault(code, deque()).append(_lot_tuple(shares, cost, ""))
    return lots


def _avg_cost_from_lots(queue: deque) -> Optional[float]:
    total_shares = _lot_shares(queue)
    if total_shares <= 0:
        return None
    basis = sum(sh * cost for sh, cost, _ in queue)
    return round(basis / total_shares, 4)


def replay_holdings_from_ledger(
    trades: list[dict[str, Any]],
    *,
    seed_holdings: Optional[list[dict[str, Any]]] = None,
    opening_costs: Optional[dict[str, float]] = None,
) -> dict[str, dict[str, Any]]:
    """FIFO replay → shares + weighted avg cost per symbol (after seed + ledger)."""
    lots = _seed_lots_from_holdings(seed_holdings or [])
    costs = dict(opening_costs or {})
    for h in seed_holdings or []:
        code = _normalize_code(str(h.get("code") or ""))
        cost = float(h.get("cost") or 0)
        if code and cost > 0:
            costs.setdefault(code, cost)

    for entry in trades:
        entry_at = str(entry.get("at") or "")
        day = entry_at[:10]
        for action in entry.get("actions") or []:
            side = action.get("side")
            if side == "buy":
                _apply_buy(lots, action, buy_date=day)
            elif side == "sell":
                _apply_sell(lots, action, sell_date=day, opening_costs=costs)

    out: dict[str, dict[str, Any]] = {}
    for code, queue in lots.items():
        shares = _lot_shares(queue)
        if shares <= 0:
            continue
        out[code] = {
            "shares": shares,
            "avg_cost": _avg_cost_from_lots(queue),
        }
    return out


def _ledger_reconcile_cfg(settings: Optional[dict[str, Any]]) -> dict[str, Any]:
    return dict((settings or {}).get("ledger_reconcile") or {})


def _weekly_realized_reconcile(
    as_of: date,
    *,
    settings: Optional[dict[str, Any]] = None,
    week_trades: Optional[list[dict[str, Any]]] = None,
) -> Optional[WeeklyRealizedReconcile]:
    from agent_reach.daily_run.weekly_report import _compute_realized_pnl, _load_trade_ledger_range, trading_week_range

    cfg = _ledger_reconcile_cfg(settings)
    if cfg.get("weekly_realized_enabled") is False:
        return None

    ws, we = trading_week_range(as_of, settings=settings)
    trades = list(week_trades or [])
    if not trades:
        trades = _load_trade_ledger_range(ws, we)
    else:
        ws_s, we_s = ws.isoformat(), we.isoformat()
        trades = [t for t in trades if ws_s <= str(t.get("at") or "")[:10] <= we_s]
    if not trades:
        return None
    fifo = float(_compute_realized_pnl(trades))
    system: Optional[float] = None
    source = "weekly_card_fifo"
    try:
        from agent_reach.daily_run.weekly_report import build_weekly_report

        report = build_weekly_report(week_end=we, settings=settings)
        if report and getattr(report, "realized_pnl", None) is not None:
            system = float(report.realized_pnl)
            source = "weekly_card"
    except Exception:
        pass
    if system is None:
        try:
            pf = load_portfolio()
            if pf.get("realized_pnl") is not None:
                system = float(pf["realized_pnl"])
                source = "portfolio.realized_pnl"
        except Exception:
            pass
    if system is None:
        system = fifo
        source = "ledger_only"
    cfg = _ledger_reconcile_cfg(settings)
    tol = float(cfg.get("pnl_tolerance_cny") or 1.0)
    delta = round(system - fifo, 2)
    return WeeklyRealizedReconcile(
        week_start=ws.isoformat(),
        week_end=we.isoformat(),
        system_realized=round(system, 2),
        ledger_fifo_realized=round(fifo, 2),
        delta_cny=delta,
        within_tolerance=abs(delta) <= tol,
        source=source,
    )


def _parse_portfolio_seed_file(path: Path) -> tuple[list[dict[str, Any]], Optional[float]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    pf = data.get("portfolio") if isinstance(data.get("portfolio"), dict) else data
    holdings = list(pf.get("holdings") or [])
    cash = pf.get("cash")
    cash_f = float(cash) if cash is not None else None
    return holdings, cash_f


def _filter_ledger_entries_for_reconcile(
    entries: list[dict[str, Any]],
    settings: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """When set, only trades strictly after ``trades_effective_after`` apply on top of the seed book."""
    after = str(_ledger_reconcile_cfg(settings).get("trades_effective_after") or "").strip()[:10]
    if not after:
        return entries
    return [e for e in entries if str(e.get("at") or "")[:10] > after]


def _load_seed_portfolio(settings: Optional[dict[str, Any]]) -> tuple[list[dict[str, Any]], str, Optional[float]]:
    """Opening holdings + cash for ledger replay (seed book before incremental trades)."""
    cfg = _ledger_reconcile_cfg(settings)
    seed_path = cfg.get("seed_portfolio_path")
    if seed_path:
        p = Path(str(seed_path)).expanduser()
        if p.is_file():
            holdings, cash_f = _parse_portfolio_seed_file(p)
            if holdings:
                return holdings, str(p), cash_f

    try:
        from agent_reach.daily_run.workflows import _default_baseline_path

        legacy = _default_baseline_path()
        if legacy.is_file():
            holdings, cash_f = _parse_portfolio_seed_file(legacy)
            if holdings:
                return holdings, f"{legacy}#portfolio", cash_f
    except Exception:
        pass

    try:
        from agent_reach.daily_run.workflows import load_morning_baseline

        baseline = load_morning_baseline()
        pf = baseline.get("portfolio") or baseline
        holdings = list(pf.get("holdings") or [])
        cash = pf.get("cash")
        cash_f = float(cash) if cash is not None else None
        if holdings:
            return holdings, "morning_baseline_store", cash_f
    except Exception:
        pass

    return [], "none", None


def _compare_holdings(
    portfolio: dict[str, Any],
    ledger_holdings: dict[str, dict[str, Any]],
    *,
    cost_tolerance: float = 0.02,
) -> list[HoldingVariance]:
    pf_by_code: dict[str, dict[str, Any]] = {}
    for h in portfolio.get("holdings") or []:
        code = _normalize_code(str(h.get("code") or ""))
        if code:
            pf_by_code[code] = h

    codes = sorted(set(pf_by_code) | set(ledger_holdings))
    rows: list[HoldingVariance] = []
    for code in codes:
        pf = pf_by_code.get(code) or {}
        led = ledger_holdings.get(code) or {}
        pf_sh = int(pf.get("shares") or 0)
        led_sh = int(led.get("shares") or 0)
        pf_cost = float(pf["cost"]) if pf.get("cost") is not None else None
        led_cost = led.get("avg_cost")
        led_cost_f = float(led_cost) if led_cost is not None else None
        shares_match = pf_sh == led_sh
        cost_match = True
        cost_delta = None
        notes: list[str] = []
        if pf_cost is not None and led_cost_f is not None:
            cost_delta = round(pf_cost - led_cost_f, 4)
            cost_match = abs(cost_delta) <= cost_tolerance
        elif pf_sh > 0 and led_cost_f is None:
            notes.append("ledger 回放缺少成本（检查 seed 持仓）")
            cost_match = False
        elif led_sh > 0 and pf_cost is None:
            notes.append("portfolio 缺 cost 字段")
            cost_match = False
        rows.append(
            HoldingVariance(
                code=code,
                name=str(pf.get("name") or code),
                portfolio_shares=pf_sh,
                ledger_shares=led_sh,
                portfolio_cost=pf_cost,
                ledger_avg_cost=led_cost_f,
                shares_match=shares_match,
                cost_match=cost_match,
                cost_delta=cost_delta,
                notes=notes,
            )
        )
    return rows


def _marks_from_close_manifest(day: date, code: str) -> tuple[Optional[float], list[str]]:
    from agent_reach.daily_run.run_manifest import runs_dir

    notes: list[str] = []
    day_dir = runs_dir() / day.isoformat()
    if not day_dir.is_dir():
        notes.append("无收盘 manifest")
        return None, notes

    norm = _normalize_code(code)
    for path in sorted(day_dir.glob("close_*.json"), reverse=True):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        payload = record.get("payload") or {}
        for row in payload.get("symbol_results") or []:
            if _normalize_code(str(row.get("code") or "")) != norm:
                continue
            snap = (row.get("result") or {}).get("snapshot") or {}
            price = snap.get("price")
            if price is not None:
                notes.append(f"manifest {path.name}")
                return float(price), notes
        # Per-symbol close manifest
        snap = (payload.get("result") or {}).get("snapshot") or {}
        if _normalize_code(str(snap.get("code") or "")) == norm and snap.get("price") is not None:
            notes.append(f"manifest {path.name}")
            return float(snap["price"]), notes
    notes.append("manifest 未找到该标的收盘价")
    return None, notes


def gather_cost_marks(
    portfolio: dict[str, Any],
    *,
    codes: list[str],
    mark_days: list[date],
) -> list[CostMarkRow]:
    from agent_reach.daily_run.quote_coverage import mark_price_from_row

    pf_by_code: dict[str, dict[str, Any]] = {}
    for h in portfolio.get("holdings") or []:
        c = _normalize_code(str(h.get("code") or ""))
        if c:
            pf_by_code[c] = h

    rows: list[CostMarkRow] = []
    for day in mark_days:
        ds = day.isoformat()
        for raw in codes:
            code = _normalize_code(raw)
            h = pf_by_code.get(code) or {"code": code, "name": code}
            pf_cost = float(h["cost"]) if h.get("cost") is not None else None
            pf_price = float(h["price"]) if h.get("price") is not None else None
            qs = str(h.get("quote_source") or "") or None
            manifest_px, mnotes = _marks_from_close_manifest(day, code)
            probe = dict(h)
            mark = mark_price_from_row(probe, {})
            cost_fb = qs == "cost_fallback"
            eq = (
                pf_cost is not None
                and pf_price is not None
                and abs(pf_price - pf_cost) < 0.0001
            )
            notes = list(mnotes)
            if eq and mark is None:
                notes.append("price≈cost 且 mark_price 无效（历史 cost-as-mark 症状）")
            if day.isoformat() == str(portfolio.get("trade_session_date") or "")[:10]:
                notes.append("portfolio trade_session 当日")
            rows.append(
                CostMarkRow(
                    code=code,
                    name=str(h.get("name") or code),
                    day=ds,
                    portfolio_cost=pf_cost,
                    portfolio_price=pf_price,
                    quote_source=qs,
                    manifest_close=manifest_px,
                    mark_price=mark,
                    cost_equals_price=eq,
                    cost_fallback=cost_fb,
                    notes=notes,
                )
            )
    return rows


def run_ledger_reconcile(
    *,
    as_of: Optional[date] = None,
    settings: Optional[dict[str, Any]] = None,
    ledger_path: Optional[Path] = None,
    portfolio_path: Optional[Path] = None,
    focus_codes: Optional[list[str]] = None,
    mark_dates: Optional[list[date]] = None,
    dry_run: bool = True,
    cost_tolerance: float = 0.02,
    cash_tolerance: float = 1.0,
) -> LedgerReconcileResult:
    day = as_of or today_shanghai()
    lp = ledger_path or default_ledger_path()
    pp = portfolio_path or default_portfolio_path()
    portfolio = load_portfolio(path=pp) if pp.is_file() else {"holdings": []}

    seed_holdings, seed_source, seed_cash = _load_seed_portfolio(settings)
    entries = _filter_ledger_entries_for_reconcile(
        load_ledger_entries(path=lp, end=day, settings=settings),
        settings=settings,
    )
    opening = opening_costs_from_portfolio({"holdings": seed_holdings})
    ledger_holdings = replay_holdings_from_ledger(
        entries,
        seed_holdings=seed_holdings,
        opening_costs=opening or None,
    )
    variances = _compare_holdings(portfolio, ledger_holdings, cost_tolerance=cost_tolerance)

    trade_flow = compute_trade_cash_flow(entries)
    cash_pf = float(portfolio["cash"]) if portfolio.get("cash") is not None else None
    cash_expected: Optional[float] = None
    cash_drift: Optional[float] = None
    warnings: list[str] = []

    if seed_cash is not None and cash_pf is not None:
        cash_expected = round(float(seed_cash) + trade_flow, 2)
        cash_drift = round(cash_pf - cash_expected, 2)
        if abs(cash_drift) > cash_tolerance:
            warnings.append(
                f"现金偏差 ¥{cash_drift:+,.2f}（portfolio ¥{cash_pf:,.2f} vs ledger 推算 ¥{cash_expected:,.2f}）"
            )
    else:
        warnings.append("未推算现金：缺少 morning baseline cash seed")

    if not seed_holdings:
        warnings.append(
            "未加载 seed 持仓：ledger 回放可能低估期初仓位（请配置 last_morning 或 ledger_reconcile.seed_portfolio_path）"
        )

    codes = focus_codes or ["002583", "000725"]
    mark_days = mark_dates or [date(2026, 10, 22), date(2026, 10, 23)]
    cost_marks = gather_cost_marks(portfolio, codes=codes, mark_days=mark_days)

    from agent_reach.daily_run.harness_finance import run_finance_ledger_checks

    pf_summary = {
        "as_of": day.isoformat(),
        "trades": entries,
        "trade_cash_flow": trade_flow,
    }
    journal = run_finance_ledger_checks(pf_summary, trades=entries, settings=settings)

    mismatch = [v for v in variances if not v.shares_match or not v.cost_match]
    if mismatch:
        warnings.append(f"{len(mismatch)} 只持仓与 ledger 回放不一致")

    from agent_reach.daily_run.harness_finance import analyze_ledger_portfolio_pnl_dual_read

    dual = analyze_ledger_portfolio_pnl_dual_read(
        portfolio,
        settings=settings,
        ledger_trades=entries,
        seed_holdings=seed_holdings,
        opening_costs=opening or None,
    )
    warnings.extend(dual.flags)

    weekly_realized = _weekly_realized_reconcile(
        day,
        settings=settings,
        week_trades=load_ledger_entries(path=lp, end=day, settings=settings),
    )
    if weekly_realized and not weekly_realized.within_tolerance:
        warnings.append(
            f"周已实现 FIFO 双读 Δ¥{weekly_realized.delta_cny:+,.2f} "
            f"({weekly_realized.source} ¥{weekly_realized.system_realized:+,.2f} vs "
            f"ledger ¥{weekly_realized.ledger_fifo_realized:+,.2f})"
        )

    from agent_reach.daily_run.ledger_integrity import scan_trade_ledger_integrity

    integrity = scan_trade_ledger_integrity(lp, settings=settings)
    if not integrity.ok:
        warnings.append(f"ledger integrity: {integrity.anomaly_count} anomalies")
        for kind in ("duplicate_trade_id", "duplicate_fill_fingerprint"):
            if any(a.kind == kind for a in integrity.anomalies):
                warnings.append(f"ledger integrity blocking: {kind}")

    ok = (
        not mismatch
        and not any("现金偏差" in w for w in warnings)
        and bool(journal.get("passed"))
        and integrity.ok
        and (weekly_realized is None or weekly_realized.within_tolerance)
        and dual.within_tolerance
    )

    from agent_reach.daily_run.market_value_stats import reconcile_book_vs_market
    from agent_reach.daily_run.symbols import build_enriched_symbols

    enriched = build_enriched_symbols({"portfolio": portfolio})
    book_vs_market = reconcile_book_vs_market(portfolio, enriched)
    gap = book_vs_market.get("book_vs_market_gap")
    if gap is not None and abs(float(gap)) >= 1.0:
        warnings.append(
            f"账面 total vs 市值法差额 ¥{float(gap):+,.2f} "
            f"(book ¥{float(book_vs_market.get('book_total_stored') or 0):,.2f} "
            f"vs MTM ¥{float(book_vs_market.get('market_value_total') or 0):,.2f}，只报告不调账)"
        )

    return LedgerReconcileResult(
        as_of=day.isoformat(),
        dry_run=dry_run,
        ledger_path=str(lp),
        portfolio_path=str(pp),
        seed_source=seed_source,
        seed_holdings_count=len(seed_holdings),
        ledger_entries=len(entries),
        holdings=variances,
        cash_portfolio=cash_pf,
        cash_ledger_expected=cash_expected,
        cash_drift=cash_drift,
        trade_cash_flow_total=trade_flow,
        journal=journal,
        cost_marks=cost_marks,
        ledger_pnl_dual=dual.to_dict(),
        weekly_realized=weekly_realized,
        ledger_integrity=integrity.to_dict(),
        warnings=warnings,
        ok=ok,
        book_vs_market=book_vs_market,
    )


def apply_portfolio_ledger_align(
    *,
    settings: Optional[dict[str, Any]] = None,
    portfolio_path: Optional[Path] = None,
    ledger_path: Optional[Path] = None,
    as_of: Optional[date] = None,
) -> dict[str, Any]:
    """Rewrite portfolio holdings/cash to match seed book + filtered ledger FIFO replay."""
    from agent_reach.daily_run.settings import load_settings

    cfg = settings if settings is not None else load_settings()
    day = as_of or today_shanghai()
    lp = ledger_path or default_ledger_path()
    pp = portfolio_path or default_portfolio_path()
    pf = load_portfolio(path=pp) if pp.is_file() else {}

    seed_holdings, seed_source, seed_cash = _load_seed_portfolio(cfg)
    entries = _filter_ledger_entries_for_reconcile(
        load_ledger_entries(path=lp, end=day, settings=cfg),
        settings=cfg,
    )
    opening = opening_costs_from_portfolio({"holdings": seed_holdings})
    ledger_holdings = replay_holdings_from_ledger(
        entries,
        seed_holdings=seed_holdings,
        opening_costs=opening or None,
    )
    trade_flow = compute_trade_cash_flow(entries)

    by_code: dict[str, dict[str, Any]] = {}
    for h in pf.get("holdings") or []:
        code = _normalize_code(str(h.get("code") or ""))
        if code:
            by_code[code] = dict(h)

    new_holdings: list[dict[str, Any]] = []
    for code in sorted(ledger_holdings):
        rec = ledger_holdings[code]
        shares = int(rec.get("shares") or 0)
        if shares <= 0:
            continue
        avg_cost = rec.get("avg_cost")
        old = by_code.get(code, {})
        row = {k: v for k, v in old.items() if k not in ("shares", "cost", "price", "market_value")}
        row["code"] = code
        row["name"] = old.get("name") or code
        row["shares"] = shares
        if avg_cost is not None:
            row["cost"] = avg_cost
        new_holdings.append(row)

    pf["holdings"] = new_holdings
    if seed_cash is not None:
        pf["cash"] = round(float(seed_cash) + trade_flow, 2)

    backup: Optional[str] = None
    if pp.is_file():
        backup_path = pp.with_suffix(".json.bak-ledger-align")
        backup_path.write_text(pp.read_text(encoding="utf-8"), encoding="utf-8")
        backup = str(backup_path)
    pp.parent.mkdir(parents=True, exist_ok=True)
    pp.write_text(json.dumps(pf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    result = run_ledger_reconcile(
        as_of=day,
        settings=cfg,
        ledger_path=lp,
        portfolio_path=pp,
        dry_run=True,
    )
    return {
        "ok": bool(result.ok),
        "portfolio_path": str(pp),
        "backup_path": backup,
        "seed_source": seed_source,
        "ledger_entries_applied": len(entries),
        "trade_cash_flow": trade_flow,
        "reconcile": result.to_dict(),
    }


def render_ledger_reconcile_markdown(result: LedgerReconcileResult | dict[str, Any]) -> str:
    data = result.to_dict() if isinstance(result, LedgerReconcileResult) else result
    lines = [
        "# Ledger ↔ Portfolio 对账（只读）",
        "",
        f"- **as_of:** {data.get('as_of')}",
        f"- **mode:** {'dry-run' if data.get('dry_run') else 'apply'}",
        f"- **ledger:** `{data.get('ledger_path')}` ({data.get('ledger_entries')} 条)",
        f"- **portfolio:** `{data.get('portfolio_path')}`",
        f"- **seed:** {data.get('seed_source')} ({data.get('seed_holdings_count')} 持仓)",
        f"- **status:** {'✅ OK' if data.get('ok') else '⚠️ 有差异'}",
        "",
    ]

    if data.get("warnings"):
        lines.append("## 警告")
        for w in data["warnings"]:
            lines.append(f"- {w}")
        lines.append("")

    lines.append("## 持仓：portfolio vs ledger FIFO 回放")
    lines.append("| 代码 | 名称 | pf股 | ledger股 | pf成本 | ledger均本 | 股数 | 成本 |")
    lines.append("|------|------|------|----------|--------|------------|------|------|")
    for h in data.get("holdings") or []:
        sh = "✅" if h.get("shares_match") else "❌"
        co = "✅" if h.get("cost_match") else "❌"
        lines.append(
            f"| {h.get('code')} | {h.get('name')} | {h.get('portfolio_shares')} | "
            f"{h.get('ledger_shares')} | {h.get('portfolio_cost')} | {h.get('ledger_avg_cost')} | {sh} | {co} |"
        )
    lines.append("")

    if data.get("cash_portfolio") is not None:
        lines.extend(
            [
                "## 现金",
                f"- portfolio cash: ¥{float(data['cash_portfolio']):,.2f}",
                f"- ledger 推算: ¥{float(data.get('cash_ledger_expected') or 0):,.2f} "
                f"(seed + 成交现金流 {float(data.get('trade_cash_flow_total') or 0):+,.2f})",
                f"- 偏差: ¥{float(data.get('cash_drift') or 0):+,.2f}",
                "",
            ]
        )

    marks = data.get("cost_marks") or []
    if marks:
        lines.append("## 成本 / 收盘标记（002583 · 000725 等）")
        lines.append("| 日期 | 代码 | pf成本 | pf价 | quote_source | manifest收盘 | mark_price | 价=成本 |")
        lines.append("|------|------|--------|------|--------------|-------------|------------|---------|")
        for r in marks:
            eq = "⚠️" if r.get("cost_equals_price") else "—"
            lines.append(
                f"| {r.get('day')} | {r.get('code')} | {r.get('portfolio_cost')} | {r.get('portfolio_price')} | "
                f"{r.get('quote_source') or '—'} | {r.get('manifest_close')} | {r.get('mark_price')} | {eq} |"
            )
        lines.append("")

    dual = data.get("ledger_pnl_dual") or {}
    if dual and not dual.get("skipped"):
        lines.extend(
            [
                "## PnL 双读（portfolio vs ledger FIFO）",
                f"- 浮盈 Δ ¥{float(dual.get('unrealized_delta') or 0):+,.2f}",
            ]
        )
        if dual.get("realized_delta") is not None:
            lines.append(
                f"- 已实现 Δ ¥{float(dual.get('realized_delta') or 0):+,.2f} "
                f"(pf ¥{float(dual.get('realized_portfolio') or 0):+,.0f} vs "
                f"ledger ¥{float(dual.get('realized_ledger') or 0):+,.0f})"
            )
        lines.append("")

    weekly = data.get("weekly_realized")
    if weekly:
        lines.extend(
            [
                "## 周已实现（weekly_card / portfolio vs ledger FIFO）",
                f"- week: {weekly.get('week_start')} ~ {weekly.get('week_end')}",
                f"- source: {weekly.get('source')}",
                f"- system: ¥{float(weekly.get('system_realized') or 0):+,.2f}",
                f"- ledger FIFO: ¥{float(weekly.get('ledger_fifo_realized') or 0):+,.2f}",
                f"- Δ: ¥{float(weekly.get('delta_cny') or 0):+,.2f}",
                "",
            ]
        )

    bvm = data.get("book_vs_market") or {}
    if bvm:
        lines.extend(
            [
                "## 账面 total vs 市值法（只读）",
                f"- 市值法 total: ¥{float(bvm.get('market_value_total') or 0):,.2f}",
                f"- 账面 total（portfolio.json）: ¥{float(bvm.get('book_total_stored') or 0):,.2f}",
                f"- 差额: ¥{float(bvm.get('book_vs_market_gap') or 0):+,.2f}",
                "",
            ]
        )

    integrity = data.get("ledger_integrity") or {}
    if integrity.get("anomaly_count"):
        lines.append(f"## Ledger integrity ({integrity.get('anomaly_count')} anomalies)")
        for a in (integrity.get("anomalies") or [])[:8]:
            lines.append(f"- L{a.get('line_no')} {a.get('kind')}: {a.get('detail')}")
        lines.append("")
    journal = data.get("journal") or {}
    j = journal.get("journal") or {}
    lines.extend(
        [
            "## Ledger 分录校验",
            f"- balanced: {j.get('balanced')} · actions: {j.get('actions_checked')}",
        ]
    )
    for flag in j.get("blocking_flags") or []:
        lines.append(f"- blocking: {flag}")
    for flag in j.get("review_flags") or []:
        lines.append(f"- review: {flag}")

    lines.append("")
    lines.append(
        "_weekly 收盘=成本 展示问题已于 #133/#135 修复；本命令不重算历史 Feishu 卡片。_"
    )
    return "\n".join(lines)


def ledger_reconcile_feishu_card(
    result: LedgerReconcileResult | dict[str, Any],
) -> tuple[str, str, str]:
    data = result.to_dict() if isinstance(result, LedgerReconcileResult) else result
    ok = bool(data.get("ok"))
    title = "Ledger 对账 ✅" if ok else "Ledger 对账 ⚠️"
    body_lines = [
        f"as_of {data.get('as_of')} · {'OK' if ok else '差异'}",
        f"流水 {data.get('ledger_entries')} 条 · seed {data.get('seed_source')}",
    ]
    for w in (data.get("warnings") or [])[:5]:
        body_lines.append(f"• {w}")
    dual = data.get("ledger_pnl_dual") or {}
    if dual.get("realized_delta") is not None:
        body_lines.append(f"已实现 Δ ¥{float(dual['realized_delta']):+,.2f}")
    weekly = data.get("weekly_realized")
    if weekly:
        body_lines.append(
            f"周已实现 Δ ¥{float(weekly.get('delta_cny') or 0):+,.2f} ({weekly.get('source')})"
        )
    tpl = "green" if ok else "orange"
    return title, "\n".join(body_lines), tpl