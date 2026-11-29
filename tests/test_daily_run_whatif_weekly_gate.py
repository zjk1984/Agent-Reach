# -*- coding: utf-8
"""AR-52: gate close what-if + rejected harness to Saturday."""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from agent_reach.daily_run.close_harness_skills import run_close_harness_refinements
from agent_reach.daily_run.rejected_strategies_harness import apply_rejected_strategies_harness_refinement
from agent_reach.daily_run.whatif_weekly_gate import (
    SKIP_NOTE,
    maybe_build_close_whatif_bundle,
    resolve_whatif_weekly_gate,
)


def _gate_settings(**overrides) -> dict:
    rejected = {
        "whatif_weekly_only": {
            "enabled": True,
            "auto_weekday": True,
            "saturday_full": True,
            "skip_close_rejected_harness": True,
        }
    }
    rejected["whatif_weekly_only"].update(overrides)
    return {"rejected_strategies": rejected, "harness": {"enabled": True}}


class TestWhatifWeeklyGateResolve:
    def test_disabled_allows_close(self):
        gate = resolve_whatif_weekly_gate(
            {"rejected_strategies": {"whatif_weekly_only": {"enabled": False}}},
            workflow="close",
            run_date=date(2026, 12, 7),
        )
        assert gate.skip_close_whatif is False

    def test_weekday_skips(self):
        gate = resolve_whatif_weekly_gate(_gate_settings(), workflow="close", run_date=date(2026, 12, 7))
        assert gate.skip_close_whatif is True
        assert gate.skip_close_rejected_harness is True
        assert gate.to_dict()["manifest_note"] == SKIP_NOTE

    def test_saturday_runs(self):
        gate = resolve_whatif_weekly_gate(_gate_settings(), workflow="close", run_date=date(2026, 12, 12))
        assert gate.skip_close_whatif is False

    def test_weekly_workflow_always_on(self):
        gate = resolve_whatif_weekly_gate(_gate_settings(), workflow="weekly", run_date=date(2026, 12, 7))
        assert gate.skip_close_whatif is False

    def test_force_skip(self):
        gate = resolve_whatif_weekly_gate(
            _gate_settings(force="skip"),
            workflow="close",
            run_date=date(2026, 12, 12),
        )
        assert gate.skip_close_whatif is True


class TestMaybeBuildCloseWhatifBundle:
    def test_weekday_returns_skipped_stubs(self):
        summary = {"as_of": "2026-12-08"}
        snap = {"trade_date": "2026-12-08"}
        with patch("agent_reach.daily_run.sell_rules_whatif.build_sell_rules_whatif") as mock_sell:
            sell, buy, friction, intraday_sell, gate = maybe_build_close_whatif_bundle(
                settings=_gate_settings(),
                snapshot=snap,
                summary=summary,
                baseline={},
                current=snap,
                intraday_trades=[],
                run_date=date(2026, 12, 8),
            )
            mock_sell.assert_not_called()
        assert gate.skip_close_whatif is True
        assert sell.get("skipped") is True
        assert buy.get("skipped") is True


class TestCloseHarnessWhatifGate:
    def test_skips_intraday_harness_jobs(self):
        snap = {
            "trade_date": "2026-12-08",
            "sell_rules_whatif": {"skipped": True, "skip_reason": SKIP_NOTE},
            "intraday_friction_whatif": {"skipped": True},
        }
        gate_meta = resolve_whatif_weekly_gate(
            _gate_settings(), workflow="close", run_date=date(2026, 12, 8)
        ).to_dict()
        report = run_close_harness_refinements(
            verify={"name": "大盘", "deviations": []},
            portfolio_summary=snap,
            settings=_gate_settings(),
            whatif_weekly_gate=gate_meta,
        )
        assert report.whatif_weekly_gate.get("skip_close_whatif") is True
        assert report.intraday_friction.get("skipped") is True
        assert SKIP_NOTE in (report.intraday_friction.get("reason") or "")


class TestRejectedHarnessGate:
    def test_close_source_skipped_on_weekday(self):
        out = apply_rejected_strategies_harness_refinement(
            title="bad",
            reason="test",
            source="close",
            settings=_gate_settings(),
            snapshot={"trade_date": "2026-12-09"},
        )
        assert out.get("skipped") is True
        assert out.get("job") == "rejected_strategies"

    def test_weekly_source_not_gated_on_weekday(self):
        out = apply_rejected_strategies_harness_refinement(
            title="bad",
            reason="test",
            source="weekly_auto",
            settings=_gate_settings(),
            snapshot={"trade_date": "2026-12-09"},
        )
        assert out.get("job") == "rejected_strategies"
        assert (out.get("reason") or "") != SKIP_NOTE