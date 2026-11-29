# -*- coding: utf-8
"""Gate close-phase what-if builds and rejected harness to Saturday (AR-52)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from agent_reach.daily_run.trade_calendar import today_shanghai

SKIP_NOTE = "whatif_weekly_only: weekday close — full what-if runs on Saturday weekly"


@dataclass
class WhatifWeeklyGate:
    """Whether close may run heavy what-if / rejected harness jobs."""

    skip_close_whatif: bool
    skip_close_rejected_harness: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "skip_close_whatif": self.skip_close_whatif,
            "skip_close_rejected_harness": self.skip_close_rejected_harness,
            "reason": self.reason,
            "manifest_note": SKIP_NOTE if self.skip_close_whatif else "",
        }


def _gate_cfg(settings: dict[str, Any]) -> dict[str, Any]:
    rejected = settings.get("rejected_strategies") or {}
    cfg = rejected.get("whatif_weekly_only") or {}
    return dict(cfg) if isinstance(cfg, dict) else {}


def _resolve_run_date(run_date: Optional[date], snapshot: Optional[dict[str, Any]]) -> date:
    if run_date is not None:
        return run_date
    if snapshot:
        for key in ("trade_date", "date", "session_date"):
            raw = snapshot.get(key)
            if not raw:
                continue
            text = str(raw).strip()[:10]
            try:
                return date.fromisoformat(text)
            except ValueError:
                continue
    return today_shanghai()


def resolve_whatif_weekly_gate(
    settings: dict[str, Any],
    *,
    workflow: str = "close",
    run_date: Optional[date] = None,
    snapshot: Optional[dict[str, Any]] = None,
) -> WhatifWeeklyGate:
    """Return close gating for what-if build and rejected harness refinement."""
    if workflow != "close":
        return WhatifWeeklyGate(
            skip_close_whatif=False,
            skip_close_rejected_harness=False,
            reason="not_close_workflow",
        )

    cfg = _gate_cfg(settings)
    if cfg.get("enabled") is not True:
        return WhatifWeeklyGate(
            skip_close_whatif=False,
            skip_close_rejected_harness=False,
            reason="whatif_weekly_only disabled",
        )

    force = cfg.get("force")
    if force == "full":
        return WhatifWeeklyGate(
            skip_close_whatif=False,
            skip_close_rejected_harness=False,
            reason="whatif_weekly_only.force=full",
        )
    if force == "skip":
        return WhatifWeeklyGate(
            skip_close_whatif=True,
            skip_close_rejected_harness=True,
            reason="whatif_weekly_only.force=skip",
        )

    day = _resolve_run_date(run_date, snapshot)
    saturday_full = cfg.get("saturday_full", True) is not False
    if saturday_full and day.weekday() == 5:
        return WhatifWeeklyGate(
            skip_close_whatif=False,
            skip_close_rejected_harness=False,
            reason="saturday_full",
        )

    auto_weekday = cfg.get("auto_weekday", True) is not False
    if auto_weekday and day.weekday() < 5:
        return WhatifWeeklyGate(
            skip_close_whatif=True,
            skip_close_rejected_harness=cfg.get("skip_close_rejected_harness", True) is not False,
            reason="weekday_skip",
        )

    return WhatifWeeklyGate(
        skip_close_whatif=False,
        skip_close_rejected_harness=False,
        reason="outside_weekday_window",
    )


def close_whatif_skip_stub(*, as_of: str = "") -> dict[str, Any]:
    """Placeholder what-if block when weekday gate skips the build."""
    return {
        "as_of": as_of,
        "policy_note": SKIP_NOTE,
        "rows": [],
        "skipped": True,
        "skip_reason": SKIP_NOTE,
        "scope": "daily",
    }


def maybe_build_close_whatif_bundle(
    *,
    settings: dict[str, Any],
    snapshot: Optional[dict[str, Any]],
    summary: dict[str, Any],
    baseline: Any,
    current: Any,
    intraday_trades: Any,
    run_date: Optional[date] = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], WhatifWeeklyGate]:
    """Build or stub the four close what-if blocks according to the weekly gate."""
    gate = resolve_whatif_weekly_gate(settings, snapshot=snapshot, run_date=run_date)
    as_of = str(summary.get("as_of") or (snapshot or {}).get("trade_date") or "")[:10]
    if gate.skip_close_whatif:
        stub = close_whatif_skip_stub(as_of=as_of)
        return stub, dict(stub), dict(stub), dict(stub), gate

    from agent_reach.daily_run.sell_rules_whatif import (
        build_buy_rules_whatif,
        build_intraday_friction_whatif,
        build_intraday_sell_whatif,
        build_sell_rules_whatif,
    )

    sell = build_sell_rules_whatif(
        summary=summary,
        baseline=baseline,
        current=current,
        settings=settings,
    ).to_dict()
    buy = build_buy_rules_whatif(
        summary=summary,
        baseline=baseline,
        current=current,
        intraday_trades=intraday_trades,
        settings=settings,
    ).to_dict()
    friction = build_intraday_friction_whatif(
        summary=summary,
        baseline=baseline,
        current=current,
        intraday_trades=intraday_trades,
        settings=settings,
    ).to_dict()
    intraday_sell = build_intraday_sell_whatif(
        summary=summary,
        baseline=baseline,
        current=current,
        intraday_trades=intraday_trades,
        settings=settings,
    ).to_dict()
    return sell, buy, friction, intraday_sell, gate