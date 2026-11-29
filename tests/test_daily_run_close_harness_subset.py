# -*- coding: utf-8
"""AR-46: close harness weekday subset step selection."""

from __future__ import annotations

from datetime import date

import pytest

from agent_reach.daily_run.close_harness_skills import run_close_harness_refinements
from agent_reach.daily_run.close_harness_subset import (
    DEFAULT_WEEKDAY_SUBSET,
    resolve_close_harness_step_plan,
)


def _subset_settings(**overrides) -> dict:
    harness = {
        "enabled": True,
        "jobs": {"verify": True, "expert_consensus": True, "data_audit": True},
        "close_subset": {
            "enabled": True,
            "auto_weekday": True,
            "saturday_full": True,
            "skip_close_layer_b": True,
            "weekday_steps": list(DEFAULT_WEEKDAY_SUBSET),
        },
    }
    harness["close_subset"].update(overrides)
    return {"harness": harness, "expert_consensus": {"enabled": True}}


class TestCloseHarnessStepPlan:
    def test_disabled_returns_full(self):
        plan = resolve_close_harness_step_plan({"harness": {"close_subset": {"enabled": False}}})
        assert plan.mode == "full"
        assert plan.step_enabled("expert_consensus")

    def test_weekday_subset_monday(self):
        plan = resolve_close_harness_step_plan(_subset_settings(), run_date=date(2026, 12, 7))  # Mon
        assert plan.mode == "subset"
        assert plan.skip_close_layer_b is True
        assert plan.step_enabled("verify")
        assert not plan.step_enabled("expert_consensus")

    def test_saturday_full(self):
        plan = resolve_close_harness_step_plan(_subset_settings(), run_date=date(2026, 12, 12))  # Sat
        assert plan.mode == "full"
        assert plan.skip_close_layer_b is False
        assert plan.step_enabled("finance_close")

    def test_force_subset(self):
        plan = resolve_close_harness_step_plan(
            _subset_settings(force="subset"),
            run_date=date(2026, 12, 12),
        )
        assert plan.mode == "subset"
        assert not plan.step_enabled("expert_consensus")

    def test_force_full(self):
        plan = resolve_close_harness_step_plan(
            _subset_settings(force="full"),
            run_date=date(2026, 12, 7),
        )
        assert plan.mode == "full"

    def test_snapshot_trade_date(self):
        plan = resolve_close_harness_step_plan(
            _subset_settings(),
            snapshot={"trade_date": "2026-12-08"},
        )
        assert plan.mode == "subset"
        assert plan.reason == "weekday_subset"


class TestCloseHarnessRefinementsSubset:
    def test_skips_expert_on_weekday_subset(self):
        snap = {
            "trade_date": "2026-12-09",
            "name": "大盘",
            "expert_results": [{"name": "risk", "score": 40, "success": True}],
            "team_review": {"consensus_label": "观望"},
        }
        report = run_close_harness_refinements(
            verify={"name": "大盘", "deviations": []},
            snapshot=snap,
            settings=_subset_settings(),
            step_plan=resolve_close_harness_step_plan(_subset_settings(), run_date=date(2026, 12, 9)),
        )
        assert report.close_subset.get("mode") == "subset"
        assert report.expert_consensus.get("skipped") is True
        assert "close_subset" in (report.expert_consensus.get("reason") or "")

    def test_saturday_runs_expert_when_plan_full(self, harness_tmp, monkeypatch):
        import agent_reach.daily_run.harness as h

        hdir = harness_tmp
        monkeypatch.setattr(h, "harness_dir", lambda: hdir)
        monkeypatch.setattr(h, "_state_path", lambda: hdir / "harness_state.json")
        monkeypatch.setattr(h, "_refinements_path", lambda: hdir / "refinements.jsonl")
        snap = {
            "name": "澜起科技",
            "code": "688008",
            "expert_results": [
                {"name": "technical", "score": 68, "summary": "t", "success": True},
                {"name": "risk", "score": 36, "summary": "r", "success": True},
            ],
            "team_review": {"consensus_label": "可做", "score_range": [40, 60]},
        }
        plan = resolve_close_harness_step_plan(_subset_settings(), run_date=date(2026, 12, 12))
        assert plan.mode == "full"
        report = run_close_harness_refinements(
            verify={"name": "澜起科技"},
            snapshot=snap,
            settings=_subset_settings(),
            step_plan=plan,
        )
        assert report.expert_consensus.get("skipped") is not True


@pytest.fixture
def harness_tmp(tmp_path):
    hdir = tmp_path / "harness"
    hdir.mkdir(parents=True, exist_ok=True)
    return hdir