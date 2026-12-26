# -*- coding: utf-8
"""Watchlist adjustments — allowed only at morning and close."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

from agent_reach.daily_run.portfolio_manager import (
    max_total_symbols,
    unique_symbol_count,
    watchlist_candidate_affordable,
    watchlist_capacity,
    watchlist_require_affordable_lot,
)
from agent_reach.daily_run.symbols import build_enriched_symbols, copy_portfolio
from agent_reach.daily_run.snapshot_builder import _normalize_code
from agent_reach.daily_run.watchlist_candidates import effective_watchlist_candidates
from agent_reach.daily_run.watchlist_intel import watchlist_intel_enabled
from loguru import logger

WatchlistPhase = Literal["morning", "close"]

ALLOWED_WATCHLIST_PHASES = frozenset({"morning", "close"})

# Removals below watchlist min_size require an explicit reason (macro shrink, cap eviction, etc.).
_WATCHLIST_EXPLICIT_BELOW_MIN_FRAGMENTS = (
    "宏观回避",
    "合计上限",
    "超出上限，按评分保留",
    "收盘弱票轮换",
)


@dataclass
class WatchlistChange:
    action: str  # add | remove | reorder
    code: str
    name: str
    reason: str
    sector: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "code": self.code,
            "name": self.name,
            "reason": self.reason,
            "sector": self.sector,
        }


@dataclass
class WatchlistAdjustResult:
    applied: bool
    portfolio: dict[str, Any]
    changes: list[WatchlistChange] = field(default_factory=list)
    message: str = ""
    unchanged_reasons: list[str] = field(default_factory=list)
    pool_entry_rejections: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "applied": self.applied,
            "message": self.message,
            "changes": [c.to_dict() for c in self.changes],
        }
        if self.unchanged_reasons:
            out["unchanged_reasons"] = list(self.unchanged_reasons)
        if self.pool_entry_rejections:
            out["pool_entry_rejections"] = list(self.pool_entry_rejections)
        return out


def watchlist_settings(settings: dict[str, Any]) -> dict[str, Any]:
    return settings.get("watchlist") or {}


def is_watchlist_adjust_enabled(settings: dict[str, Any]) -> bool:
    return bool(watchlist_settings(settings).get("auto_adjust_enabled", True))


def can_adjust_watchlist(phase: str) -> bool:
    return phase in ALLOWED_WATCHLIST_PHASES


def watchlist_min_size(settings: dict[str, Any]) -> int:
    return int(watchlist_settings(settings).get("min_size", 5))


def watchlist_max_size(settings: dict[str, Any]) -> int:
    return int(watchlist_settings(settings).get("max_size", 10))


def close_weak_rotation_enabled(settings: dict[str, Any]) -> bool:
    return watchlist_settings(settings).get("close_weak_rotation_enabled", False) is not False


def close_weak_rotation_max(settings: dict[str, Any]) -> int:
    return max(0, int(watchlist_settings(settings).get("close_weak_rotation_max", 1)))


_SECTOR_DIV_DEFAULTS: dict[str, Any] = {"enabled": True, "max_per_sector": 2}


def watchlist_sector_diversification_cfg(settings: dict[str, Any]) -> dict[str, Any]:
    block = dict(watchlist_settings(settings).get("sector_diversification") or {})
    out = {**_SECTOR_DIV_DEFAULTS, **block}
    out["enabled"] = block.get("enabled", out.get("enabled", True)) is not False
    out["max_per_sector"] = max(1, int(out.get("max_per_sector", 2)))
    return out


def watchlist_sector_diversification_enabled(settings: dict[str, Any]) -> bool:
    return bool(watchlist_sector_diversification_cfg(settings).get("enabled", True))


def _watchlist_entry_sector(
    w: dict[str, Any],
    settings: dict[str, Any],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
) -> str:
    code = _normalize_code(str(w.get("code", "")))
    sector = str(w.get("sector") or "").strip()
    if sector and sector not in ("综合", "未分类"):
        return sector
    if enriched and code in enriched:
        row = enriched[code]
        sector = str(row.get("sector") or row.get("industry") or "").strip()
        if sector and sector not in ("综合", "未分类"):
            return sector
    return _sector_for_candidate(w, settings)


def _watchlist_sector_counts(
    pf: dict[str, Any],
    settings: dict[str, Any],
    *,
    held_codes: set[str],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for w in pf.get("watchlist") or []:
        code = _normalize_code(str(w.get("code", "")))
        if not code or code in held_codes:
            continue
        sector = _watchlist_entry_sector(w, settings, enriched)
        if sector in ("", "综合", "未分类"):
            continue
        counts[sector] = counts.get(sector, 0) + 1
    return counts


def _watchlist_sector_at_cap(
    pf: dict[str, Any],
    sector: str,
    settings: dict[str, Any],
    *,
    held_codes: set[str],
    enriched: Optional[dict[str, dict[str, Any]]] = None,
) -> bool:
    if not watchlist_sector_diversification_enabled(settings):
        return False
    sector = str(sector or "").strip()
    if not sector or sector in ("综合", "未分类"):
        return False
    max_per = int(watchlist_sector_diversification_cfg(settings)["max_per_sector"])
    counts = _watchlist_sector_counts(pf, settings, held_codes=held_codes, enriched=enriched)
    return counts.get(sector, 0) >= max_per


def _enforce_watchlist_sector_diversification(
    pf: dict[str, Any],
    settings: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    changes: list[WatchlistChange],
    *,
    held_codes: set[str],
    base_mss: float,
    snapshot: Optional[dict[str, Any]] = None,
) -> None:
    """Evict lowest-potential names when a sector exceeds max_per_sector."""
    if not watchlist_sector_diversification_enabled(settings):
        return
    max_per = int(watchlist_sector_diversification_cfg(settings)["max_per_sector"])
    reason = f"板块分散上限（单板块≤{max_per}），移出低分观察标的"

    while True:
        counts = _watchlist_sector_counts(pf, settings, held_codes=held_codes, enriched=enriched)
        over_sectors = [s for s, c in counts.items() if c > max_per]
        if not over_sectors:
            break
        sector = max(over_sectors, key=lambda s: counts[s])
        candidates = [
            w
            for w in pf.get("watchlist") or []
            if _normalize_code(str(w.get("code", ""))) not in held_codes
            and _watchlist_entry_sector(w, settings, enriched) == sector
        ]
        if not candidates:
            break
        scored = [
            (
                _watchlist_entry_potential_score(
                    {**w, **enriched.get(_normalize_code(str(w.get("code", ""))), {})},
                    enriched=enriched,
                    settings=settings,
                    base_mss=base_mss,
                    snapshot=snapshot,
                ),
                w,
            )
            for w in candidates
        ]
        scored.sort(key=lambda x: x[0])
        _score, weakest = scored[0]
        code = _normalize_code(str(weakest.get("code", "")))
        pf["watchlist"] = [
            row
            for row in pf.get("watchlist") or []
            if _normalize_code(str(row.get("code", ""))) != code
        ]
        changes.append(
            WatchlistChange(
                "remove",
                code,
                str(weakest.get("name", code)),
                reason,
                sector=sector,
            )
        )


def max_watchlist_size(settings: dict[str, Any], portfolio: Optional[dict[str, Any]] = None) -> int:
    """Max non-held watchlist entries (capped by portfolio total symbol limit)."""
    cap = watchlist_max_size(settings)
    if portfolio is not None:
        cap = min(cap, watchlist_capacity(settings, portfolio))
    return cap


def effective_watchlist_min(settings: dict[str, Any], portfolio: dict[str, Any]) -> int:
    """Min watchlist size, never above what total cap allows."""
    minimum = watchlist_min_size(settings)
    if minimum <= 0:
        return 0
    return min(minimum, max_watchlist_size(settings, portfolio))


def _ensure_snapshot_watchlist_from_portfolio(
    snapshot: dict[str, Any],
    portfolio: dict[str, Any],
) -> None:
    """When per-symbol snapshot dropped watchlist rows, restore from portfolio for adjust."""
    pf_wl = portfolio.get("watchlist") or []
    snap_wl = snapshot.get("watchlist") or []
    if pf_wl and not snap_wl:
        snapshot["watchlist"] = [dict(w) for w in pf_wl]


def enrich_snapshot_with_watchlist_candidate_quotes(
    snapshot: dict[str, Any],
    portfolio: dict[str, Any],
    settings: dict[str, Any],
    *,
    config=None,
) -> None:
    """Batch-fetch quotes for watchlist + config candidates missing from snapshot."""
    from agent_reach.daily_run.portfolio_manager import _price_for
    from agent_reach.daily_run.quote_fetch import fetch_quotes_map

    held = {
        _normalize_code(str(h.get("code", "")))
        for h in portfolio.get("holdings") or []
        if h.get("code")
    }
    candidates = effective_watchlist_candidates(settings)
    candidate_codes = [
        _normalize_code(str(c.get("code", "")))
        for c in candidates
        if c.get("code")
    ]
    watchlist_codes = [
        _normalize_code(str(w.get("code", "")))
        for w in portfolio.get("watchlist") or []
        if w.get("code")
    ]
    need = [
        c
        for c in dict.fromkeys(candidate_codes + watchlist_codes)
        if c and c not in held
    ]
    if not need:
        return

    prelim = build_enriched_symbols(snapshot)
    missing = [
        code
        for code in need
        if _price_for(prelim.get(code, {}), prelim) is None
    ]
    if not missing:
        return

    result = fetch_quotes_map(missing, config, settings=settings)
    name_by_code = {
        _normalize_code(str(c.get("code", ""))): str(c.get("name") or "")
        for c in candidates
        if c.get("code")
    }
    wl_by_code = {
        _normalize_code(str(w.get("code", ""))): dict(w)
        for w in snapshot.get("watchlist") or []
        if w.get("code")
    }
    for code in missing:
        quote = result.quotes.get(code) or {}
        if quote.get("price") is None:
            continue
        row = wl_by_code.get(code) or {"code": code}
        row = {
            **row,
            "code": code,
            "name": quote.get("name") or row.get("name") or name_by_code.get(code) or code,
        }
        for key in ("price", "change_pct", "sector", "industry", "volume", "turnover"):
            if quote.get(key) is not None:
                row[key] = quote[key]
        wl_by_code[code] = row
    snapshot["watchlist"] = list(wl_by_code.values())
    from agent_reach.daily_run.portfolio_manager import refresh_portfolio_watchlist_affordable_lot_markers

    prelim = build_enriched_symbols(snapshot)
    refresh_portfolio_watchlist_affordable_lot_markers(
        portfolio, prelim, settings, snapshot=snapshot
    )


def watchlist_removal_allowed_below_min(reason: str) -> bool:
    text = str(reason or "")
    return any(fragment in text for fragment in _WATCHLIST_EXPLICIT_BELOW_MIN_FRAGMENTS)


def watchlist_held_codes(portfolio: dict[str, Any]) -> set[str]:
    return {
        _normalize_code(str(h.get("code", "")))
        for h in portfolio.get("holdings") or []
        if h.get("code")
    }


def watchlist_floor_metrics(
    portfolio: dict[str, Any],
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Non-held watchlist count vs effective min_size (post-adjust observability)."""
    held = watchlist_held_codes(portfolio)
    target_min = effective_watchlist_min(settings, portfolio)
    non_held = _watchlist_only_count(portfolio, held)
    below_min = target_min > 0 and non_held < target_min
    return {
        "watchlist_non_held_count": non_held,
        "watchlist_min_target": target_min,
        "watchlist_below_min": below_min,
    }


