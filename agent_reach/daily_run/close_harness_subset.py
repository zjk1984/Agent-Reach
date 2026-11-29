# -*- coding: utf-8
"""Select close-phase harness steps (weekday subset vs full Saturday close)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from agent_reach.daily_run.trade_calendar import today_shanghai

# Steps orchestrated in close_harness_skills.run_close_harness_refinements plus layer A/B.
CLOSE_HARNESS_STEPS: tuple[str, ...] = (
    "verify",
    "close_improve",
    "reading_signals",
    "data_audit",
    "market_emotion",
    "watchlist_adjust",
    "watchlist_intel",
    "pnl_overview",
    "pnl_target",
    "intraday_friction",
    "intraday_sell",
    "finance_close",
    "finance_ledger_prep",
    "finance_ledger",
    "expert_consensus",
    "close_layer_a",
    "close_layer_b",
)

DEFAULT_WEEKDAY_SUBSET: tuple[str, ...] = (
    "verify",
    "data_audit",
    "pnl_overview",
    "pnl_target",
    "watchlist_adjust",
    "close_layer_a",
)


@dataclass
class CloseHarnessStepPlan:
    """Resolved close harness step selection for one close run."""

    mode: str  # "full" | "subset"
    steps: set[str] = field(default_factory=set)
    skip_close_layer_b: bool = False
    reason: str = "full"

    def step_enabled(self, step: str) -> bool:
        if self.mode == "full":
            return True
        return step in self.steps

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "steps": sorted(self.steps),
            "skip_close_layer_b": self.skip_close_layer_b,
            "reason": self.reason,
        }


def _close_subset_cfg(settings: dict[str, Any]) -> dict[str, Any]:
    harness = settings.get("harness") or {}
    cfg = harness.get("close_subset") or {}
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


def resolve_close_harness_step_plan(
    settings: dict[str, Any],
    *,
    run_date: Optional[date] = None,
    snapshot: Optional[dict[str, Any]] = None,
) -> CloseHarnessStepPlan:
    """Return which close harness steps to run (weekday subset vs full close)."""
    subset_cfg = _close_subset_cfg(settings)
    if subset_cfg.get("enabled") is not True:
        return CloseHarnessStepPlan(mode="full", reason="close_subset disabled")

    force = subset_cfg.get("force")
    if force in ("full", "subset"):
        if force == "full":
            return CloseHarnessStepPlan(mode="full", reason="close_subset.force=full")
        steps = _normalize_step_list(subset_cfg.get("weekday_steps"), DEFAULT_WEEKDAY_SUBSET)
        return CloseHarnessStepPlan(
            mode="subset",
            steps=steps,
            skip_close_layer_b=bool(subset_cfg.get("skip_close_layer_b", True)),
            reason="close_subset.force=subset",
        )

    day = _resolve_run_date(run_date, snapshot)
    saturday_full = subset_cfg.get("saturday_full", True) is not False
    if saturday_full and day.weekday() == 5:
        return CloseHarnessStepPlan(mode="full", reason="saturday_full")

    auto_weekday = subset_cfg.get("auto_weekday", True) is not False
    if auto_weekday and day.weekday() < 5:
        steps = _normalize_step_list(subset_cfg.get("weekday_steps"), DEFAULT_WEEKDAY_SUBSET)
        return CloseHarnessStepPlan(
            mode="subset",
            steps=steps,
            skip_close_layer_b=bool(subset_cfg.get("skip_close_layer_b", True)),
            reason="weekday_subset",
        )

    return CloseHarnessStepPlan(mode="full", reason="default_full")


def _normalize_step_list(raw: Any, default: tuple[str, ...]) -> set[str]:
    if isinstance(raw, (list, tuple)) and raw:
        known = {s for s in raw if s in CLOSE_HARNESS_STEPS}
        if known:
            return known
    return set(default)


def skipped_close_subset_step(step: str, *, plan: CloseHarnessStepPlan) -> dict[str, Any]:
    return {
        "skipped": True,
        "reason": f"close_subset:{plan.reason}:{step}",
        "job": step,
    }