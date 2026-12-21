# -*- coding: utf-8
"""TASK-10 pool entry gates: liquidity, refresh lag, sold_recycle, sector hard caps."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from agent_reach.daily_run.snapshot_builder import _normalize_code
from agent_reach.daily_run.systemic_risk import (
    is_tech_cluster_sector,
    systemic_risk_cfg,
    tech_concentration_snapshot,
)
from agent_reach.daily_run.trade_calendar import trading_days_held

_UNKNOWN_SECTOR = "未分类"


def _watchlist_block(settings: dict[str, Any]) -> dict[str, Any]:
    return dict(settings.get("watchlist") or {})


def liquidity_gate_cfg(settings: dict[str, Any]) -> dict[str, Any]:
    raw = dict(_watchlist_block(settings).get("liquidity_gate") or {})
    return {
        "enabled": raw.get("enabled", True) is not False,
        "min_turnover_cny": float(raw.get("min_turnover_cny") or 120_000_000),
        "missing_turnover": str(raw.get("missing_turnover") or "reject"),
    }


def liquidity_gate_enabled(settings: dict[str, Any]) -> bool:
    return bool(liquidity_gate_cfg(settings).get("enabled"))


def close_refresh_lag_cfg(settings: dict[str, Any]) -> dict[str, Any]:
    raw = dict(_watchlist_block(settings).get("close_refresh_lag") or {})
    return {
        "enabled": raw.get("enabled", True) is not False,
        "max_replacements_per_close": max(0, int(raw.get("max_replacements_per_close") or 2)),
        "min_days_in_pool": max(0, int(raw.get("min_days_in_pool") or 3)),
    }


def close_refresh_lag_enabled(settings: dict[str, Any]) -> bool:
    return bool(close_refresh_lag_cfg(settings).get("enabled"))


def sold_recycle_entry_gates_enabled(settings: dict[str, Any]) -> bool:
    raw = dict(_watchlist_block(settings).get("sold_recycle_entry_gates") or {})
    if "enabled" in raw:
        return raw.get("enabled") is not False
    return True


def watchlist_concentration_hard_cap_cfg(settings: dict[str, Any]) -> dict[str, Any]:
    cfg = systemic_risk_cfg(settings)
    raw = dict(cfg.get("watchlist_concentration_hard_cap") or {})
    return {
        "enabled": raw.get("enabled", True) is not False,
        "tech_cluster_max_share": float(raw.get("tech_cluster_max_share") or 0.75),
        "same_sector_max_share": float(raw.get("same_sector_max_share") or 0.40),
        "unknown_sector_max_share": float(raw.get("unknown_sector_max_share") or 0.20),
    }


def concentration_hard_cap_enabled(settings: dict[str, Any]) -> bool:
    return bool(watchlist_concentration_hard_cap_cfg(settings).get("enabled"))


def _optional_turnover_cny(row: dict[str, Any]) -> Optional[float]:
    raw = row.get("turnover")
    if raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if val > 0 else None


def liquidity_gate_reason(
    enriched_row: dict[str, Any],
    *,
    settings: dict[str, Any],
) -> Optional[str]:
    """Return rejection reason when liquidity gate fails; None if pass or disabled."""
    cfg = liquidity_gate_cfg(settings)
    if not cfg["enabled"]:
        return None
    turnover = _optional_turnover_cny(enriched_row)
    if turnover is None:
        if cfg["missing_turnover"] == "reject":
            return "流动性门槛：缺少成交额数据"
        return None
    if turnover < cfg["min_turnover_cny"]:
        yi = turnover / 1e8
        floor_yi = cfg["min_turnover_cny"] / 1e8
        return f"流动性门槛：成交额 {yi:.2f}亿 < 下限 {floor_yi:.2f}亿"
    return None


def _normalize_sector_label(sector: str) -> str:
    text = str(sector or "").strip()
    if not text or text in ("综合",):
        return _UNKNOWN_SECTOR
    return text


def _watchlist_only_rows(
    pf: dict[str, Any],
    *,
    held_codes: set[str],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for w in pf.get("watchlist") or []:
        code = _normalize_code(str(w.get("code") or ""))
        if code and code not in held_codes:
            out.append(w)
    return out


def sector_hard_cap_reason(
    pf: dict[str, Any],
    *,
    sector: str,
    held_codes: set[str],
    settings: dict[str, Any],
    is_tech: Optional[bool] = None,
) -> Optional[str]:
    cfg = watchlist_concentration_hard_cap_cfg(settings)
    if not cfg["enabled"]:
        return None
    rows = _watchlist_only_rows(pf, held_codes=held_codes)
    total = max(5, len(rows) + 1)
    if total <= 0:
        return None
    label = _normalize_sector_label(sector)
    max_unknown = float(cfg["unknown_sector_max_share"])
    max_sector = float(cfg["same_sector_max_share"])
    allowed_unknown = max(1, int(total * max_unknown + 1e-9))
    if label == _UNKNOWN_SECTOR:
        unknown_count = sum(
            1
            for w in rows
            if _normalize_sector_label(str(w.get("sector") or "")) == _UNKNOWN_SECTOR
        )
        if unknown_count + 1 > allowed_unknown:
            share = (unknown_count + 1) / total
            return (
                f"板块硬顶：未分类观察标的占比 {share:.0%} "
                f"> 上限 {max_unknown:.0%}（缺失 sector 计入未分类，不静默忽略）"
            )
        return None
    same = sum(
        1
        for w in rows
        if _normalize_sector_label(str(w.get("sector") or "")) == label
    )
    allowed_same = max(1, int(total * max_sector + 1e-9))
    if same + 1 > allowed_same:
        share = (same + 1) / total
        return f"板块硬顶：{label} 占比 {share:.0%} > 单板块上限 {max_sector:.0%}"

    tech_max = float(cfg["tech_cluster_max_share"])
    if is_tech is None:
        is_tech = is_tech_cluster_sector(label)
    if is_tech:
        tech_count = sum(
            1
            for w in rows
            if is_tech_cluster_sector(_normalize_sector_label(str(w.get("sector") or "")))
        )
        allowed_tech = max(1, int(total * tech_max + 1e-9))
        if tech_count + 1 > allowed_tech:
            tech_share = (tech_count + 1) / total
            return (
                f"板块硬顶：科技链占比 {tech_share:.0%} "
                f"> 上限 {tech_max:.0%}（硬顶，区别于 diversify 软调分）"
            )
    return None


def pool_entry_rejection_reason(
    *,
    pf: dict[str, Any],
    enriched_row: dict[str, Any],
    sector: str,
    held_codes: set[str],
    settings: dict[str, Any],
) -> Optional[str]:
    """Unified entry gate; None if candidate may enter the pool."""
    if liquidity_gate_enabled(settings):
        reason = liquidity_gate_reason(enriched_row, settings=settings)
        if reason:
            return reason
    cap_reason = sector_hard_cap_reason(
        pf,
        sector=sector,
        held_codes=held_codes,
        settings=settings,
    )
    if cap_reason:
        return cap_reason
    return None


def watchlist_pool_added_at(w: dict[str, Any]) -> Optional[str]:
    raw = w.get("pool_added_at") or w.get("added_at")
    if not raw:
        return None
    return str(raw).strip()[:10] or None


def days_in_watchlist_pool(
    w: dict[str, Any],
    *,
    as_of: date,
    settings: dict[str, Any],
) -> int:
    """Trading days since pool_added_at. Legacy rows without date satisfy min_days (large)."""
    added = watchlist_pool_added_at(w)
    if not added:
        return 10_000
    try:
        start = date.fromisoformat(added[:10])
    except ValueError:
        return 10_000
    if start >= as_of:
        return 0
    return trading_days_held(start, as_of, settings=settings)


def close_refresh_removal_allowed(
    w: dict[str, Any],
    *,
    as_of: date,
    settings: dict[str, Any],
) -> tuple[bool, str]:
    cfg = close_refresh_lag_cfg(settings)
    if not cfg["enabled"]:
        return True, ""
    need = int(cfg["min_days_in_pool"])
    if need <= 0:
        return True, ""
    age = days_in_watchlist_pool(w, as_of=as_of, settings=settings)
    if age < need:
        return False, f"刷新滞后：入池 {age} 交易日 < 最少驻留 {need} 日"
    return True, ""


def stamp_pool_added_at(entry: dict[str, Any], *, as_of: date) -> dict[str, Any]:
    out = dict(entry)
    if not watchlist_pool_added_at(out):
        out["pool_added_at"] = as_of.isoformat()
    return out


def concentration_snapshot_for_manifest(
    pf: dict[str, Any],
    *,
    settings: dict[str, Any],
    held_codes: set[str],
) -> dict[str, Any]:
    """Expose tech ratio + unknown sector count for manifest audit."""
    rows = _watchlist_only_rows(pf, held_codes=held_codes)
    snap = tech_concentration_snapshot(pf, watchlist=rows)
    unknown = sum(
        1
        for w in rows
        if _normalize_sector_label(str(w.get("sector") or "")) == _UNKNOWN_SECTOR
    )
    return {
        "watchlist_only_count": len(rows),
        "tech_cluster_ratio": round(float(snap.get("ratio") or 0), 4),
        "unknown_sector_count": unknown,
    }


def parse_as_of_date(snapshot: dict[str, Any]) -> date:
    from agent_reach.daily_run.trade_calendar import today_shanghai

    for key in ("trade_session_date", "as_of", "date"):
        raw = snapshot.get(key)
        if raw:
            try:
                return date.fromisoformat(str(raw)[:10])
            except ValueError:
                pass
    return today_shanghai()