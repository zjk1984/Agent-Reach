# -*- coding: utf-8
"""Morning failure/partial recovery: watchlist floor refill + legacy baseline."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.trade_calendar import today_shanghai


def _morning_audit_passed(row: dict[str, Any]) -> bool:
    evaluation = (row.get("result") or {}).get("evaluation") or {}
    audit = evaluation.get("audit")
    if audit is None:
        return bool((row.get("result") or {}).get("snapshot"))
    if isinstance(audit, dict):
        return audit.get("passed") is not False
    return bool(getattr(audit, "passed", False))


def finalize_morning_baseline_from_symbol_results(
    symbol_results: list[dict[str, Any]],
    *,
    primary_code: Optional[str] = None,
) -> dict[str, Any]:
    """
    Persist last_morning.json when at least one symbol completed morning.

    Policy: prefer primary_code among audit-pass rows; else first successful row.
    Sets baseline_completeness=partial when not every symbol succeeded.
    """
    from agent_reach.daily_run.workflows import save_morning_baseline

    ok_rows = [r for r in symbol_results if _morning_audit_passed(r)]
    if not ok_rows:
        return {"updated": False, "reason": "no successful symbol_results"}

    pick = None
    if primary_code:
        for row in ok_rows:
            if str(row.get("code") or "") == str(primary_code):
                pick = row
                break
    if pick is None:
        pick = ok_rows[0]

    snap = dict((pick.get("result") or {}).get("snapshot") or {})
    if not snap:
        return {"updated": False, "reason": "missing snapshot on picked row"}

    codes_ok = [str(r.get("code") or "") for r in ok_rows if r.get("code")]
    completeness = "full" if len(ok_rows) >= len(symbol_results) else "partial"
    snap["baseline_completeness"] = completeness
    snap["baseline_symbol_codes"] = codes_ok
    snap["morning_date"] = today_shanghai().isoformat()

    path = save_morning_baseline(
        snap,
        code=str(pick.get("code") or snap.get("code") or ""),
        primary_code=primary_code,
        force_legacy=True,
    )
    return {
        "updated": True,
        "path": str(path),
        "baseline_completeness": completeness,
        "baseline_symbol_codes": codes_ok,
    }


def ensure_watchlist_floor_after_morning(
    settings: dict[str, Any],
    *,
    portfolio: Optional[dict[str, Any]] = None,
    config=None,
) -> dict[str, Any]:
    """Decoupled补池: refill watchlist to min_size in one shot (morning fail/partial ok)."""
    from agent_reach.daily_run.snapshot_builder import build_and_save, load_portfolio, save_portfolio
    from agent_reach.daily_run.watchlist_manager import refill_watchlist_to_effective_min

    pf = portfolio if portfolio is not None else load_portfolio()
    primary = str(pf.get("primary_code") or "").strip()
    codes = [
        str(h.get("code") or "")
        for h in (pf.get("holdings") or [])
        if isinstance(h, dict) and h.get("code")
    ]
    if not codes and pf.get("watchlist"):
        codes = [str(w.get("code") or "") for w in pf["watchlist"][:1] if w.get("code")]
    pcode = primary or (codes[0] if codes else "688008")
    try:
        snap, _ = build_and_save(
            report_type="premarket",
            config=config,
            primary_code=pcode,
            portfolio=pf,
        )
    except Exception:
        snap = {"mss_final": 50.0, "portfolio": pf, "watchlist": pf.get("watchlist") or []}

    wl = refill_watchlist_to_effective_min(pf, snap, settings)
    out: dict[str, Any] = {
        "applied": wl.applied,
        "message": wl.message,
        "change_count": len(wl.changes),
    }
    if wl.applied:
        save_portfolio(wl.portfolio)
        out["portfolio_saved"] = True
    return out


def check_morning_baseline_for_today(
    *,
    settings: Optional[dict[str, Any]] = None,
) -> tuple[bool, str]:
    """
    Ops morning_check: True when today's legacy or per-symbol baseline exists.

    Accepts partial baselines (baseline_completeness=partial on last_morning).
    """
    from agent_reach.daily_run.workflows import (
        _baseline_session_date,
        _default_baseline_path,
        _load_morning_baseline_from_holdings,
        load_morning_baseline,
    )

    today = today_shanghai()
    try:
        hit = _load_morning_baseline_from_holdings(session=today)
        if hit is not None:
            comp = str(hit.get("baseline_completeness") or "full")
            return True, f"持仓 per-symbol 基线 {today.isoformat()}（{comp}）"
    except Exception:
        pass

    legacy_path = _default_baseline_path()
    if legacy_path.is_file():
        import json

        try:
            data = json.loads(legacy_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            return False, f"last_morning 不可读：{exc}"
        day = _baseline_session_date(data)
        if day == today:
            comp = str(data.get("baseline_completeness") or "full")
            return True, f"last_morning.json 日期 {day.isoformat()}（{comp}）"
        if day is not None:
            return False, f"未见今日基线：last_morning 为 {day.isoformat()}，今日 {today.isoformat()}"
        return False, "未见今日基线：last_morning 无 session 日期"

    try:
        load_morning_baseline()
        return True, "load_morning_baseline 成功"
    except FileNotFoundError as exc:
        return False, f"未见今日基线：{exc}"