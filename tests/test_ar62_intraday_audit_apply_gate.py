# -*- coding: utf-8
"""AR-62 / M7: intraday audit hard gate on apply path only (verdict stays warn on scans)."""

from __future__ import annotations

import pytest

from agent_reach.daily_run.intraday import _decide_trade
from agent_reach.daily_run.intraday_policy import intraday_audit_block_reason
from agent_reach.daily_run.pipeline import evaluate_snapshot
from agent_reach.daily_run.verdict import compute_verdict


def _rich_snapshot(*, report_type: str, audit_passed: bool) -> dict:
    return {
        "report_type": report_type,
        "code": "688008",
        "name": "澜起科技",
        "as_of": "2026-11-29T02:00:00+00:00",
        "sources": {"quote": {"summary": "ok"}, "flow": {"summary": "ok"}, "sentiment": {"summary": "ok"}},
        "price": 70.0,
        "ma20": 68.0,
        "position_20d": 0.55,
        "volume_ratio": 1.2,
        "mss_breakdown": {"fx": 58, "flow": 58, "global": 58, "sentiment": 58},
        "mss_final": 58.0,
        "audit_passed": audit_passed,
        "structured_review_complete": True,
        "quote_fetch": {"coverage_pct": 100},
    }


class TestIntradayAuditVerdictWarnOnly:
    def test_intraday_audit_fail_does_not_block_verdict(self):
        settings = {"harness": {"runtime_overlay": False}}
        snap = _rich_snapshot(report_type="intraday", audit_passed=False)
        verdict = compute_verdict(snap, settings)
        assert verdict.blocked is False
        assert any("数据审计" in r for r in verdict.downgrade_reasons)

    def test_premarket_audit_fail_still_blocks_verdict(self):
        settings = {"harness": {"runtime_overlay": False}}
        snap = _rich_snapshot(report_type="premarket", audit_passed=False)
        snap["mss_final"] = 58.0
        verdict = compute_verdict(snap, settings)
        assert verdict.blocked is True

    def test_evaluate_snapshot_intraday_audit_fail_report_not_blocked(self, monkeypatch):
        from agent_reach.daily_run.auditor import AuditResult

        settings = {"harness": {"runtime_overlay": False}, "data_audit": {"intraday_block_on_audit_fail": False}}
        snap = _rich_snapshot(report_type="intraday", audit_passed=True)

        def _fail_audit(_snapshot, _settings, **kwargs):
            return AuditResult(passed=False, issues=["组合行情覆盖率 10% 低于阈值 80%"])

        monkeypatch.setattr("agent_reach.daily_run.pipeline.run_data_audit", _fail_audit)
        ev = evaluate_snapshot(snap, settings)
        assert ev["verdict"].blocked is False
        assert ev["report"]["audit_passed"] is False
        assert ev["report"]["blocked"] is False


class TestIntradayAuditApplyGate:
    def test_apply_blocks_buy_when_flag_enabled(self):
        settings = {"harness_runtime": {"intraday_audit_policy": {"intraday_block_on_audit_fail": 1.0}}}
        assert intraday_audit_block_reason(settings, {"audit_passed": False}, trade_side="buy")

    def test_apply_skips_block_when_flag_disabled(self):
        settings = {"data_audit": {"intraday_block_on_audit_fail": False}}
        assert intraday_audit_block_reason(settings, {"audit_passed": False}, trade_side="buy") is None

    def test_sell_never_audit_blocked(self):
        settings = {"harness_runtime": {"intraday_audit_policy": {"intraday_block_on_audit_fail": 1.0}}}
        assert intraday_audit_block_reason(settings, {"audit_passed": False}, trade_side="sell") is None

    def test_decide_trade_buy_blocked_only_via_audit_gate_when_enabled(self):
        class Verdict:
            blocked = False
            verdict = "可做"
            mss_final = 58.0

        settings = {
            "thresholds": {"macro_veto": 40, "aggressive_entry": 50, "min_cash_ratio": 0.2},
            "trading": {"friction_min_return_pct": 0.001},
            "schedule": {"trade_min_scans": 2},
            "harness_runtime": {
                "intraday_audit_policy": {"intraday_block_on_audit_fail": 1.0},
                "trend_policy": {
                    "buy_trends": ["rising", "turning_up"],
                    "sell_trends": ["falling"],
                    "trend_min_points": 2,
                    "trend_delta_threshold": 1.0,
                },
                "expected_return_policy": {
                    "exp_return_base": 0.015,
                    "exp_return_slope": 0.001,
                    "exp_return_veto": -0.02,
                    "exp_return_neutral": 0.005,
                },
            },
        }
        decision = _decide_trade(
            lookback_mss=60.0,
            trend="rising",
            verdict=Verdict(),
            report={
                "code": "688008",
                "name": "澜起",
                "blocked": False,
                "audit_passed": False,
            },
            snapshot={
                "code": "688008",
                "report_type": "intraday",
                "portfolio": {"cash_ratio": 0.6, "cash": 60000, "total": 100000, "holdings": []},
            },
            settings=settings,
            trade_index=1,
            expected_return_pct=0.02,
        )
        assert decision.action == "hold"
        assert decision.block_kind == "audit"
        assert "审计" in decision.reasoning

    def test_decide_trade_buy_not_audit_blocked_when_flag_off_despite_audit_fail(self):
        class Verdict:
            blocked = False
            verdict = "可做"
            mss_final = 58.0

        settings = {
            "thresholds": {"macro_veto": 40, "aggressive_entry": 50, "min_cash_ratio": 0.2},
            "trading": {"friction_min_return_pct": 0.001},
            "schedule": {"trade_min_scans": 2},
            "data_audit": {"intraday_block_on_audit_fail": False},
            "harness_runtime": {
                "trend_policy": {
                    "buy_trends": ["rising", "turning_up"],
                    "sell_trends": ["falling"],
                    "trend_min_points": 2,
                    "trend_delta_threshold": 1.0,
                },
                "expected_return_policy": {
                    "exp_return_base": 0.015,
                    "exp_return_slope": 0.001,
                    "exp_return_veto": -0.02,
                    "exp_return_neutral": 0.005,
                },
            },
        }
        decision = _decide_trade(
            lookback_mss=60.0,
            trend="rising",
            verdict=Verdict(),
            report={
                "code": "688008",
                "name": "澜起",
                "blocked": False,
                "audit_passed": False,
            },
            snapshot={
                "code": "688008",
                "report_type": "intraday",
                "portfolio": {"cash_ratio": 0.6, "cash": 60000, "total": 100000, "holdings": []},
            },
            settings=settings,
            trade_index=1,
            expected_return_pct=0.02,
        )
        assert decision.block_kind != "audit"