def watchlist_floor_executive_anomaly(
    metrics: dict[str, Any],
    *,
    adjust_applied: Optional[bool] = None,
    summary_status: Optional[str] = None,
) -> Optional[str]:
    if not metrics.get("watchlist_below_min"):
        return None
    non_held = int(metrics.get("watchlist_non_held_count") or 0)
    target = int(metrics.get("watchlist_min_target") or 0)
    if target <= 0:
        return None
    status = str(summary_status or "").strip().lower()
    if status == "partial" or adjust_applied is True:
        tail = "补池后仍不足"
    elif status == "warn" or adjust_applied is False:
        tail = "未补足"
    else:
        tail = "低于下限"
    return f"观察池 {non_held}/{target}（min_size {tail}）"


def refill_watchlist_to_effective_min(
    portfolio: dict[str, Any],
    snapshot: dict[str, Any],
    settings: dict[str, Any],
) -> WatchlistAdjustResult:
    """Single-shot refill to effective min_size (may add multiple names in one call)."""
    if not is_watchlist_adjust_enabled(settings):
        return WatchlistAdjustResult(
            applied=False,
            portfolio=portfolio,
            message="watchlist.auto_adjust 未启用",
        )
    pf = copy_portfolio(portfolio)
    held_codes = watchlist_held_codes(pf)
    target_min = effective_watchlist_min(settings, pf)
    before = _watchlist_only_count(pf, held_codes)
    if before >= target_min:
        return WatchlistAdjustResult(
            applied=False,
            portfolio=pf,
            message=f"观察池非持仓 {before} 只，已达下限 {target_min}",
        )
    enriched = build_enriched_symbols(snapshot)
    changes: list[WatchlistChange] = []
    base_mss = float(snapshot.get("mss_final") or 50.0)
    _fill_watchlist_to_min(
        pf,
        snapshot,
        settings,
        enriched,
        changes,
        held_codes=held_codes,
        base_mss=base_mss,
    )
    after = _watchlist_only_count(pf, held_codes)
    applied = after > before or bool(changes)
    msg = f"观察池非持仓 {before}→{after}（目标≥{target_min}）"
    if after < target_min:
        msg += "；候选不足未能补满"
    return WatchlistAdjustResult(
        applied=applied,
        portfolio=pf,
        changes=changes,
        message=msg,
    )


def _non_held_watchlist_count_from_index(
    kept: list[dict[str, Any]],
    watchlist: list[dict[str, Any]],
    index: int,
    held_codes: set[str],
) -> int:
    """Non-held count while iterating removals: kept + current row + not-yet-seen tail."""
    count = len(kept)
    for w in watchlist[index:]:
        code = _normalize_code(str(w.get("code", "")))
        if code and code not in held_codes:
            count += 1
    return count


def _can_remove_watchlist_entry(
    pf: dict[str, Any],
    held_codes: set[str],
    settings: dict[str, Any],
    reason: str,
    *,
    watchlist_only_count: Optional[int] = None,
) -> bool:
    target_min = effective_watchlist_min(settings, pf)
    if target_min <= 0 or watchlist_removal_allowed_below_min(reason):
        return True
    count = (
        watchlist_only_count
        if watchlist_only_count is not None
        else _watchlist_only_count(pf, held_codes)
    )
    return count > target_min


def watchlist_adjust_result_from_dict(data: dict[str, Any]) -> WatchlistAdjustResult:
    changes = [WatchlistChange(**c) for c in (data.get("changes") or []) if isinstance(c, dict)]
    return WatchlistAdjustResult(
        applied=bool(data.get("applied")),
        portfolio={},
        changes=changes,
        message=str(data.get("message") or ""),
        unchanged_reasons=list(data.get("unchanged_reasons") or []),
        pool_entry_rejections=[
            dict(r) for r in (data.get("pool_entry_rejections") or []) if isinstance(r, dict)
        ],
    )


