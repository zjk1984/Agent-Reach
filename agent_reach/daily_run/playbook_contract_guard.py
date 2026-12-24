# -*- coding: utf-8
"""Playbook contract guards: morning handoff + settings → buy/sell apply blocks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional

from agent_reach.daily_run.snapshot_builder import _normalize_code


@dataclass(frozen=True)
class PlaybookBlock:
    reason: str
    block_kind: str


@dataclass(frozen=True)
class PlaybookBuySizeResult:
    """Outcome of playbook headroom sizing (may downsize requested shares)."""

    shares: int
    block: Optional[PlaybookBlock]
    downsized: bool = False
    requested_shares: int = 0
    cap_reason: Optional[str] = None


def finance_close_risk_policy(settings: Optional[dict[str, Any]] = None) -> dict[str, float]:
    fc = dict((settings or {}).get("finance_close") or {})
    return {
        "max_position_pct": float(fc.get("max_position_pct", 35)),
        "min_cash_pct": float(fc.get("min_cash_pct", 5)),
        "max_gross_exposure_pct": float(fc.get("max_gross_exposure_pct", 100)),
    }


def auto_total_stock_weight_cap_pct(settings: Optional[dict[str, Any]] = None) -> float:
    """Strictest total stock weight cap from Jack risk framework (no playbook override)."""
    pol = finance_close_risk_policy(settings)
    caps = [100.0 - pol["min_cash_pct"], pol["max_gross_exposure_pct"]]
    return min(caps)


def effective_total_stock_weight_cap_pct(settings: Optional[dict[str, Any]] = None) -> float:
    """Effective cap: explicit playbook cap or auto; explicit must be validated ≤ auto."""
    raw = dict((settings or {}).get("playbook_contract") or {})
    auto = auto_total_stock_weight_cap_pct(settings)
    explicit = raw.get("total_stock_weight_cap_pct")
    if explicit is None:
        return auto
    try:
        value = float(explicit)
    except (TypeError, ValueError):
        return auto
    return value


def playbook_contract_cfg(settings: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    raw = dict((settings or {}).get("playbook_contract") or {})
    symbols = dict(raw.get("symbols") or {})
    explicit_cap = raw.get("total_stock_weight_cap_pct")
    cap_explicit_set = explicit_cap is not None
    return {
        "enabled": raw.get("enabled", True) is not False,
        "require_morning_handoff": raw.get("require_morning_handoff", True) is not False,
        "morning_handoff_close_fallback": raw.get("morning_handoff_close_fallback", False) is True,
        "total_stock_weight_cap_pct": effective_total_stock_weight_cap_pct(settings),
        "total_stock_weight_cap_pct_explicit": (
            float(explicit_cap) if cap_explicit_set else None
        ),
        "total_stock_weight_cap_auto_pct": auto_total_stock_weight_cap_pct(settings),
        "target_tolerance_pp": float(raw.get("target_tolerance_pp") or 2.0),
        "watchlist_first_buy_enabled": raw.get("watchlist_first_buy_enabled", True) is not False,
        "watchlist_first_buy_pct": float(raw.get("watchlist_first_buy_pct") or 3.0),
        "deploy_ratio_effective_doc": str(
            raw.get("deploy_ratio_effective_doc")
            or (
                "Jack red line: position.deploy_ratio effective 0.25; "
                "playbook_contract does not relax deploy sizing."
            )
        ),
        "symbols": symbols,
        "hard_stop_prices": {
            _normalize_code(str(k)): float(v)
            for k, v in (raw.get("hard_stop_prices") or {}).items()
            if str(k).strip()
        },
        "block_add_operations": tuple(
            str(x) for x in (raw.get("block_add_operations") or ["持有", "观望"])
        ),
    }


def playbook_contract_enabled(settings: Optional[dict[str, Any]] = None) -> bool:
    return playbook_contract_cfg(settings)["enabled"]


def _playbook_handoff_loaded(settings: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    import os

    if os.environ.get("PYTEST_CURRENT_TEST"):
        flag = os.environ.get("AGENT_REACH_PLAYBOOK_USE_HANDOFF", "").strip().lower()
        if flag not in ("1", "true", "yes"):
            return None
    cfg = playbook_contract_cfg(settings)
    try:
        from agent_reach.daily_run.close_morning_handoff import (
            load_close_handoff,
            load_morning_handoff,
            playbook_handoff_from_close,
        )

        morning = load_morning_handoff()
        if morning:
            return morning
        if not cfg["morning_handoff_close_fallback"]:
            return None
        close = load_close_handoff(settings=settings)
        if not close:
            return None
        adapted = playbook_handoff_from_close(close)
        if not adapted.get("action_checklist"):
            return None
        return adapted
    except Exception:
        return None


def playbook_contract_active(settings: Optional[dict[str, Any]] = None) -> bool:
    """Guard is on when enabled and (optionally) today's morning handoff exists."""
    cfg = playbook_contract_cfg(settings)
    if not cfg["enabled"]:
        return False
    if cfg["require_morning_handoff"] and not _playbook_handoff_loaded(settings):
        return False
    return True


