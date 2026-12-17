# -*- coding: utf-8
"""Orchestrate close-phase harness skills (verify / improve / audit)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from agent_reach.daily_run.auditor import AuditResult
from agent_reach.daily_run.close_harness_subset import (
    CloseHarnessStepPlan,
    resolve_close_harness_step_plan,
    skipped_close_subset_step,
)
from agent_reach.daily_run.close_improvements import CloseImprovements
from agent_reach.daily_run.harness_skill_base import effective_overlay_snapshot
from agent_reach.daily_run.settings import effective_settings, load_settings


@dataclass
class CloseHarnessSkillsReport:
    verify: dict[str, Any] = field(default_factory=dict)
    close_improve: dict[str, Any] = field(default_factory=dict)
    reading_signals: dict[str, Any] = field(default_factory=dict)
    data_audit: dict[str, Any] = field(default_factory=dict)
    watchlist_adjust: dict[str, Any] = field(default_factory=dict)
    watchlist_intel: dict[str, Any] = field(default_factory=dict)
    pnl_overview: dict[str, Any] = field(default_factory=dict)
    pnl_target: dict[str, Any] = field(default_factory=dict)
    intraday_friction: dict[str, Any] = field(default_factory=dict)
    intraday_sell: dict[str, Any] = field(default_factory=dict)
    finance_close: dict[str, Any] = field(default_factory=dict)
    finance_ledger_prep: dict[str, Any] = field(default_factory=dict)
    finance_ledger: dict[str, Any] = field(default_factory=dict)
    expert_consensus: dict[str, Any] = field(default_factory=dict)
    market_emotion: dict[str, Any] = field(default_factory=dict)
    close_layer_a: dict[str, Any] = field(default_factory=dict)
    effective_overlay: dict[str, Any] = field(default_factory=dict)
    whatif_weekly_gate: dict[str, Any] = field(default_factory=dict)
    close_subset: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verify": self.verify,
            "close_improve": self.close_improve,
            "reading_signals": self.reading_signals,
            "data_audit": self.data_audit,
            "watchlist_adjust": self.watchlist_adjust,
            "watchlist_intel": self.watchlist_intel,
            "pnl_overview": self.pnl_overview,
            "pnl_target": self.pnl_target,
            "intraday_friction": self.intraday_friction,
            "intraday_sell": self.intraday_sell,
            "finance_close": self.finance_close,
            "finance_ledger_prep": self.finance_ledger_prep,
            "finance_ledger": self.finance_ledger,
            "expert_consensus": self.expert_consensus,
            "market_emotion": self.market_emotion,
            "close_layer_a": self.close_layer_a,
            "effective_overlay": self.effective_overlay,
            "whatif_weekly_gate": self.whatif_weekly_gate,
            "close_subset": self.close_subset,
            "total_changes": sum(
                int((block or {}).get("changes") or 0)
                for block in (
                    self.verify,
                    self.close_improve,
                    self.reading_signals,
                    self.data_audit,
                    self.watchlist_adjust,
                    self.watchlist_intel,
                    self.pnl_overview,
                    self.pnl_target,
                    self.intraday_friction,
                    self.intraday_sell,
                    self.finance_close,
                    self.finance_ledger_prep,
                    self.finance_ledger,
                    self.expert_consensus,
                    self.market_emotion,
                    self.close_layer_a,
                )
                if not (block or {}).get("skipped")
            ),
        }


def run_close_harness_refinements(
    *,
    verify: dict[str, Any],
    improvements: Optional[CloseImprovements] = None,
    audit: Optional[AuditResult | dict[str, Any]] = None,
    forecast_review: Optional[dict[str, Any]] = None,
    watchlist_adjust: Optional[dict[str, Any]] = None,
    portfolio_summary: Optional[dict[str, Any]] = None,
    pnl_target_cycle: Optional[dict[str, Any]] = None,
    snapshot: Optional[dict[str, Any]] = None,
    market_review: Optional[dict[str, Any]] = None,
    settings: Optional[dict[str, Any]] = None,
    whatif_weekly_gate: Optional[dict[str, Any]] = None,
    step_plan: Optional[CloseHarnessStepPlan] = None,
) -> CloseHarnessSkillsReport:
    """Run verify / close_improve / data_audit harness refinements after close."""
    cfg = effective_settings(settings or load_settings())
    plan = step_plan or resolve_close_harness_step_plan(cfg, snapshot=snapshot)
    report = CloseHarnessSkillsReport(close_subset=plan.to_dict())
    if whatif_weekly_gate:
        report.whatif_weekly_gate = dict(whatif_weekly_gate)
    skip_whatif_harness = bool((whatif_weekly_gate or {}).get("skip_close_whatif"))
    whatif_harness_reason = (
        (whatif_weekly_gate or {}).get("manifest_note")
        or (whatif_weekly_gate or {}).get("reason")
        or "whatif_weekly_only"
    )

    from agent_reach.daily_run.verify_harness import apply_verify_harness_refinement

    if plan.step_enabled("verify"):
        report.verify = apply_verify_harness_refinement(
            verify,
            settings=cfg,
            forecast_review=forecast_review,
        )
    else:
        report.verify = skipped_close_subset_step("verify", plan=plan)

    if improvements is not None and improvements.items:
        if plan.step_enabled("close_improve"):
            from agent_reach.daily_run.close_improve_harness import apply_close_improve_harness_refinement

            report.close_improve = apply_close_improve_harness_refinement(
                improvements,
                settings=cfg,
                forecast_review=forecast_review,
            )
        else:
            report.close_improve = skipped_close_subset_step("close_improve", plan=plan)

    from agent_reach.daily_run.harness_reading_signals import apply_reading_harness_refinement

    if plan.step_enabled("reading_signals"):
        report.reading_signals = apply_reading_harness_refinement(settings=cfg)
    else:
        report.reading_signals = skipped_close_subset_step("reading_signals", plan=plan)

    if audit is not None:
        if plan.step_enabled("data_audit"):
            from agent_reach.daily_run.data_audit_harness import apply_data_audit_harness_refinement

            report.data_audit = apply_data_audit_harness_refinement(audit, settings=cfg)
        else:
            report.data_audit = skipped_close_subset_step("data_audit", plan=plan)

    if market_review is not None:
        if plan.step_enabled("market_emotion"):
            from agent_reach.daily_run.market_emotion_harness import apply_market_emotion_harness_refinement

            report.market_emotion = apply_market_emotion_harness_refinement(
                market_review,
                portfolio_summary=portfolio_summary,
                settings=cfg,
            )
        else:
            report.market_emotion = skipped_close_subset_step("market_emotion", plan=plan)

    if watchlist_adjust is not None:
        if plan.step_enabled("watchlist_adjust"):
            from agent_reach.daily_run.watchlist_adjust_harness import apply_watchlist_adjust_harness_refinement

            report.watchlist_adjust = apply_watchlist_adjust_harness_refinement(
                watchlist_adjust,
                settings=cfg,
            )
        else:
            report.watchlist_adjust = skipped_close_subset_step("watchlist_adjust", plan=plan)

    intel_by_code = dict((snapshot or {}).get("watchlist_intel") or {})
    if not intel_by_code and portfolio_summary is not None:
        intel_by_code = dict(portfolio_summary.get("watchlist_intel") or {})
    if intel_by_code:
        if plan.step_enabled("watchlist_intel"):
            from agent_reach.daily_run.watchlist_intel_harness import apply_watchlist_intel_harness_refinement

            report.watchlist_intel = apply_watchlist_intel_harness_refinement(
                intel_by_code,
                adjust=watchlist_adjust,
                settings=cfg,
            )
        else:
            report.watchlist_intel = skipped_close_subset_step("watchlist_intel", plan=plan)

    if portfolio_summary is not None:
        harness_cfg = cfg.get("harness") or {}
        jobs = harness_cfg.get("jobs") or {}

        if plan.step_enabled("pnl_overview"):
            from agent_reach.daily_run.pnl_overview_harness import apply_pnl_overview_harness_refinement

            report.pnl_overview = apply_pnl_overview_harness_refinement(
                portfolio_summary,
                settings=cfg,
            )
        else:
            report.pnl_overview = skipped_close_subset_step("pnl_overview", plan=plan)

        if plan.step_enabled("pnl_target"):
            from agent_reach.daily_run.pnl_target_harness import apply_pnl_target_harness_refinement

            report.pnl_target = apply_pnl_target_harness_refinement(
                portfolio_summary,
                settings=cfg,
                cycle=pnl_target_cycle,
            )
        else:
            report.pnl_target = skipped_close_subset_step("pnl_target", plan=plan)

        from agent_reach.daily_run.intraday_friction_harness import apply_intraday_friction_harness_refinement

        if skip_whatif_harness:
            report.intraday_friction = {
                "skipped": True,
                "reason": whatif_harness_reason,
                "job": "intraday_friction",
            }
            report.intraday_sell = {
                "skipped": True,
                "reason": whatif_harness_reason,
                "job": "intraday_sell",
            }
        else:
            if plan.step_enabled("intraday_friction") and jobs.get("intraday_friction", True):
                report.intraday_friction = apply_intraday_friction_harness_refinement(
                    portfolio_summary,
                    settings=cfg,
                )
            elif not plan.step_enabled("intraday_friction"):
                report.intraday_friction = skipped_close_subset_step("intraday_friction", plan=plan)

            from agent_reach.daily_run.intraday_sell_harness import apply_intraday_sell_harness_refinement

            if plan.step_enabled("intraday_sell") and jobs.get("intraday_sell", True):
                report.intraday_sell = apply_intraday_sell_harness_refinement(
                    portfolio_summary,
                    settings=cfg,
                )
            elif not plan.step_enabled("intraday_sell"):
                report.intraday_sell = skipped_close_subset_step("intraday_sell", plan=plan)

        if plan.step_enabled("finance_close"):
            from agent_reach.daily_run.finance_close_harness import apply_finance_close_harness_refinement

            report.finance_close = apply_finance_close_harness_refinement(
                portfolio_summary,
                settings=cfg,
            )
        else:
            report.finance_close = skipped_close_subset_step("finance_close", plan=plan)

        if plan.step_enabled("finance_ledger_prep"):
            from agent_reach.daily_run.finance_ledger_prep_harness import apply_finance_ledger_prep_harness_refinement

            report.finance_ledger_prep = apply_finance_ledger_prep_harness_refinement(
                portfolio_summary,
                settings=cfg,
            )
        else:
            report.finance_ledger_prep = skipped_close_subset_step("finance_ledger_prep", plan=plan)

        if plan.step_enabled("finance_ledger"):
            from agent_reach.daily_run.finance_ledger_harness import apply_finance_ledger_harness_refinement

            report.finance_ledger = apply_finance_ledger_harness_refinement(
                portfolio_summary,
                settings=cfg,
            )
        else:
            report.finance_ledger = skipped_close_subset_step("finance_ledger", plan=plan)

    if snapshot is not None:
        if plan.step_enabled("expert_consensus"):
            from agent_reach.daily_run.expert_consensus_harness import apply_expert_consensus_harness_refinement

            report.expert_consensus = apply_expert_consensus_harness_refinement(
                snapshot,
                settings=cfg,
                workflow="close",
            )
        else:
            report.expert_consensus = skipped_close_subset_step("expert_consensus", plan=plan)

    report.effective_overlay = effective_overlay_snapshot(cfg)
    return report


def run_close_layer_a_refinement(
    close_evidence: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
    step_plan: Optional[CloseHarnessStepPlan] = None,
) -> dict[str, Any]:
    """Residual close job refine (portfolio PnL only when specialized jobs enabled)."""
    from agent_reach.daily_run.harness import refine_after_job

    cfg = effective_settings(settings or load_settings())
    plan = step_plan or resolve_close_harness_step_plan(
        cfg, snapshot=close_evidence.get("snapshot") if isinstance(close_evidence.get("snapshot"), dict) else None
    )
    if not plan.step_enabled("close_layer_a"):
        return skipped_close_subset_step("close_layer_a", plan=plan)
    harness_cfg = cfg.get("harness") or {}
    if harness_cfg.get("enabled") is False:
        return {"skipped": True, "reason": "harness disabled", "job": "close"}
    jobs = harness_cfg.get("jobs") or {}
    if isinstance(jobs, dict) and jobs.get("close") is False:
        return {"skipped": True, "reason": "job close disabled in harness.jobs", "job": "close"}

    return refine_after_job("close", evidence=close_evidence, settings=cfg)