def watchlist_adjust_manifest_summary(
    result: Optional[WatchlistAdjustResult],
    *,
    enabled: bool = True,
    error: Optional[str] = None,
    portfolio: Optional[dict[str, Any]] = None,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    if error:
        msg = str(error).strip()[:500] or "观察池调整失败"
        return {
            "status": "error",
            "applied": False,
            "change_count": 0,
            "message": msg,
            "changes": [],
        }
    if not enabled:
        return {
            "status": "disabled",
            "applied": False,
            "change_count": 0,
            "message": "watchlist.auto_adjust 未启用",
            "changes": [],
        }
    if result is None:
        return {
            "status": "skipped",
            "applied": False,
            "change_count": 0,
            "message": "未执行观察池调整",
            "changes": [],
        }
    applied = bool(result.applied)
    status = "applied" if applied else "unchanged"
    out: dict[str, Any] = {
        "status": status,
        "applied": applied,
        "change_count": len(result.changes),
        "message": str(result.message or ""),
        "changes": [c.to_dict() for c in result.changes],
    }
    if result.unchanged_reasons:
        out["unchanged_reasons"] = list(result.unchanged_reasons)
    if result.pool_entry_rejections:
        out["pool_entry_rejections"] = list(result.pool_entry_rejections)
    pf = portfolio if portfolio is not None else (result.portfolio or None)
    if settings is not None and pf:
        out.update(watchlist_floor_metrics(pf, settings))
        if out.get("watchlist_below_min"):
            out["status"] = "partial" if applied else "warn"
    return out


def adjust_watchlist(
    portfolio: dict[str, Any],
    snapshot: dict[str, Any],
    settings: dict[str, Any],
    phase: WatchlistPhase,
    *,
    verify: Optional[dict[str, Any]] = None,
    sold_codes: Optional[list[dict[str, Any]]] = None,
) -> WatchlistAdjustResult:
    """Update watchlist membership — only valid for morning or close."""
    from agent_reach.daily_run.harness_display import effective_policy_settings

    settings = effective_policy_settings(settings)
    if not can_adjust_watchlist(phase):
        return WatchlistAdjustResult(
            applied=False,
            portfolio=portfolio,
            message=f"观察池仅可在早盘/复盘调整，当前 phase={phase}",
        )
    if not is_watchlist_adjust_enabled(settings):
        return WatchlistAdjustResult(applied=False, portfolio=portfolio, message="watchlist.auto_adjust 未启用")

    _ensure_snapshot_watchlist_from_portfolio(snapshot, portfolio)
    if phase in ("morning", "close"):
        enrich_snapshot_with_watchlist_candidate_quotes(snapshot, portfolio, settings)

    pf = copy_portfolio(portfolio)
    enriched = build_enriched_symbols(snapshot)
    changes: list[WatchlistChange] = []
    pool_rejections: list[dict[str, Any]] = []
    from agent_reach.daily_run.watchlist_pool_rules import (
        parse_as_of_date,
        pool_entry_rejection_reason,
        sold_recycle_entry_gates_enabled,
        stamp_pool_added_at,
    )

    as_of_date = parse_as_of_date(snapshot)
    if watchlist_intel_enabled(settings):
        from agent_reach.daily_run.watchlist_intel import collect_watchlist_intel

        snapshot["watchlist_intel"] = collect_watchlist_intel(pf, settings=settings)
    from agent_reach.daily_run.harness_policy import macro_veto_default

    macro_veto = macro_veto_default(settings)
    held_codes = {_normalize_code(str(h.get("code", ""))) for h in pf.get("holdings") or []}
    base_mss = _snapshot_base_mss(snapshot, settings)
    wl_cfg = watchlist_settings(settings)
    from agent_reach.daily_run.harness_policy import deep_loss_policy_default
    from agent_reach.daily_run.pnl_execution_guard import (
        _pnl_overview_for_portfolio,
        watchlist_remove_low_win_rate_reason,
    )

    pnl_overview: Optional[dict[str, Any]] = None
    if deep_loss_policy_default(settings, "win_rate_min") > 0:
        pnl_overview = _pnl_overview_for_portfolio(pf)

    if phase == "close" and sold_codes:
        for item in sold_codes:
            code = _normalize_code(str(item.get("code", "")))
            if not code or code in held_codes:
                continue
            if watchlist_remove_low_win_rate_reason(
                settings, code, pf, overview=pnl_overview
            ):
                continue
            if _has_code(pf.get("watchlist") or [], code):
                continue
            if _watchlist_only_count(pf, held_codes) >= max_watchlist_size(settings, pf):
                break
            if unique_symbol_count(pf) >= max_total_symbols(settings):
                break
            name = str(item.get("name") or code)
            row = enriched.get(code, {})
            sector = _sector_for_candidate({"code": code, "name": name}, settings)
            if sold_recycle_entry_gates_enabled(settings):
                gate_reason = pool_entry_rejection_reason(
                    pf=pf,
                    enriched_row={**item, **row},
                    sector=sector,
                    held_codes=held_codes,
                    settings=settings,
                )
                if gate_reason:
                    pool_rejections.append(
                        {
                            "code": code,
                            "name": name,
                            "source": "sold_recycle",
                            "reason": gate_reason,
                        }
                    )
                    continue
            entry = stamp_pool_added_at(
                {
                    "code": code,
                    "name": name,
                    "source": "sold_recycle",
                    "reason": "盘中卖出，收盘复盘回收入观察池",
                    "sector": sector,
                },
                as_of=as_of_date,
            )
            pf.setdefault("watchlist", []).append(entry)
            changes.append(
                WatchlistChange("add", code, name, "盘中卖出，收盘复盘回收入观察池")
            )

    # Remove: already held, missing quote, or weak momentum
    original_watchlist = list(pf.get("watchlist") or [])
    kept: list[dict[str, Any]] = []

    def _floor_allows_removal(reason: str, idx: int) -> bool:
        live = _non_held_watchlist_count_from_index(kept, original_watchlist, idx, held_codes)
        return _can_remove_watchlist_entry(
            pf,
            held_codes,
            settings,
            reason,
            watchlist_only_count=live,
        )

    for idx, w in enumerate(original_watchlist):
        code = _normalize_code(str(w.get("code", "")))
        row = {**w, **enriched.get(code, {})}
        if code in held_codes:
            changes.append(
                WatchlistChange("remove", code, str(w.get("name", code)), "已持仓，移出观察池")
            )
            continue
        win_rate_reason = watchlist_remove_low_win_rate_reason(
            settings, code, pf, overview=pnl_overview
        )
        if win_rate_reason:
            if not _floor_allows_removal(win_rate_reason, idx):
                kept.append(dict(w))
                continue
            changes.append(
                WatchlistChange("remove", code, str(w.get("name", code)), win_rate_reason)
            )
            continue
        if watchlist_intel_enabled(settings):
            from agent_reach.daily_run.watchlist_intel import watchlist_remove_negative_intel_reason

            neg_reason = watchlist_remove_negative_intel_reason(code, snapshot, settings=settings)
            if neg_reason:
                if not _floor_allows_removal(neg_reason, idx):
                    kept.append(dict(w))
                    continue
                changes.append(
                    WatchlistChange("remove", code, str(w.get("name", code)), neg_reason)
                )
                continue
        chg = row.get("change_pct")
        score = _symbol_score(row, base_mss=base_mss, settings=settings, snapshot=snapshot)
        if chg is not None and float(chg) <= -8:
            drop_reason = f"跌幅 {float(chg):.1f}% 过大"
            if not _floor_allows_removal(drop_reason, idx):
                kept.append(dict(w))
                continue
            changes.append(
                WatchlistChange("remove", code, str(w.get("name", code)), drop_reason)
            )
            continue
        if score < macro_veto:
            drop_reason = f"评分 {score:.0f} 低于否决线"
            if not _floor_allows_removal(drop_reason, idx):
                kept.append(dict(w))
                continue
            changes.append(
                WatchlistChange("remove", code, str(w.get("name", code)), drop_reason)
            )
            continue
        recycle_gates = sold_recycle_entry_gates_enabled(settings)
        skip_affordable_for_recycle = w.get("source") == "sold_recycle" and not recycle_gates
        if watchlist_require_affordable_lot(settings) and not skip_affordable_for_recycle:
            affordable, budget_reason = watchlist_candidate_affordable(
                pf, enriched, settings, code
            )
            if not affordable:
                if budget_reason == "缺少报价，无法评估一手成本":
                    logger.warning(
                        "观察池 {} ({}) 缺少报价，保留条目并跳过 affordable-lot 剔除",
                        str(w.get("name", code)),
                        code,
                    )
                    kept.append(dict(w))
                    continue
                drop_reason = budget_reason or "单笔预算不足一手，移出观察池"
                if not _floor_allows_removal(drop_reason, idx):
                    kept.append(dict(w))
                    continue
                changes.append(
                    WatchlistChange(
                        "remove",
                        code,
                        str(w.get("name", code)),
                        drop_reason,
                    )
                )
                continue
        kept.append(dict(w))

    pf["watchlist"] = kept

    if phase == "close" and wl_cfg.get("hot_topic_adjust_enabled", True):
        _refresh_close_watchlist_from_hot_topics(
            pf,
            snapshot,
            settings,
            enriched,
            changes,
            held_codes=held_codes,
            base_mss=base_mss,
            pnl_overview=pnl_overview,
            pool_rejections=pool_rejections,
            as_of_date=as_of_date,
        )

    # Morning: optionally add candidates from config
    if phase == "morning":
        _add_candidates(
            pf,
            settings,
            held_codes,
            changes,
            reason="早盘候选纳入观察池",
            prefer_hot=False,
            snapshot=snapshot,
            enriched=enriched,
            base_mss=base_mss,
            pnl_overview=pnl_overview,
            pool_rejections=pool_rejections,
            as_of_date=as_of_date,
        )
        _fill_watchlist_to_min(
            pf,
            snapshot,
            settings,
            enriched,
            changes,
            held_codes=held_codes,
            base_mss=base_mss,
            pnl_overview=pnl_overview,
            pool_rejections=pool_rejections,
            as_of_date=as_of_date,
        )

    if phase == "close":
        _evict_low_score_watchlist_at_total_cap(
            pf,
            enriched,
            settings,
            changes,
            held_codes=held_codes,
            base_mss=base_mss,
            snapshot=snapshot,
        )
        _fill_watchlist_to_min(
            pf,
            snapshot,
            settings,
            enriched,
            changes,
            held_codes=held_codes,
            base_mss=base_mss,
            pnl_overview=pnl_overview,
            pool_rejections=pool_rejections,
            as_of_date=as_of_date,
        )

    # Trim to watchlist max (non-held count)
    pf["watchlist"] = _trim_by_score(
        pf["watchlist"],
        enriched,
        settings,
        max_watchlist_size(settings, pf),
        changes,
        base_mss=base_mss,
        snapshot=snapshot,
    )

    macro_risk_off = verify and verify.get("verdict_current") == "回避"
    if macro_risk_off:
        # Macro risk-off: keep only top 3 watchlist names
        pf["watchlist"] = _trim_by_score(
            pf["watchlist"],
            enriched,
            settings,
            min(3, max_watchlist_size(settings, pf)),
            changes,
            reason_prefix="宏观回避，收缩观察池",
            base_mss=base_mss,
            snapshot=snapshot,
        )
    elif phase in ("close", "morning"):
        # Refill after trim paths so min_size is not left below target (non risk-off)
        _fill_watchlist_to_min(
            pf,
            snapshot,
            settings,
            enriched,
            changes,
            held_codes=held_codes,
            base_mss=base_mss,
            pnl_overview=pnl_overview,
            pool_rejections=pool_rejections,
            as_of_date=as_of_date,
        )

    if phase == "close" and close_weak_rotation_enabled(settings):
        _rotate_close_weak_watchlist(
            pf,
            snapshot,
            settings,
            enriched,
            changes,
            held_codes=held_codes,
            base_mss=base_mss,
            pnl_overview=pnl_overview,
            pool_rejections=pool_rejections,
            as_of_date=as_of_date,
        )

    _enforce_watchlist_sector_diversification(
        pf,
        settings,
        enriched,
        changes,
        held_codes=held_codes,
        base_mss=base_mss,
        snapshot=snapshot,
    )

    if phase == "close" and wl_cfg.get("close_reorder_by_performance", True):
        reordered = _sort_watchlist_by_performance(pf["watchlist"], enriched)
        if [w.get("code") for w in reordered] != [w.get("code") for w in pf["watchlist"]]:
            pf["watchlist"] = reordered
            top = reordered[0] if reordered else {}
            changes.append(
                WatchlistChange(
                    "reorder",
                    str(top.get("code", "")),
                    str(top.get("name", "")),
                    "收盘按涨跌幅由高到低重排观察池",
                )
            )

    below_min_note = _watchlist_below_min_gap_message(pf, settings, held_codes)

    from agent_reach.daily_run.portfolio_manager import refresh_portfolio_watchlist_affordable_lot_markers

    refresh_portfolio_watchlist_affordable_lot_markers(
        pf, enriched, settings, snapshot=snapshot
    )

    if not changes:
        unchanged = _watchlist_unchanged_reasons(
            pf,
            snapshot,
            settings,
            phase,
            enriched,
            held_codes,
            base_mss,
            macro_veto,
            wl_cfg,
        )
        detail = "；".join(unchanged) if unchanged else "无剔除、补位或重排条件触发"
        return WatchlistAdjustResult(
            applied=False,
            portfolio=pf,
            message=f"观察池无变更 — {detail}{below_min_note}",
            unchanged_reasons=unchanged,
            pool_entry_rejections=pool_rejections,
        )

    return WatchlistAdjustResult(
        applied=True,
        portfolio=pf,
        changes=changes,
        message=f"观察池调整 {len(changes)} 项（{phase}）{below_min_note}",
        pool_entry_rejections=pool_rejections,
    )


def _close_weak_rotation_has_viable_swap(
    pf: dict[str, Any],
    snapshot: dict[str, Any],
    settings: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    held_codes: set[str],
    base_mss: float,
) -> bool:
    """True if ranked close candidates beat weakest non-held watchlist name and pass affordable lot."""
    non_held = [
        w
        for w in pf.get("watchlist") or []
        if _normalize_code(str(w.get("code", ""))) not in held_codes
        and w.get("source") != "sold_recycle"
    ]
    if not non_held:
        return False
    weakest = min(
        _watchlist_entry_potential_score(
            w,
            enriched=enriched,
            settings=settings,
            base_mss=base_mss,
            snapshot=snapshot,
        )
        for w in non_held
    )
    in_pool = {_normalize_code(str(w.get("code", ""))) for w in pf.get("watchlist") or []}
    hot_titles = _hot_titles_for_adjust(snapshot, pf, settings)
    ranked = _rank_candidates_for_close_refresh(
        settings,
        hot_titles,
        enriched=enriched,
        snapshot=snapshot,
        base_mss=base_mss,
    )
    target_min = effective_watchlist_min(settings, pf)
    for cand in ranked:
        code = _normalize_code(str(cand.get("code", "")))
        if not code or code in held_codes or code in in_pool:
            continue
        affordable, _ = watchlist_candidate_affordable(pf, enriched, settings, code)
        if not affordable:
            continue
        row = enriched.get(code, {})
        cand_score = _watchlist_entry_potential_score(
            {**cand, **row},
            enriched=enriched,
            settings=settings,
            base_mss=base_mss,
            snapshot=snapshot,
        )
        if cand_score <= weakest:
            continue
        if target_min > 0 and _watchlist_only_count(pf, held_codes) <= target_min:
            if not watchlist_removal_allowed_below_min("收盘弱票轮换，潜力分偏低移出观察池"):
                continue
        return True
    return False


def _watchlist_unchanged_reasons(
    pf: dict[str, Any],
    snapshot: dict[str, Any],
    settings: dict[str, Any],
    phase: WatchlistPhase,
    enriched: dict[str, dict[str, Any]],
    held_codes: set[str],
    base_mss: float,
    macro_veto: float,
    wl_cfg: dict[str, Any],
) -> list[str]:
    reasons: list[str] = []
    non_held = _watchlist_only_count(pf, held_codes)
    target_min = effective_watchlist_min(settings, pf)
    max_wl = max_watchlist_size(settings, pf)
    total_cap = max_total_symbols(settings)
    unique = unique_symbol_count(pf)

    if non_held == 0:
        return ["观察池无非持仓标的"]

    all_pass_veto = True
    for w in pf.get("watchlist") or []:
        code = _normalize_code(str(w.get("code", "")))
        if code in held_codes:
            continue
        row = {**w, **enriched.get(code, {})}
        score = _symbol_score(row, base_mss=base_mss, settings=settings, snapshot=snapshot)
        if score < macro_veto:
            all_pass_veto = False
            break
    if all_pass_veto:
        reasons.append("成员均高于否决线，无质量剔除")

    if total_cap > 0 and unique >= total_cap:
        reasons.append(f"合计标的已达上限 {total_cap}")

    if non_held >= max_wl:
        reasons.append(f"观察池已达上限 {max_wl}")

    if target_min > 0 and non_held <= target_min:
        reasons.append(f"已达观察池下限 {target_min}，换出受 min_size 保护")

    if phase == "close":
        if not wl_cfg.get("close_reorder_by_performance", True):
            reasons.append("已关闭收盘涨跌幅重排（close_reorder_by_performance=false）")
        else:
            reordered = _sort_watchlist_by_performance(pf.get("watchlist") or [], enriched)
            current = [w.get("code") for w in pf.get("watchlist") or []]
            if [w.get("code") for w in reordered] == current:
                reasons.append("顺序已与涨跌幅一致，无需重排")

        if close_weak_rotation_enabled(settings) and not _close_weak_rotation_has_viable_swap(
            pf,
            snapshot,
            settings,
            enriched,
            held_codes,
            base_mss,
        ):
            reasons.append("无更强且可负担一手的收盘候选，弱票轮换未触发")

    return reasons


def _watchlist_change_lines(changes: list[WatchlistChange], action: str) -> list[str]:
    lines: list[str] = []
    for c in changes:
        if c.action != action:
            continue
        if action == "reorder":
            lines.append(f"- {c.reason}")
            continue
        verb = "纳入" if c.action == "add" else "移出"
        sector_s = f" · {c.sector}" if c.sector else ""
        lines.append(f"- {verb} **{c.name}** ({c.code}){sector_s} — {c.reason}")
    return lines


def render_watchlist_adjust_markdown(result: WatchlistAdjustResult) -> str:
    if not result.applied:
        lines = ["**观察池：** 未调整（成员无变化）"]
        reasons = list(result.unchanged_reasons or [])
        if not reasons and result.message.startswith("观察池无变更 — "):
            reasons = [result.message.split("观察池无变更 — ", 1)[1]]
        for reason in reasons:
            lines.append(f"- {reason}")
        if len(lines) == 1:
            lines.append(f"- {result.message or '观察池无变更'}")
        return "\n".join(lines)

    adds = [c for c in result.changes if c.action == "add"]
    removes = [c for c in result.changes if c.action == "remove"]
    reorders = [c for c in result.changes if c.action == "reorder"]
    membership = len(adds) + len(removes)
    lines = [f"**观察池调整** — {result.message}"]
    if membership:
        lines.append(
            f"- 成员：纳入 {len(adds)} · 移出 {len(removes)}"
            + (f" · 重排 {len(reorders)}" if reorders else "")
        )
    elif reorders:
        lines.append("- 成员无变化，仅重排")
    if adds:
        lines.append("**纳入：**")
        lines.extend(_watchlist_change_lines(adds, "add"))
    if removes:
        lines.append("**移出：**")
        lines.extend(_watchlist_change_lines(removes, "remove"))
    if reorders:
        lines.append("**重排：**")
        lines.extend(_watchlist_change_lines(reorders, "reorder"))
    return "\n".join(lines)


def _watchlist_below_min_gap_message(
    pf: dict[str, Any],
    settings: dict[str, Any],
    held_codes: set[str],
) -> str:
    target_min = effective_watchlist_min(settings, pf)
    if target_min <= 0:
        return ""
    non_held = _watchlist_only_count(pf, held_codes)
    if non_held >= target_min:
        return ""
    return f"；观察池非持仓 {non_held}/{target_min}（候选不足未能补满）"


def _watchlist_only_count(portfolio: dict[str, Any], held_codes: set[str]) -> int:
    return len(
        [
            w
            for w in portfolio.get("watchlist") or []
            if _normalize_code(str(w.get("code", ""))) not in held_codes
        ]
    )


def _sort_watchlist_by_performance(
    watchlist: list[dict[str, Any]],
    enriched: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    def perf(w: dict[str, Any]) -> float:
        code = _normalize_code(str(w.get("code", "")))
        row = {**w, **enriched.get(code, {})}
        chg = row.get("change_pct")
        if chg is None:
            return -999.0
        return float(chg)

    return sorted(watchlist, key=perf, reverse=True)


def _extract_hot_titles(snapshot: dict[str, Any]) -> list[str]:
    titles: list[str] = []
    seen: set[str] = set()

    def add(text: Any) -> None:
        t = str(text or "").strip()
        if not t or t in seen:
            return
        seen.add(t)
        titles.append(t)

    for key in ("hot_topics_matched", "hot_topics"):
        for item in snapshot.get(key) or []:
            if isinstance(item, dict):
                add(item.get("title"))
            elif isinstance(item, str):
                add(item)

    hot_src = (snapshot.get("sources") or {}).get("hot_news") or {}
    add(hot_src.get("summary"))
    for line in str(hot_src.get("text_feed") or "").splitlines():
        cleaned = line.strip().lstrip("0123456789. ").strip()
        if cleaned and not cleaned.startswith("📰") and not cleaned.startswith("🔥"):
            add(cleaned)
    return titles


def _hot_titles_for_adjust(
    snapshot: dict[str, Any],
    portfolio: dict[str, Any],
    settings: dict[str, Any],
) -> list[str]:
    titles = _extract_hot_titles(snapshot)
    if titles:
        return titles
    wl_cfg = watchlist_settings(settings)
    if wl_cfg.get("hot_topic_fetch_if_missing", True) is False:
        return titles
    try:
        from agent_reach.daily_run.hot_news_collector import collect_hot_news

        hot = collect_hot_news(portfolio, settings=settings)
        for item in (hot.matched or hot.items)[:40]:
            if isinstance(item, dict):
                titles.append(str(item.get("title") or ""))
        titles.extend(hot.daily_headlines or [])
    except Exception:
        pass
    return [t for t in titles if t.strip()]


def _candidate_keywords(cand: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for kw in cand.get("keywords") or []:
        token = str(kw).strip()
        if token and token not in seen:
            seen.add(token)
            keys.append(token)
    name = str(cand.get("name") or "").strip()
    if name:
        for token in (name, name[:4]):
            if token and token not in seen:
                seen.add(token)
                keys.append(token)
    code = str(cand.get("code") or "").strip()
    if code and code not in seen:
        keys.append(code)
    return keys


def _matches_hot_topics(keywords: list[str], hot_titles: list[str]) -> bool:
    if not hot_titles or not keywords:
        return False
    from agent_reach.daily_run.hot_news_collector import _matches_keywords

    for title in hot_titles:
        if _matches_keywords(title, keywords):
            return True
    return False


def _sector_for_candidate(cand: dict[str, Any], settings: dict[str, Any]) -> str:
    from agent_reach.daily_run.sector_classifier import lookup_sector

    code = _normalize_code(str(cand.get("code", "")))
    name = str(cand.get("name") or code)
    sector = lookup_sector(code, name, settings=settings)
    if sector not in ("", "未分类", "综合"):
        return sector

    pools = watchlist_settings(settings).get("sector_pools") or {}
    for pool_name, rows in pools.items():
        if any(_normalize_code(str(row.get("code", ""))) == code for row in rows or []):
            return str(pool_name)
    return "综合"


def _selection_reason_for_candidate(
    cand: dict[str, Any],
    *,
    sector: str,
    hot_titles: list[str],
    default_reason: str,
    settings: Optional[dict[str, Any]] = None,
    enriched_row: Optional[dict[str, Any]] = None,
    snapshot: Optional[dict[str, Any]] = None,
    base_mss: float = 50.0,
) -> str:
    from agent_reach.daily_run.watchlist_potential_score import (
        compute_watchlist_potential,
        format_watchlist_potential_one_liner,
        watchlist_potential_enabled,
    )

    hot_adjust = (
        watchlist_settings(settings or {}).get("hot_topic_adjust_enabled", True) is not False
    )
    if cand.get("reason"):
        legacy = str(cand["reason"])
    elif _matches_hot_topics(_candidate_keywords(cand), hot_titles):
        legacy = f"最新热点匹配 · sector_pool·{sector}，收盘纳入观察池"
    else:
        legacy = f"sector_pool·{sector} — {default_reason}"

    if watchlist_potential_enabled(settings) and not hot_adjust:
        pot = compute_watchlist_potential(
            cand,
            row=enriched_row or {},
            snapshot=snapshot,
            settings=settings,
            base_mss=base_mss,
            hot_titles=hot_titles,
        )
        line = format_watchlist_potential_one_liner(pot)
        if cand.get("reason") and "sector_pool" in str(cand["reason"]):
            return f"{line} · {cand['reason']}"
        return line
    if watchlist_potential_enabled(settings) and hot_adjust:
        pot = compute_watchlist_potential(
            cand,
            row=enriched_row or {},
            snapshot=snapshot,
            settings=settings,
            base_mss=base_mss,
            hot_titles=hot_titles,
        )
        line = format_watchlist_potential_one_liner(pot)
        if line not in legacy:
            return f"{legacy} · {line}"
        return legacy
    return legacy


def _watchlist_entry_from_candidate(
    cand: dict[str, Any],
    *,
    settings: dict[str, Any],
    hot_titles: list[str],
    default_reason: str,
    snapshot: Optional[dict[str, Any]] = None,
    enriched_row: Optional[dict[str, Any]] = None,
    base_mss: float = 50.0,
) -> dict[str, Any]:
    code = _normalize_code(str(cand.get("code", "")))
    name = str(cand.get("name") or code)
    sector = _sector_for_candidate(cand, settings)
    reason = _selection_reason_for_candidate(
        cand,
        sector=sector,
        hot_titles=hot_titles,
        default_reason=default_reason,
        settings=settings,
        enriched_row=enriched_row,
        snapshot=snapshot,
        base_mss=base_mss,
    )
    if snapshot and watchlist_intel_enabled(settings):
        from agent_reach.daily_run.watchlist_intel import intel_reason_suffix

        intel = (snapshot.get("watchlist_intel") or {}).get(code)
        reason = f"{reason}{intel_reason_suffix(intel)}"
    entry: dict[str, Any] = {
        "code": code,
        "name": name,
        "sector": sector,
        "reason": reason,
        "source": str(cand.get("source") or "sector_pool"),
    }
    from agent_reach.daily_run.watchlist_potential_score import (
        compute_watchlist_potential,
        watchlist_potential_enabled,
    )

    if watchlist_potential_enabled(settings):
        pot = compute_watchlist_potential(
            cand,
            row=enriched_row or {},
            snapshot=snapshot,
            settings=settings,
            base_mss=base_mss,
            hot_titles=hot_titles,
        )
        entry["potential_score"] = round(pot.score, 1)
        entry["potential_reason"] = pot.primary_reason
    return entry


def _enrich_watchlist_entry(row: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    code = _normalize_code(str(row.get("code", "")))
    cand = {"code": code, "name": row.get("name"), "keywords": row.get("keywords") or []}
    sector = str(row.get("sector") or _sector_for_candidate(cand, settings))
    out = dict(row)
    out["code"] = code
    out["sector"] = sector
    if not out.get("reason"):
        out["reason"] = f"sector_pool·{sector}"
    return out


def _rank_candidates_for_close_refresh(
    settings: dict[str, Any],
    hot_titles: list[str],
    *,
    enriched: Optional[dict[str, dict[str, Any]]] = None,
    snapshot: Optional[dict[str, Any]] = None,
    base_mss: float = 50.0,
) -> list[dict[str, Any]]:
    from agent_reach.daily_run.watchlist_candidates import (
        effective_watchlist_candidates,
        load_weekly_candidates,
    )

    candidates = effective_watchlist_candidates(settings)
    weekly = load_weekly_candidates() or {}
    sector_order = {s: i for i, s in enumerate(weekly.get("sectors") or [])}

    from agent_reach.daily_run.watchlist_potential_score import (
        candidate_potential_sort_key,
        watchlist_potential_enabled,
    )

    hot_adjust = watchlist_settings(settings).get("hot_topic_adjust_enabled", True) is not False

    def sort_key(cand: dict[str, Any]) -> tuple[Any, ...]:
        sector = _sector_for_candidate(cand, settings)
        code = _normalize_code(str(cand.get("code", "")))
        if watchlist_potential_enabled(settings) and not hot_adjust:
            score = candidate_potential_sort_key(
                cand,
                enriched=enriched or {},
                snapshot=snapshot or {},
                settings=settings,
                base_mss=base_mss,
                hot_titles=hot_titles,
            )
            return (-score, sector_order.get(sector, 999), code)
        hot_rank = 0 if _matches_hot_topics(_candidate_keywords(cand), hot_titles) else 1
        return (hot_rank, sector_order.get(sector, 999), code)

    return sorted(candidates, key=sort_key)


def _refresh_close_watchlist_from_hot_topics(
    pf: dict[str, Any],
    snapshot: dict[str, Any],
    settings: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    changes: list[WatchlistChange],
    *,
    held_codes: set[str],
    base_mss: float,
    pnl_overview: Optional[dict[str, Any]] = None,
    pool_rejections: Optional[list[dict[str, Any]]] = None,
    as_of_date: Optional[Any] = None,
) -> None:
    """Refresh watchlist at close; respects close_refresh_lag (max swaps + min days)."""
    from datetime import date

    from agent_reach.daily_run.watchlist_pool_rules import (
        close_refresh_lag_cfg,
        close_refresh_removal_allowed,
        parse_as_of_date,
        pool_entry_rejection_reason,
        sold_recycle_entry_gates_enabled,
    )

    hot_titles = _hot_titles_for_adjust(snapshot, pf, settings)
    lag_cfg = close_refresh_lag_cfg(settings)
    day = as_of_date if isinstance(as_of_date, date) else parse_as_of_date(snapshot)
    rejections = pool_rejections if pool_rejections is not None else []

    refresh_reason = "收盘按最新热点刷新，移出观察池"
    removable: list[tuple[float, dict[str, Any]]] = []
    non_held_live = _watchlist_only_count(pf, held_codes)
    target_min = effective_watchlist_min(settings, pf)

    def _refresh_floor_allows_removal(reason: str) -> bool:
        return _can_remove_watchlist_entry(
            pf,
            held_codes,
            settings,
            reason,
            watchlist_only_count=non_held_live,
        )

    for w in pf.get("watchlist") or []:
        code = _normalize_code(str(w.get("code", "")))
        if not code or code in held_codes:
            continue
        entry = _enrich_watchlist_entry(w, settings)
        if w.get("source") == "sold_recycle" and sold_recycle_entry_gates_enabled(settings):
            row = {**entry, **enriched.get(code, {})}
            sector = _watchlist_entry_sector(entry, settings, enriched)
            gate = pool_entry_rejection_reason(
                pf=pf,
                enriched_row=row,
                sector=sector,
                held_codes=held_codes,
                settings=settings,
            )
            if gate:
                rejections.append(
                    {"code": code, "name": str(w.get("name", code)), "source": "sold_recycle", "reason": gate}
                )
                if _refresh_floor_allows_removal(gate):
                    removable.append((-1.0, w))
                continue
        allowed, _ = close_refresh_removal_allowed(w, as_of=day, settings=settings)
        if not allowed:
            continue
        if not _refresh_floor_allows_removal(refresh_reason):
            continue
        score = _watchlist_entry_potential_score(
            entry,
            enriched=enriched,
            settings=settings,
            base_mss=base_mss,
            snapshot=snapshot,
        )
        removable.append((score, w))

    removable.sort(key=lambda x: x[0])
    max_swap = (
        len(removable)
        if not lag_cfg.get("enabled")
        else min(int(lag_cfg.get("max_replacements_per_close") or 0), len(removable))
    )
    if target_min > 0:
        max_swap = min(max_swap, max(0, non_held_live - target_min))
    remove_codes = set()
    for _score, w in removable[:max_swap]:
        code = _normalize_code(str(w.get("code", "")))
        if not code:
            continue
        if target_min > 0 and non_held_live - len(remove_codes) <= target_min:
            if not watchlist_removal_allowed_below_min(refresh_reason):
                break
        remove_codes.add(code)

    preserved: list[dict[str, Any]] = []
    for w in pf.get("watchlist") or []:
        code = _normalize_code(str(w.get("code", "")))
        if not code or code in held_codes:
            preserved.append(_enrich_watchlist_entry(w, settings))
            continue
        if code in remove_codes:
            changes.append(
                WatchlistChange(
                    "remove",
                    code,
                    str(w.get("name", code)),
                    refresh_reason,
                    sector=str(w.get("sector") or ""),
                )
            )
            continue
        preserved.append(_enrich_watchlist_entry(w, settings))

    pf["watchlist"] = preserved
    from agent_reach.daily_run.berkshire.config import berkshire_enabled

    if berkshire_enabled(settings, key="industry_funnel_on_close"):
        from agent_reach.daily_run.berkshire.industry_funnel import funnel_select_watchlist

        funnel = funnel_select_watchlist(
            settings,
            enriched=enriched,
            hot_titles=hot_titles,
        )
        ranked = funnel.get("selected") or []
    else:
        ranked = _rank_candidates_for_close_refresh(
            settings,
            hot_titles,
            enriched=enriched,
            snapshot=snapshot,
            base_mss=base_mss,
        )
    _add_candidates(
        pf,
        settings,
        held_codes,
        changes,
        reason="收盘热点刷新",
        prefer_hot=True,
        snapshot=snapshot,
        enriched=enriched,
        base_mss=base_mss,
        hot_titles=hot_titles,
        candidate_order=ranked,
        pnl_overview=pnl_overview,
        pool_rejections=rejections,
        as_of_date=day,
    )


def _add_candidates(
    pf: dict[str, Any],
    settings: dict[str, Any],
    held_codes: set[str],
    changes: list[WatchlistChange],
    *,
    reason: str,
    prefer_hot: bool,
    snapshot: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    base_mss: float,
    hot_titles: Optional[list[str]] = None,
    candidate_order: Optional[list[dict[str, Any]]] = None,
    pnl_overview: Optional[dict[str, Any]] = None,
    pool_rejections: Optional[list[dict[str, Any]]] = None,
    as_of_date: Optional[Any] = None,
) -> None:
    from datetime import date

    from agent_reach.daily_run.pnl_execution_guard import watchlist_remove_low_win_rate_reason
    from agent_reach.daily_run.watchlist_pool_rules import (
        parse_as_of_date,
        pool_entry_rejection_reason,
        stamp_pool_added_at,
    )

    rejections = pool_rejections if pool_rejections is not None else []
    day = as_of_date if isinstance(as_of_date, date) else parse_as_of_date(snapshot)
    titles = hot_titles if hot_titles is not None else _hot_titles_for_adjust(snapshot, pf, settings)
    if candidate_order is not None:
        candidates = list(candidate_order)
    else:
        candidates = effective_watchlist_candidates(settings)
        if prefer_hot:
            hot_cands = [
                c
                for c in candidates
                if _matches_hot_topics(_candidate_keywords(c), titles)
            ]
            other_cands = [c for c in candidates if c not in hot_cands]
            candidates = hot_cands + other_cands
        else:
            from agent_reach.daily_run.watchlist_potential_score import (
                candidate_potential_sort_key,
                watchlist_potential_enabled,
            )

            if watchlist_potential_enabled(settings):
                candidates = sorted(
                    candidates,
                    key=lambda c: candidate_potential_sort_key(
                        c,
                        enriched=enriched,
                        snapshot=snapshot,
                        settings=settings,
                        base_mss=base_mss,
                        hot_titles=titles,
                    ),
                    reverse=True,
                )
            else:
                candidates = sorted(
                    candidates,
                    key=lambda c: _symbol_score(
                        enriched.get(_normalize_code(str(c.get("code", ""))), {}),
                        base_mss=base_mss,
                        settings=settings,
                        snapshot=snapshot,
                    ),
                    reverse=True,
                )

    for cand in candidates:
        code = _normalize_code(str(cand.get("code", "")))
        if not code or code in held_codes or _has_code(pf.get("watchlist") or [], code):
            continue
        if watchlist_remove_low_win_rate_reason(settings, code, pf, overview=pnl_overview):
            continue
        if _watchlist_only_count(pf, held_codes) >= max_watchlist_size(settings, pf):
            break
        if unique_symbol_count(pf) >= max_total_symbols(settings):
            break
        if prefer_hot and not _matches_hot_topics(_candidate_keywords(cand), titles):
            continue
        row = enriched.get(code, {})
        snap_probe = {
            "code": code,
            "name": cand.get("name"),
            "mss_final": row.get("mss_final"),
            "mss_breakdown": row.get("mss_breakdown") or snapshot.get("mss_breakdown"),
            "price": row.get("price"),
            "sector": row.get("sector") or cand.get("sector"),
        }
        from agent_reach.daily_run.berkshire.quality_screen import passes_watchlist_gate

        ok, gate_reason = passes_watchlist_gate(snap_probe, enriched=row, settings=settings)
        if not ok:
            changes.append(
                WatchlistChange(
                    "remove",
                    code,
                    str(cand.get("name", code)),
                    f"quality-screen 未通过：{gate_reason}",
                )
            )
            continue
        from agent_reach.daily_run.user_profile import watchlist_blocked_by_profile

        profile_block = watchlist_blocked_by_profile(cand, settings=settings)
        if profile_block:
            continue
        from agent_reach.daily_run.portfolio_manager import watchlist_per_trade_budget_computable

        if watchlist_require_affordable_lot(settings) and watchlist_per_trade_budget_computable(
            pf, enriched, settings
        ):
            affordable, budget_reason = watchlist_candidate_affordable(
                pf, enriched, settings, code
            )
            if not affordable:
                continue
        sector = _sector_for_candidate(cand, settings)
        if _watchlist_sector_at_cap(
            pf,
            sector,
            settings,
            held_codes=held_codes,
            enriched=enriched,
        ):
            continue
        gate_reason = pool_entry_rejection_reason(
            pf=pf,
            enriched_row=row,
            sector=sector,
            held_codes=held_codes,
            settings=settings,
        )
        if gate_reason:
            rejections.append(
                {
                    "code": code,
                    "name": str(cand.get("name", code)),
                    "source": str(cand.get("source") or "candidate"),
                    "reason": gate_reason,
                }
            )
            continue
        entry = stamp_pool_added_at(
            _watchlist_entry_from_candidate(
                cand,
                settings=settings,
                hot_titles=titles,
                default_reason=reason,
                snapshot=snapshot,
                enriched_row=row,
                base_mss=base_mss,
            ),
            as_of=day,
        )
        pf.setdefault("watchlist", []).append(entry)
        changes.append(
            WatchlistChange(
                "add",
                code,
                entry["name"],
                entry["reason"],
                sector=entry["sector"],
            )
        )


def _watchlist_entry_potential_score(
    w: dict[str, Any],
    *,
    enriched: dict[str, dict[str, Any]],
    settings: dict[str, Any],
    base_mss: float,
    snapshot: Optional[dict[str, Any]] = None,
) -> float:
    from agent_reach.daily_run.watchlist_potential_score import (
        candidate_potential_sort_key,
        watchlist_potential_enabled,
    )

    code = _normalize_code(str(w.get("code", "")))
    merged = {**w, **enriched.get(code, {})}
    stored = merged.get("potential_score")
    if stored is not None:
        try:
            return float(stored)
        except (TypeError, ValueError):
            pass
    if watchlist_potential_enabled(settings):
        return candidate_potential_sort_key(
            merged,
            enriched=enriched,
            snapshot=snapshot or {},
            settings=settings,
            base_mss=base_mss,
        )
    return _symbol_score(
        merged,
        base_mss=base_mss,
        settings=settings,
        snapshot=snapshot,
    )


def _rotate_close_weak_watchlist(
    pf: dict[str, Any],
    snapshot: dict[str, Any],
    settings: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    changes: list[WatchlistChange],
    *,
    held_codes: set[str],
    base_mss: float,
    pnl_overview: Optional[dict[str, Any]] = None,
    pool_rejections: Optional[list[dict[str, Any]]] = None,
    as_of_date: Optional[Any] = None,
) -> None:
    """Swap out lowest-potential non-held names for ranked candidates (ambush close hygiene)."""
    max_swap = close_weak_rotation_max(settings)
    if max_swap <= 0:
        return
    target_min = effective_watchlist_min(settings, pf)
    non_held = [
        w
        for w in pf.get("watchlist") or []
        if _normalize_code(str(w.get("code", ""))) not in held_codes
        and w.get("source") != "sold_recycle"
    ]
    if not non_held:
        return

    scored = [
        (
            _watchlist_entry_potential_score(
                w,
                enriched=enriched,
                settings=settings,
                base_mss=base_mss,
                snapshot=snapshot,
            ),
            w,
        )
        for w in non_held
    ]
    scored.sort(key=lambda x: x[0])
    to_remove: list[dict[str, Any]] = []
    live_non_held = len(non_held)
    rotation_reason = "收盘弱票轮换，潜力分偏低移出观察池"
    for _score, w in scored:
        if len(to_remove) >= max_swap:
            break
        remaining_after = live_non_held - len(to_remove) - 1
        if target_min > 0 and remaining_after < target_min:
            if not watchlist_removal_allowed_below_min(rotation_reason):
                break
        to_remove.append(w)

    if not to_remove:
        return

    for w in to_remove:
        code = _normalize_code(str(w.get("code", "")))
        pf["watchlist"] = [
            row
            for row in pf.get("watchlist") or []
            if _normalize_code(str(row.get("code", ""))) != code
        ]
        changes.append(
            WatchlistChange(
                "remove",
                code,
                str(w.get("name", code)),
                "收盘弱票轮换，潜力分偏低移出观察池",
                sector=str(w.get("sector") or ""),
            )
        )

    if target_min > 0 and _watchlist_only_count(pf, held_codes) < target_min:
        # Should not happen when swapping 1:1 at min_size; guard before refill.
        _fill_watchlist_to_min(
            pf,
            snapshot,
            settings,
            enriched,
            changes,
            held_codes=held_codes,
            base_mss=base_mss,
            pnl_overview=pnl_overview,
        )
        return

    hot_titles = _hot_titles_for_adjust(snapshot, pf, settings)
    ranked = _rank_candidates_for_close_refresh(
        settings,
        hot_titles,
        enriched=enriched,
        snapshot=snapshot,
        base_mss=base_mss,
    )
    before_add = _watchlist_only_count(pf, held_codes)
    _add_candidates(
        pf,
        settings,
        held_codes,
        changes,
        reason="收盘弱票轮换补位",
        prefer_hot=False,
        snapshot=snapshot,
        enriched=enriched,
        base_mss=base_mss,
        hot_titles=hot_titles,
        candidate_order=ranked,
        pnl_overview=pnl_overview,
        pool_rejections=pool_rejections,
        as_of_date=as_of_date,
    )
    added = _watchlist_only_count(pf, held_codes) - before_add
    if added < len(to_remove) and target_min > 0:
        _fill_watchlist_to_min(
            pf,
            snapshot,
            settings,
            enriched,
            changes,
            held_codes=held_codes,
            base_mss=base_mss,
            pnl_overview=pnl_overview,
            pool_rejections=pool_rejections,
            as_of_date=as_of_date,
        )


def _evict_low_score_watchlist_at_total_cap(
    pf: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    settings: dict[str, Any],
    changes: list[WatchlistChange],
    *,
    held_codes: set[str],
    base_mss: float,
    snapshot: Optional[dict[str, Any]] = None,
) -> None:
    """When at max_total_symbols, drop weakest watchlist names before refill to min_size."""
    target_min = effective_watchlist_min(settings, pf)
    if target_min <= 0:
        return
    while (
        unique_symbol_count(pf) >= max_total_symbols(settings)
        and _watchlist_only_count(pf, held_codes) > target_min
    ):
        from agent_reach.daily_run.watchlist_potential_score import (
            candidate_potential_sort_key,
            watchlist_potential_enabled,
        )

        def _watchlist_evict_score(w: dict[str, Any]) -> float:
            code = _normalize_code(str(w.get("code", "")))
            merged = {**w, **enriched.get(code, {})}
            if watchlist_potential_enabled(settings):
                return candidate_potential_sort_key(
                    merged,
                    enriched=enriched,
                    snapshot=snapshot or {},
                    settings=settings,
                    base_mss=base_mss,
                )
            return _symbol_score(
                merged,
                base_mss=base_mss,
                settings=settings,
                snapshot=snapshot,
            )

        scored = [
            (_watchlist_evict_score(w), w)
            for w in pf.get("watchlist") or []
            if _normalize_code(str(w.get("code", ""))) not in held_codes
        ]
        if not scored:
            break
        scored.sort(key=lambda x: x[0])
        _score, weakest = scored[0]
        code = _normalize_code(str(weakest.get("code", "")))
        pf["watchlist"] = [
            w
            for w in pf.get("watchlist") or []
            if _normalize_code(str(w.get("code", ""))) != code
        ]
        changes.append(
            WatchlistChange(
                "remove",
                code,
                str(weakest.get("name", code)),
                f"合计上限 {max_total_symbols(settings)} 只，按评分移出低分观察标的",
            )
        )


def _fill_watchlist_to_min(
    pf: dict[str, Any],
    snapshot: dict[str, Any],
    settings: dict[str, Any],
    enriched: dict[str, dict[str, Any]],
    changes: list[WatchlistChange],
    *,
    held_codes: set[str],
    base_mss: float,
    pnl_overview: Optional[dict[str, Any]] = None,
    pool_rejections: Optional[list[dict[str, Any]]] = None,
    as_of_date: Optional[Any] = None,
) -> None:
    target_min = effective_watchlist_min(settings, pf)
    hot_titles = _hot_titles_for_adjust(snapshot, pf, settings)
    while _watchlist_only_count(pf, held_codes) < target_min:
        before = _watchlist_only_count(pf, held_codes)
        if hot_titles:
            _add_candidates(
                pf,
                settings,
                held_codes,
                changes,
                reason="补足观察池下限（热点优先）",
                prefer_hot=True,
                snapshot=snapshot,
                enriched=enriched,
                base_mss=base_mss,
                hot_titles=hot_titles,
                pnl_overview=pnl_overview,
                pool_rejections=pool_rejections,
                as_of_date=as_of_date,
            )
        if _watchlist_only_count(pf, held_codes) == before:
            _add_candidates(
                pf,
                settings,
                held_codes,
                changes,
                reason="补足观察池下限（候选池）",
                prefer_hot=False,
                snapshot=snapshot,
                enriched=enriched,
                base_mss=base_mss,
                pnl_overview=pnl_overview,
                pool_rejections=pool_rejections,
                as_of_date=as_of_date,
            )
        if _watchlist_only_count(pf, held_codes) == before:
            break


def _trim_by_score(
    watchlist: list[dict[str, Any]],
    enriched: dict[str, dict[str, Any]],
    settings: dict[str, Any],
    limit: int,
    changes: list[WatchlistChange],
    *,
    reason_prefix: str = "超出上限，按评分保留",
    base_mss: Optional[float] = None,
    snapshot: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    if len(watchlist) <= limit:
        return watchlist
    scored = [
        (
            _symbol_score(
                {**w, **enriched.get(_normalize_code(str(w.get("code", ""))), {})},
                base_mss=base_mss,
                settings=settings,
                snapshot=snapshot,
            ),
            w,
        )
        for w in watchlist
    ]
    scored.sort(key=lambda x: x[0], reverse=True)
    kept = [w for _, w in scored[:limit]]
    kept_codes = {_normalize_code(str(w.get("code", ""))) for w in kept}
    for w in watchlist:
        code = _normalize_code(str(w.get("code", "")))
        if code not in kept_codes:
            changes.append(
                WatchlistChange("remove", code, str(w.get("name", code)), reason_prefix)
            )
    return kept


def _snapshot_base_mss(snapshot: dict[str, Any], settings: dict[str, Any]) -> float:
    if snapshot.get("mss_final") is not None:
        return float(snapshot["mss_final"])
    breakdown = snapshot.get("mss_breakdown") or {}
    if breakdown:
        from agent_reach.daily_run.verdict import compute_mss

        return float(compute_mss(breakdown, settings))
    return 50.0


def _symbol_score(
    row: dict[str, Any],
    *,
    base_mss: Optional[float] = None,
    settings: Optional[dict[str, Any]] = None,
    decision: Any = None,
    snapshot: Optional[dict[str, Any]] = None,
) -> float:
    if settings is not None:
        from agent_reach.daily_run.harness_policy import harness_symbol_score

        score = harness_symbol_score(row, settings, decision=decision, base_mss=base_mss)
    else:
        from agent_reach.daily_run.harness_policy import macro_factor_baseline_default

        base = float(base_mss if base_mss is not None else macro_factor_baseline_default(settings or {}))
        chg = row.get("change_pct")
        score = base
        if chg is not None:
            score += float(chg) * 0.5
    if settings is not None:
        from agent_reach.daily_run.user_profile import watchlist_profile_score_adjustment

        score += watchlist_profile_score_adjustment(row, settings=settings)
    if snapshot and settings and watchlist_intel_enabled(settings):
        from agent_reach.daily_run.snapshot_builder import _normalize_code
        from agent_reach.daily_run.watchlist_intel import intel_score_adjustment

        code = _normalize_code(str(row.get("code") or ""))
        intel = (snapshot.get("watchlist_intel") or {}).get(code)
        score += intel_score_adjustment(intel, settings=settings)
        from agent_reach.daily_run.watchlist_momentum import watchlist_momentum_score_boost
        from agent_reach.daily_run.systemic_risk import watchlist_diversify_score_adjustment

        score += watchlist_momentum_score_boost(row, settings=settings)
        score += watchlist_diversify_score_adjustment(
            row,
            portfolio=snapshot.get("portfolio") or {},
            settings=settings,
        )
    return score


def _has_code(watchlist: list[dict[str, Any]], code: str) -> bool:
    return any(_normalize_code(str(w.get("code", ""))) == code for w in watchlist)


def collect_intraday_sold_codes(settings: dict[str, Any]) -> list[dict[str, Any]]:
    """Read today's sell actions from trade ledger for close watchlist recycle."""
    from agent_reach.daily_run.portfolio_manager import default_ledger_path
    from agent_reach.daily_run.trade_calendar import today_shanghai
    import json

    path = default_ledger_path()
    if not path.exists():
        return []
    today = today_shanghai().isoformat()
    sold: list[dict[str, Any]] = []
    # Tail-read recent lines only (ledger grows append-only)
    raw = path.read_bytes()
    chunk = raw[-65536:] if len(raw) > 65536 else raw
    for line in chunk.decode("utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not str(entry.get("at", "")).startswith(today):
            continue
        for action in entry.get("actions") or []:
            if action.get("side") == "sell":
                sold.append({"code": action.get("code"), "name": action.get("name")})
    return sold