def _parse_weight_from_label(text: str) -> Optional[float]:
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", str(text or ""))
    if not match:
        return None
    try:
        return float(match.group(1))
    except (TypeError, ValueError):
        return None


def _morning_contract_row(code: str, settings: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    handoff = _playbook_handoff_loaded(settings)
    if not handoff:
        return None
    norm = _normalize_code(code)
    for row in handoff.get("action_checklist") or []:
        if not isinstance(row, dict):
            continue
        if _normalize_code(str(row.get("code") or "")) == norm:
            return row
    return None


def resolve_symbol_contract(
    code: str,
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Merge static settings symbol rules with today's morning handoff row."""
    cfg = playbook_contract_cfg(settings)
    norm = _normalize_code(code)
    static = dict(cfg["symbols"].get(norm) or cfg["symbols"].get(code) or {})
    row = _morning_contract_row(norm, settings) or {}

    operation = str(row.get("operation") or static.get("operation") or "").strip()
    target_weight = row.get("target_weight_pct")
    if target_weight is None:
        target_weight = static.get("target_weight_pct")
    if target_weight is None:
        target_weight = _parse_weight_from_label(str(row.get("target_position") or ""))
    if target_weight is None:
        target_weight = _parse_weight_from_label(str(static.get("target_position") or ""))

    min_weight = static.get("min_weight_pct")
    max_weight = static.get("max_weight_pct")
    block_add = static.get("block_add")
    if block_add is None and operation in cfg["block_add_operations"]:
        block_add = True
    if block_add is None:
        block_add = False

    return {
        "code": norm,
        "operation": operation,
        "target_weight_pct": _optional_float(target_weight),
        "min_weight_pct": _optional_float(min_weight),
        "max_weight_pct": _optional_float(max_weight),
        "block_add": bool(block_add),
        "hard_stop_price": cfg["hard_stop_prices"].get(norm),
    }


def resolve_single_name_weight_ceiling_pct(
    contract: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> float:
    """Playbook tier ceiling capped by finance_close.max_position_pct (Jack 35% hard line)."""
    cfg = playbook_contract_cfg(settings)
    finance_max = finance_close_risk_policy(settings)["max_position_pct"]
    tol = cfg["target_tolerance_pp"]
    ceiling = contract.get("max_weight_pct")
    if ceiling is None and contract.get("target_weight_pct") is not None:
        ceiling = float(contract["target_weight_pct"]) + tol
    if ceiling is None:
        return finance_max
    return min(float(ceiling), finance_max)


def _optional_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _portfolio_total(portfolio: dict[str, Any]) -> float:
    from agent_reach.daily_run.morning_cards import _portfolio_total as total_fn

    return float(total_fn(portfolio) or 0.0)


def stock_weight_pct(portfolio: dict[str, Any]) -> float:
    total = _portfolio_total(portfolio)
    if total <= 0:
        return 0.0
    mv = 0.0
    for row in portfolio.get("holdings") or []:
        if not isinstance(row, dict):
            continue
        shares = int(row.get("shares") or 0)
        price = row.get("price") or row.get("cost")
        if shares <= 0 or price is None:
            continue
        try:
            mv += shares * float(price)
        except (TypeError, ValueError):
            continue
    return round(mv / total * 100.0, 2)


def holding_weight_pct(
    portfolio: dict[str, Any],
    code: str,
    *,
    price_override: Optional[float] = None,
) -> Optional[float]:
    norm = _normalize_code(code)
    for row in portfolio.get("holdings") or []:
        if _normalize_code(str(row.get("code") or "")) != norm:
            continue
        holding = dict(row)
        if price_override is not None:
            holding["price"] = price_override
        from agent_reach.daily_run.morning_cards import _holding_weight_pct

        return _holding_weight_pct(holding, portfolio)
    return 0.0


def _resolve_watchlist_rows(
    portfolio: dict[str, Any],
    snapshot: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Watchlist lives on snapshot root; portfolio sub-dict often omits it."""
    rows = list(portfolio.get("watchlist") or [])
    if rows:
        return rows
    if snapshot:
        return list(snapshot.get("watchlist") or [])
    return []


def watchlist_pool_codes(
    portfolio: dict[str, Any],
    snapshot: Optional[dict[str, Any]] = None,
) -> list[str]:
    codes: list[str] = []
    for row in _resolve_watchlist_rows(portfolio, snapshot):
        if not isinstance(row, dict):
            continue
        code = _normalize_code(str(row.get("code") or ""))
        if code:
            codes.append(code)
    return codes


def _estimate_buy_shares(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    settings: dict[str, Any],
    *,
    code: str,
    cash_limit_bypass: bool = False,
    max_position_pct_override: Optional[float] = None,
) -> int:
    from agent_reach.daily_run.portfolio_manager import simulate_buy_analysis

    analysis = simulate_buy_analysis(
        portfolio,
        enriched,
        settings,
        prefer_code=code,
        cash_limit_bypass=cash_limit_bypass,
        max_position_pct_override=max_position_pct_override,
    )
    shares = int(analysis.get("buy_shares") or 0)
    if shares > 0:
        return shares
    return 0


def _buy_deployable_cash(
    portfolio: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    settings: dict[str, Any],
    *,
    cash_limit_bypass: bool,
) -> float:
    from agent_reach.daily_run.portfolio_manager import _buy_budget_context

    holdings = list(portfolio.get("holdings") or [])
    ctx = _buy_budget_context(
        portfolio,
        enriched,
        settings,
        holdings,
        cash_limit_bypass=cash_limit_bypass,
    )
    if not isinstance(ctx, tuple):
        return 0.0
    _total, _cash, deployable, _min_deploy, _min_ratio, _comm = ctx
    return max(0.0, float(deployable))


def playbook_contract_cap_buy_shares(
    *,
    settings: dict[str, Any],
    portfolio: dict[str, Any],
    snapshot: Optional[dict[str, Any]],
    enriched: dict[str, dict[str, Any]],
    code: str,
    requested_shares: int,
    price: float,
    cash_limit_bypass: bool = False,
    max_position_pct_override: Optional[float] = None,
    session_active: bool = True,
) -> PlaybookBuySizeResult:
    """Shrink buy to playbook / risk headroom; block only when < one min lot."""
    from agent_reach.daily_run.portfolio_manager import _min_lot, _round_lot
    from agent_reach.daily_run.harness_policy import friction_commission_rate_default

    norm = _normalize_code(code)
    requested = max(0, int(requested_shares))
    if requested <= 0 or price <= 0:
        return PlaybookBuySizeResult(
            shares=0,
            block=None,
            requested_shares=requested,
        )

    min_lot = _min_lot(norm)
    commission_rate = friction_commission_rate_default(settings)
    requested_gross = requested * price

    deployable = _buy_deployable_cash(
        portfolio,
        enriched,
        settings,
        cash_limit_bypass=cash_limit_bypass,
    )
    cash_cap_gross = deployable / (1.0 + commission_rate) if deployable > 0 else 0.0

    limits_gross = [requested_gross, cash_cap_gross]
    cap_bits: list[str] = []

    total = _portfolio_total(portfolio)
    if total > 0 and session_active and playbook_contract_enabled(settings):
        cfg = playbook_contract_cfg(settings)
        cap_pct = cfg["total_stock_weight_cap_pct"]
        current_stock = stock_weight_pct(portfolio)
        if current_stock < cap_pct - 1e-6:
            headroom = total * (cap_pct - current_stock) / 100.0
            limits_gross.append(max(0.0, headroom))
            if headroom < requested_gross - 1e-6:
                cap_bits.append(f"总仓 headroom ¥{headroom:,.0f}")

        contract = resolve_symbol_contract(norm, settings=settings)
        ceiling = resolve_single_name_weight_ceiling_pct(contract, settings=settings)
        cur_w = holding_weight_pct(portfolio, norm, price_override=price) or 0.0
        if cur_w < ceiling - 1e-6:
            name_headroom = total * (ceiling - cur_w) / 100.0
            limits_gross.append(max(0.0, name_headroom))
            if name_headroom < requested_gross - 1e-6:
                cap_bits.append(f"单票 headroom ¥{name_headroom:,.0f}")

        if max_position_pct_override is None:
            finance_max = finance_close_risk_policy(settings)["max_position_pct"]
            if cur_w < finance_max - 1e-6:
                hard_headroom = total * (finance_max - cur_w) / 100.0
                limits_gross.append(max(0.0, hard_headroom))

    executable_gross = max(0.0, min(limits_gross))
    capped_shares = _round_lot(norm, int((executable_gross + 1e-6) / price))
    downsized = capped_shares < requested and capped_shares > 0

    if capped_shares < min_lot:
        detail = "；".join(cap_bits) if cap_bits else f"可执行约 ¥{executable_gross:,.0f}"
        reason = (
            f"Playbook 契约：{norm} 按风险/契约 headroom 折算不足一手"
            f"（请求 {requested} 股，{detail}）"
        )
        return PlaybookBuySizeResult(
            shares=0,
            block=PlaybookBlock(reason=reason, block_kind="playbook_headroom_lot"),
            downsized=False,
            requested_shares=requested,
            cap_reason=detail,
        )

    return PlaybookBuySizeResult(
        shares=capped_shares,
        block=None,
        downsized=downsized,
        requested_shares=requested,
        cap_reason="; ".join(cap_bits) if downsized else None,
    )


def _project_weight_after_trade(
    portfolio: dict[str, Any],
    *,
    code: str,
    price: float,
    delta_shares: int,
) -> Optional[float]:
    total = _portfolio_total(portfolio)
    if total <= 0 or price <= 0:
        return None
    norm = _normalize_code(code)
    current_shares = 0
    other_mv = 0.0
    for row in portfolio.get("holdings") or []:
        if not isinstance(row, dict):
            continue
        shares = int(row.get("shares") or 0)
        px = row.get("price") or row.get("cost") or 0
        try:
            px_f = float(px)
        except (TypeError, ValueError):
            continue
        if _normalize_code(str(row.get("code") or "")) == norm:
            current_shares = shares
        else:
            other_mv += shares * px_f
    new_shares = max(0, current_shares + delta_shares)
    new_total = total  # approximate: cash/stock shift within same NAV
    new_mv = other_mv + new_shares * price
    return round(new_mv / new_total * 100.0, 2) if new_total > 0 else None


def playbook_contract_buy_block(
    *,
    settings: dict[str, Any],
    portfolio: dict[str, Any],
    snapshot: dict[str, Any],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
    code: str,
    cash_limit_bypass: bool = False,
    max_position_pct_override: Optional[float] = None,
) -> Optional[PlaybookBlock]:
    if not playbook_contract_enabled(settings):
        return None

    norm = _normalize_code(code)
    contract = resolve_symbol_contract(norm, settings=settings)
    session_active = playbook_contract_active(settings)

    from agent_reach.daily_run.portfolio_manager import _symbol_is_holding

    is_holding = _symbol_is_holding(norm, portfolio)
    pool = watchlist_pool_codes(portfolio, snapshot)
    in_watchlist = norm in pool

    if session_active:
        if not is_holding and not pool:
            return PlaybookBlock(
                reason="Playbook 契约：观察池为空或不可用，禁止新建仓（fail-closed）",
                block_kind="playbook_empty_pool",
            )
        if not is_holding and not in_watchlist:
            return PlaybookBlock(
                reason=f"Playbook 契约：{norm} 非观察池标的，禁止新建仓",
                block_kind="playbook_no_add",
            )

        if is_holding and contract["block_add"]:
            return PlaybookBlock(
                reason=(
                    f"Playbook 契约：{norm} 今日计划「{contract['operation'] or '持有'}」，"
                    "禁止加仓"
                ),
                block_kind="playbook_no_add",
            )

    if not enriched:
        from agent_reach.daily_run.symbols import build_enriched_symbols

        enriched = build_enriched_symbols(snapshot)

    price_raw = (enriched.get(norm) or {}).get("price") or snapshot.get("price")
    try:
        price = float(price_raw)
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None

    buy_shares = _estimate_buy_shares(
        portfolio,
        enriched,
        settings,
        code=norm,
        cash_limit_bypass=cash_limit_bypass,
        max_position_pct_override=max_position_pct_override,
    )
    if buy_shares <= 0:
        return None

    size = playbook_contract_cap_buy_shares(
        settings=settings,
        portfolio=portfolio,
        snapshot=snapshot,
        enriched=enriched,
        code=norm,
        requested_shares=buy_shares,
        price=price,
        cash_limit_bypass=cash_limit_bypass,
        max_position_pct_override=max_position_pct_override,
        session_active=session_active,
    )
    if size.block:
        return size.block

    return None


def playbook_contract_sell_block(
    *,
    settings: dict[str, Any],
    portfolio: dict[str, Any],
    snapshot: dict[str, Any],
    code: str,
    sell_shares: int,
    sell_kind: Optional[str] = None,
    price: Optional[float] = None,
) -> Optional[PlaybookBlock]:
    if not playbook_contract_enabled(settings):
        return None
    if sell_shares <= 0:
        return None
    if sell_kind not in (None, "defensive_trim", "partial_sell", "upper_band_trim"):
        return None

    norm = _normalize_code(code)
    contract = resolve_symbol_contract(norm, settings=settings)
    floor = contract.get("min_weight_pct")
    if floor is None:
        return None

    if price is None:
        price = _optional_float(snapshot.get("price"))
    if price is None or price <= 0:
        return None

    hard_stop = contract.get("hard_stop_price")
    if hard_stop is not None and price <= float(hard_stop):
        return None

    post_weight = _project_weight_after_trade(
        portfolio,
        code=norm,
        price=price,
        delta_shares=-sell_shares,
    )
    if post_weight is not None and post_weight + 0.05 < float(floor):
        return PlaybookBlock(
            reason=(
                f"Playbook 契约：{norm} 卖后权重预计 {post_weight:.1f}%"
                f" < 下限 {float(floor):.1f}%（硬止损 {hard_stop or '—'} 除外）"
            ),
            block_kind="playbook_weight_floor",
        )
    return None


def playbook_contract_buy_block_reason(
    *,
    settings: dict[str, Any],
    portfolio: dict[str, Any],
    snapshot: dict[str, Any],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
    code: str,
    cash_limit_bypass: bool = False,
    max_position_pct_override: Optional[float] = None,
) -> Optional[str]:
    block = playbook_contract_buy_block(
        settings=settings,
        portfolio=portfolio,
        snapshot=snapshot,
        enriched=enriched,
        code=code,
        cash_limit_bypass=cash_limit_bypass,
        max_position_pct_override=max_position_pct_override,
    )
    return block.reason if block else None


def estimate_defensive_trim_sell_shares(
    portfolio: dict[str, Any],
    code: str,
    settings: dict[str, Any],
    *,
    sell_ratio_override: Optional[float] = None,
) -> int:
    """Rough share count for playbook floor precheck (matches ~memory_sell_ratio trim)."""
    from agent_reach.daily_run.defensive_trim_guards import defensive_trim_cfg

    norm = _normalize_code(code)
    shares = 0
    for row in portfolio.get("holdings") or []:
        if _normalize_code(str(row.get("code") or "")) == norm:
            shares = int(row.get("shares") or 0)
            break
    if shares <= 0:
        return 0
    cfg = defensive_trim_cfg(settings)
    ratio = float(sell_ratio_override if sell_ratio_override is not None else cfg.get("memory_sell_ratio") or 0.35)
    ratio = max(0.05, min(1.0, ratio))
    from agent_reach.daily_run.portfolio_manager import _min_lot, _round_lot

    raw = int(shares * ratio)
    return min(shares, max(_round_lot(norm, raw), _min_lot(norm) if raw > 0 else 0))


def playbook_contract_sell_block_reason(
    *,
    settings: dict[str, Any],
    portfolio: dict[str, Any],
    snapshot: dict[str, Any],
    code: str,
    sell_shares: int,
    sell_kind: Optional[str] = None,
    price: Optional[float] = None,
) -> Optional[str]:
    block = playbook_contract_sell_block(
        settings=settings,
        portfolio=portfolio,
        snapshot=snapshot,
        code=code,
        sell_shares=sell_shares,
        sell_kind=sell_kind,
        price=price,
    )
    return block.reason if block else None