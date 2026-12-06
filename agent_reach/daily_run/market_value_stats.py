# -*- coding: utf-8
"""Mark-to-market portfolio totals, weights, and lifetime drawdown (TASK-13).

Authoritative NAV: cash + Σ(shares × latest valid mark). Never cost / cost_fallback.
Book total (`portfolio.total` on disk) is retained for reconcile only — not for reporting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from agent_reach.daily_run.quote_coverage import mark_price_from_row
from agent_reach.daily_run.snapshot_builder import _normalize_code

# Recorded peak under the pre-TASK-13 book/cost-stamped methodology. Do not rewrite
# historical SQLite / manifest close series; seed drawdown peak with this floor.
LEGACY_BOOK_PEAK_NAV = 184_182.47


@dataclass
class HoldingMarkRow:
    code: str
    name: str
    shares: int
    mark_price: Optional[float]
    market_value: Optional[float]
    weight_pct: Optional[float]
    missing_reason: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "shares": self.shares,
            "mark_price": self.mark_price,
            "market_value": self.market_value,
            "weight_pct": self.weight_pct,
            "missing_reason": self.missing_reason,
        }


@dataclass
class MarketValueSnapshot:
    as_of: str
    cash: float
    stock_market_value: float
    market_value_total: float
    book_total_stored: Optional[float]
    book_total_cost: Optional[float]
    book_vs_market_gap: Optional[float]
    cash_weight_pct: Optional[float]
    holdings: list[HoldingMarkRow] = field(default_factory=list)
    missing_marks: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of,
            "cash": self.cash,
            "stock_market_value": self.stock_market_value,
            "market_value_total": self.market_value_total,
            "book_total_stored": self.book_total_stored,
            "book_total_cost": self.book_total_cost,
            "book_vs_market_gap": self.book_vs_market_gap,
            "cash_weight_pct": self.cash_weight_pct,
            "holdings": [h.to_dict() for h in self.holdings],
            "missing_marks": list(self.missing_marks),
            "notes": list(self.notes),
        }


def _missing_mark_reason(row: dict[str, Any], enriched: dict[str, dict[str, Any]]) -> str:
    code = _normalize_code(str(row.get("code") or ""))
    merged = {**row, **enriched.get(code, {})}
    qs = str(merged.get("quote_source") or merged.get("source") or "").strip()
    if qs == "cost_fallback":
        return "缺：报价失败（cost_fallback，禁止成本填充）"
    price = merged.get("price")
    cost = merged.get("cost")
    if price is not None and cost is not None and float(price) == float(cost):
        return "缺：现价等于成本（非有效行情）"
    if price is None:
        return "缺：无最新价"
    return "缺：mark_price 无效"


def stock_market_value(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
) -> tuple[float, list[HoldingMarkRow], list[str]]:
    """Σ shares×mark; skips invalid marks (no cost fill)."""
    rows: list[HoldingMarkRow] = []
    missing: list[str] = []
    mv_sum = 0.0
    for h in portfolio.get("holdings") or []:
        code = _normalize_code(str(h.get("code", "")))
        shares = int(h.get("shares") or 0)
        if not code or shares <= 0:
            continue
        merged = {**h, **enriched.get(code, {})}
        mark = mark_price_from_row(merged, enriched)
        if mark is None:
            reason = _missing_mark_reason(h, enriched)
            missing.append(f"{code} {reason}")
            rows.append(
                HoldingMarkRow(
                    code=code,
                    name=str(h.get("name") or code),
                    shares=shares,
                    mark_price=None,
                    market_value=None,
                    weight_pct=None,
                    missing_reason=reason,
                )
            )
            continue
        mv = round(shares * float(mark), 2)
        mv_sum += mv
        rows.append(
            HoldingMarkRow(
                code=code,
                name=str(h.get("name") or code),
                shares=shares,
                mark_price=round(float(mark), 4),
                market_value=mv,
                weight_pct=None,
            )
        )
    return round(mv_sum, 2), rows, missing


def book_total_cost_basis(portfolio: dict[str, Any]) -> Optional[float]:
    cash = float(portfolio.get("cash") or 0)
    cost_mv = 0.0
    for h in portfolio.get("holdings") or []:
        shares = int(h.get("shares") or 0)
        cost = h.get("cost")
        if shares <= 0 or cost is None:
            continue
        cost_mv += shares * float(cost)
    return round(cash + cost_mv, 2)


def compute_market_value_total(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
) -> float:
    cash = float(portfolio.get("cash") or 0)
    stock_mv, _, _ = stock_market_value(portfolio, enriched)
    return round(cash + stock_mv, 2)


def attach_weights(
    holdings: list[HoldingMarkRow],
    *,
    total: float,
    cash: float,
) -> None:
    if total <= 0:
        return
    for row in holdings:
        if row.market_value is not None:
            row.weight_pct = round(row.market_value / total * 100.0, 2)


def build_market_value_snapshot(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    *,
    as_of: str = "",
) -> MarketValueSnapshot:
    cash = float(portfolio.get("cash") or 0)
    stock_mv, holding_rows, missing = stock_market_value(portfolio, enriched)
    mtm_total = round(cash + stock_mv, 2)
    stored = portfolio.get("total")
    book_stored = round(float(stored), 2) if stored is not None else None
    book_cost = book_total_cost_basis(portfolio)
    gap = round(book_stored - mtm_total, 2) if book_stored is not None else None
    cash_w = round(cash / mtm_total * 100.0, 2) if mtm_total > 0 else None
    attach_weights(holding_rows, total=mtm_total, cash=cash)
    notes: list[str] = []
    if gap is not None and abs(gap) >= 0.01:
        notes.append(
            f"账面 total ¥{book_stored:,.2f} vs 市值法 ¥{mtm_total:,.2f}，差额 ¥{gap:+,.2f}（只报告）"
        )
    if missing:
        notes.append("部分持仓无价：" + "；".join(missing[:6]))
    return MarketValueSnapshot(
        as_of=as_of,
        cash=cash,
        stock_market_value=stock_mv,
        market_value_total=mtm_total,
        book_total_stored=book_stored,
        book_total_cost=book_cost,
        book_vs_market_gap=gap,
        cash_weight_pct=cash_w,
        holdings=holding_rows,
        missing_marks=missing,
        notes=notes,
    )


def lifetime_drawdown_pct(
    current_mtm_total: float,
    historical_close_totals: Optional[list[float]] = None,
    *,
    legacy_peak: float = LEGACY_BOOK_PEAK_NAV,
) -> dict[str, Any]:
    """Drawdown vs running peak; legacy_peak seeds pre-TASK-13 book peak without rewriting history."""
    peak = float(legacy_peak)
    peak_source = "legacy_book_peak_record"
    for raw in historical_close_totals or []:
        try:
            v = float(raw)
        except (TypeError, ValueError):
            continue
        if v > peak:
            peak = v
            peak_source = "historical_close_series"
    if current_mtm_total >= peak:
        dd = 0.0
    elif peak > 0:
        dd = round((peak - current_mtm_total) / peak * 100.0, 2)
    else:
        dd = None
    return {
        "peak_nav": round(peak, 2),
        "peak_nav_source": peak_source,
        "legacy_book_peak_nav": legacy_peak,
        "legacy_book_peak_note": "旧口径历史高点记录；不重写 SQLite/manifest 收盘序列",
        "current_mtm_total": round(current_mtm_total, 2),
        "drawdown_pct": dd,
    }


def reconcile_book_vs_market(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Read-only gap for ledger-reconcile / ops (no portfolio writes)."""
    snap = build_market_value_snapshot(portfolio, enriched)
    return {
        "market_value_total": snap.market_value_total,
        "book_total_stored": snap.book_total_stored,
        "book_total_cost_basis": snap.book_total_cost,
        "book_vs_market_gap": snap.book_vs_market_gap,
        "stock_market_value": snap.stock_market_value,
        "cash": snap.cash,
        "missing_marks": snap.missing_marks,
    }