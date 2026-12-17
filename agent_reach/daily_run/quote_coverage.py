# -*- coding: utf-8 -*-
"""Portfolio-level D1 quote + D4 technicals coverage (decoupled health scoring).

Coverage口径（TASK-18）:
- 分母：合并持仓 + 观察池（各 code 去重一次）。
- 小池容差：当 symbol_count <= 6 时，允许至多 1 只缺 live quote。
- 阈值：data_audit_cfg 的 min_quote_coverage_pct（默认 0.8；harness 可至 0.85）。
"""

from __future__ import annotations

from typing import Any, Optional

from agent_reach.daily_run.data_audit_policy import data_audit_cfg
from agent_reach.daily_run.quote_fetch import QuoteFetchResult, normalize_code

SMALL_POOL_MAX_SYMBOLS = 6
SMALL_POOL_ALLOWED_MISSING = 1
from agent_reach.daily_run.symbols import build_enriched_symbols, portfolio_from_snapshot


def _merged_portfolio_rows(portfolio: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for bucket in ("holdings", "watchlist"):
        for row in portfolio.get(bucket) or []:
            code = normalize_code(str(row.get("code") or ""))
            if not code or code in seen:
                continue
            seen.add(code)
            rows.append(dict(row))
    return rows


def holding_close_mark_price(
    row: dict[str, Any],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
    *,
    prefer_keys: Optional[tuple[str, ...]] = None,
) -> Optional[float]:
    """Validated close for holdings tables (week_end / close / live mark — never raw cost)."""
    enriched = enriched or {}
    code = normalize_code(str(row.get("code") or ""))
    merged_base = {**row, **enriched.get(code, {})}
    keys = prefer_keys or ("week_end_price", "close_price", "price")
    _HISTORICAL_PRICE_KEYS = frozenset({"week_end_price", "close_price", "week_start_price"})
    for key in keys:
        raw = merged_base.get(key)
        if raw is None:
            continue
        probe = {**merged_base, "price": raw}
        if key in _HISTORICAL_PRICE_KEYS:
            probe.pop("quote_source", None)
            probe.pop("source", None)
            probe.pop("change_pct", None)
        mark = mark_price_from_row(probe, {})
        if mark is not None:
            return mark
    return mark_price_from_row(row, enriched)


def mark_price_from_row(
    row: dict[str, Any],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
) -> Optional[float]:
    """Mark/close price for P&L and display — never treat cost or cost_fallback as a quote."""
    enriched = enriched or {}
    if not symbol_has_live_quote(row, enriched):
        return None
    code = normalize_code(str(row.get("code") or ""))
    merged = {**row, **enriched.get(code, {})}
    price = merged.get("price")
    if price is None:
        return None
    try:
        return float(price)
    except (TypeError, ValueError):
        return None


def symbol_has_live_quote(row: dict[str, Any], enriched: dict[str, dict[str, Any]]) -> bool:
    """D1 live mark — ma20 / AKShare hist absence must not affect this."""
    code = normalize_code(str(row.get("code") or ""))
    merged = {**row, **enriched.get(code, {})}
    price = merged.get("price")
    if price is None:
        return False
    cost = merged.get("cost")
    if cost is not None and float(cost) == float(price):
        # Never treat average cost as a live mark, even if a stale row still carries
        # a named quote_source (regression: 海能达/京东方 台账收盘=成本 on Feishu).
        return False
    source = str(merged.get("quote_source") or merged.get("source") or "").strip()
    if source and source not in {"cost_fallback"}:
        return True
    if merged.get("change_pct") is not None:
        return True
    return True


def _min_technicals_coverage_pct(settings: Optional[dict[str, Any]]) -> float:
    audit = data_audit_cfg(settings or {})
    raw = audit.get("min_technicals_coverage_pct")
    if raw is None:
        return 0.5
    return float(raw)


def symbol_has_technicals(row: dict[str, Any], enriched: dict[str, dict[str, Any]]) -> bool:
    """D4 technicals — akshare hist failure can still pass via xueqiu / portfolio fallback."""
    code = normalize_code(str(row.get("code") or ""))
    merged = {**row, **enriched.get(code, {})}
    ma20 = merged.get("ma20")
    if ma20 is None:
        return False
    try:
        return float(ma20) > 0
    except (TypeError, ValueError):
        return False


def portfolio_technicals_coverage(
    portfolio: dict[str, Any],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Coverage over merged holdings + watchlist for ma20 / D4 (independent of D1 quote coverage)."""
    pf = portfolio or {}
    enriched = enriched if enriched is not None else build_enriched_symbols({"portfolio": pf})
    rows = _merged_portfolio_rows(pf)
    threshold_pct = round(_min_technicals_coverage_pct(settings) * 100, 1)
    if not rows:
        return {
            "symbol_count": 0,
            "technicals_count": 0,
            "coverage_pct": 100.0,
            "missing_codes": [],
            "below_threshold": False,
            "threshold_pct": threshold_pct,
        }

    missing: list[str] = []
    hit = 0
    for row in rows:
        code = normalize_code(str(row.get("code") or ""))
        if symbol_has_technicals(row, enriched):
            hit += 1
        else:
            missing.append(code)

    total = len(rows)
    pct = round(hit / total * 100, 1)
    return {
        "symbol_count": total,
        "technicals_count": hit,
        "coverage_pct": pct,
        "missing_codes": missing,
        "below_threshold": pct < threshold_pct,
        "threshold_pct": threshold_pct,
    }


def portfolio_technicals_coverage_for_snapshot(
    snapshot: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    pf = portfolio_from_snapshot(snapshot)
    enriched = build_enriched_symbols(snapshot, settings=settings)
    return portfolio_technicals_coverage(pf, enriched, settings=settings)


def portfolio_coverage_health(
    snapshot: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Split D1 quote vs D4 technicals; only quote gates blocking audit."""
    quote = portfolio_quote_coverage_for_snapshot(snapshot, settings=settings)
    technicals = portfolio_technicals_coverage_for_snapshot(snapshot, settings=settings)
    return {
        "quote": quote,
        "technicals": technicals,
        "quote_healthy": not quote.get("below_threshold"),
        "technicals_healthy": not technicals.get("below_threshold"),
        "blocking_ok": not quote.get("below_threshold"),
    }


def build_technicals_fetch_meta(
    snapshot: dict[str, Any],
    *,
    akshare_errors: Optional[dict[str, str]] = None,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """D4 manifest meta — akshare hist failures stay off quote_fetch.errors."""
    cov = portfolio_technicals_coverage_for_snapshot(snapshot, settings=settings)
    enriched = build_enriched_symbols(snapshot, settings=settings)
    sources_used: list[str] = []
    for row in enriched.values():
        src = str(row.get("technicals_source") or "").strip()
        if src and src not in sources_used:
            sources_used.append(src)
    errors = dict(akshare_errors or {})
    meta: dict[str, Any] = {
        "sources_used": sources_used,
        "coverage_pct": cov.get("coverage_pct"),
        "portfolio_coverage_pct": cov.get("coverage_pct"),
        "portfolio_missing_codes": list(cov.get("missing_codes") or []),
        "below_threshold": cov.get("below_threshold"),
        "errors": errors,
        "akshare_failed_codes": sorted(errors.keys()),
    }
    if errors:
        meta["akshare_degraded"] = True
    return meta


def portfolio_quote_coverage(
    portfolio: dict[str, Any],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Coverage over merged holdings + watchlist (non-held watchlist included once)."""
    pf = portfolio or {}
    enriched = enriched if enriched is not None else build_enriched_symbols({"portfolio": pf})
    rows = _merged_portfolio_rows(pf)
    if not rows:
        return {
            "symbol_count": 0,
            "quoted_count": 0,
            "coverage_pct": 100.0,
            "missing_codes": [],
            "below_threshold": False,
            "threshold_pct": round(float(data_audit_cfg(settings or {}).get("min_quote_coverage_pct", 0.8)) * 100, 1),
        }

    missing: list[str] = []
    quoted = 0
    for row in rows:
        code = normalize_code(str(row.get("code") or ""))
        if symbol_has_live_quote(row, enriched):
            quoted += 1
        else:
            missing.append(code)

    total = len(rows)
    pct = round(quoted / total * 100, 1)
    min_cov_ratio = float(data_audit_cfg(settings or {}).get("min_quote_coverage_pct", 0.8))
    threshold_pct = round(min_cov_ratio * 100, 1)
    small_pool_relief = (
        total <= SMALL_POOL_MAX_SYMBOLS and len(missing) <= SMALL_POOL_ALLOWED_MISSING
    )
    below = (pct < threshold_pct) and not small_pool_relief
    return {
        "symbol_count": total,
        "quoted_count": quoted,
        "coverage_pct": pct,
        "missing_codes": missing,
        "below_threshold": below,
        "threshold_pct": threshold_pct,
        "min_quote_coverage_ratio": min_cov_ratio,
        "coverage_mode": "small_pool_allow_one_missing" if small_pool_relief else "ratio",
        "small_pool_relief": small_pool_relief,
        "allowed_missing": SMALL_POOL_ALLOWED_MISSING if total <= SMALL_POOL_MAX_SYMBOLS else 0,
    }


def portfolio_quote_coverage_for_snapshot(
    snapshot: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    pf = portfolio_from_snapshot(snapshot)
    enriched = build_enriched_symbols(snapshot)
    return portfolio_quote_coverage(pf, enriched, settings=settings)


def enrich_quote_fetch_meta(
    meta: dict[str, Any],
    fetch_res: QuoteFetchResult,
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Attach primary vs fallback source markers for manifest visibility."""
    cfg = settings or {}
    from agent_reach.daily_run.quote_fetch import DEFAULT_QUOTE_SOURCES

    order = (cfg.get("quote_fetch") or {}).get("sources") or list(DEFAULT_QUOTE_SOURCES)
    primary = str(order[0]) if order else "eastmoney"
    sources_used = list(meta.get("sources_used") or fetch_res.sources_used or [])
    fallback_sources = [s for s in sources_used if s and s != primary]
    per_code_sources: dict[str, str] = {}
    fallback_codes: list[str] = []
    for code, row in (fetch_res.quotes or {}).items():
        src = str(row.get("source") or row.get("quote_source") or "").strip()
        if src:
            per_code_sources[normalize_code(code)] = src
            if src != primary:
                fallback_codes.append(normalize_code(code))

    out = dict(meta)
    out["primary_source"] = primary
    out["fallback_used"] = bool(fallback_sources or fallback_codes)
    out["fallback_sources"] = list(dict.fromkeys(fallback_sources + [s for s in per_code_sources.values() if s != primary]))
    if fallback_codes:
        out["fallback_codes"] = list(dict.fromkeys(fallback_codes))
    if per_code_sources:
        out["per_code_sources"] = per_code_sources
    return out


def quote_primary_source(settings: Optional[dict[str, Any]] = None) -> str:
    cfg = settings or {}
    from agent_reach.daily_run.quote_fetch import DEFAULT_QUOTE_SOURCES

    order = (cfg.get("quote_fetch") or {}).get("sources") or list(DEFAULT_QUOTE_SOURCES)
    return str(order[0]) if order else "eastmoney"


def row_quote_source(row: dict[str, Any]) -> str:
    return str(row.get("quote_source") or row.get("source") or "").strip()


def tag_snapshot_quote_fallbacks(
    snapshot: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Per-row eastmoney_fallback when D1 primary is eastmoney but quote came elsewhere."""
    quote_meta = dict(snapshot.get("quote_fetch") or {})
    primary = str(quote_meta.get("primary_source") or quote_primary_source(settings))
    has_eastmoney_fallback = False

    def _tag_row(row: dict[str, Any]) -> None:
        nonlocal has_eastmoney_fallback
        src = row_quote_source(row)
        if primary == "eastmoney" and src and src not in {"eastmoney", "cost_fallback"}:
            row["eastmoney_fallback"] = True
            has_eastmoney_fallback = True
        else:
            row.pop("eastmoney_fallback", None)

    for row in (snapshot.get("portfolio") or {}).get("holdings") or []:
        if isinstance(row, dict):
            _tag_row(row)
    for row in snapshot.get("watchlist") or []:
        if isinstance(row, dict):
            _tag_row(row)

    if primary == "eastmoney":
        snapshot["has_eastmoney_fallback"] = has_eastmoney_fallback
    else:
        snapshot.pop("has_eastmoney_fallback", None)

    code = normalize_code(str(snapshot.get("code") or ""))
    if code:
        for block in (
            (snapshot.get("portfolio") or {}).get("holdings") or [],
            snapshot.get("watchlist") or [],
        ):
            for row in block:
                if not isinstance(row, dict):
                    continue
                if normalize_code(str(row.get("code", ""))) == code:
                    src = row_quote_source(row)
                    if src:
                        snapshot["quote_source"] = src
                    break
            else:
                continue
            break
    return snapshot


def _format_missing_codes_sample(missing: list[str], *, limit: int = 5) -> str:
    codes = [str(c) for c in missing if c]
    if not codes:
        return ""
    sample = ", ".join(codes[:limit])
    if len(codes) > limit:
        sample += f" 等{len(codes)}只"
    return sample


def format_portfolio_technicals_coverage_warning(coverage: dict[str, Any]) -> Optional[str]:
    if not coverage or int(coverage.get("symbol_count") or 0) <= 0:
        return None
    pct = float(coverage.get("coverage_pct") or 0)
    hit = int(coverage.get("technicals_count") or 0)
    total = int(coverage.get("symbol_count") or 0)
    threshold = float(coverage.get("threshold_pct") or 50)
    line = f"**技术面覆盖：** {hit}/{total}（{pct:.1f}%）"
    if coverage.get("below_threshold"):
        line += f"，低于阈值 {threshold:.0f}% ⚠️"
    missing = coverage.get("missing_codes") or []
    if missing and coverage.get("below_threshold"):
        sample = ", ".join(missing[:5])
        if len(missing) > 5:
            sample += f" 等{len(missing)}只"
        line += f"（缺 ma20：{sample}）"
    return line


def format_portfolio_quote_coverage_warning(coverage: dict[str, Any]) -> Optional[str]:
    if not coverage or int(coverage.get("symbol_count") or 0) <= 0:
        return None
    pct = float(coverage.get("coverage_pct") or 0)
    quoted = int(coverage.get("quoted_count") or 0)
    total = int(coverage.get("symbol_count") or 0)
    threshold = float(coverage.get("threshold_pct") or 80)
    missing = list(coverage.get("missing_codes") or [])
    below = bool(coverage.get("below_threshold"))
    line = f"**行情覆盖：** {quoted}/{total}（{pct:.1f}%）"
    if below:
        line += f"，低于阈值 {threshold:.0f}% ⚠️"
    elif missing:
        line += " ⚠️"
    missing_sample = _format_missing_codes_sample(missing)
    if missing_sample:
        line += f"（缺报价：{missing_sample}）"
    return line


def format_portfolio_quote_coverage_note(coverage: dict[str, Any]) -> Optional[str]:
    line = format_portfolio_quote_coverage_warning(coverage)
    if not line:
        return None
    return line.replace("**", "")


def portfolio_quote_coverage_executive_anomaly(coverage: dict[str, Any]) -> Optional[str]:
    """One-line Feishu Executive anomaly for merged holdings + watchlist quote gaps."""
    if not coverage or int(coverage.get("symbol_count") or 0) <= 0:
        return None
    quoted = int(coverage.get("quoted_count") or 0)
    total = int(coverage.get("symbol_count") or 0)
    pct = float(coverage.get("coverage_pct") or 0)
    threshold = float(coverage.get("threshold_pct") or 80)
    missing = list(coverage.get("missing_codes") or [])
    if not coverage.get("below_threshold") and not missing:
        return None
    base = f"组合行情覆盖 {quoted}/{total}（{pct:.1f}%）"
    if coverage.get("below_threshold"):
        base += f"，低于阈值 {threshold:.0f}%"
    missing_sample = _format_missing_codes_sample(missing, limit=3)
    if missing_sample:
        base += f"；缺 {missing_sample}"
    return base
