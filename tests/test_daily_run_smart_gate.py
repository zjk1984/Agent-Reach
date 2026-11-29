# -*- coding: utf-8 -*-
"""AR-50 — October-class SMART gate regression locks (gate / deploy / protections).

Behavior-only locks aligned with the October 2026 optimization report and its
§建议的下周验证（SMART） checklist. No strategy or threshold changes in prod settings.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from agent_reach.daily_run.defensive_trim_guards import (
    defensive_trim_blocked_by_recovery_zone,
    mss_warmth_buy_block_reason,
)
from agent_reach.daily_run.harness_apply_gate import evaluate_apply_gate
from agent_reach.daily_run.intraday_min_cash import effective_intraday_min_cash_ratio
from agent_reach.daily_run.intraday_policy import intraday_audit_block_reason
from agent_reach.daily_run.protections.engine import protection_block_reason
from agent_reach.daily_run.sell_rules_whatif import evaluate_buy_deploy_step_up
from agent_reach.daily_run.validation_streak_deploy import render_deploy_tighten_feishu_line
from agent_reach.daily_run.watchlist_manager import (
    effective_watchlist_min,
    max_watchlist_size,
    watchlist_min_size,
)


def _october_min_cash_settings() -> dict:
    return {
        "technical_watch": {
            "min_cash_ratio_cap": {
                "enabled": True,
                "register_min_cash_ratio": 0.5,
                "relax_delta": 0.02,
                "rebound_mss_level": 55.0,
                "attack_min_cash_ratio": 0.35,
            }
        }
    }


def _step_up_payload(*, mtm_pnl: float = 800.0) -> dict:
    return {
        "skipped": False,
        "buy_notional_delta": -12_000,
        "baseline_excess_buy_mtm_pnl": mtm_pnl,
        "rows": [
            {
                "code": "000725",
                "actual_bought": 500,
                "hypothetical_bought": 0,
                "price": 4.0,
            }
        ],
    }


class TestSmartMinCashGate:
    def test_no_relax_when_lookback_below_rebound_mss(self, monkeypatch):
        monkeypatch.setattr(
            "agent_reach.daily_run.harness_policy.min_cash_ratio_default",
            lambda settings: 0.5,
        )
        effective, note = effective_intraday_min_cash_ratio(
            _october_min_cash_settings(),
            lookback_mss=54.0,
        )
        assert effective == pytest.approx(0.5)
        assert note is None

    def test_no_relax_when_tsp_retreat_active(self, monkeypatch):
        monkeypatch.setattr(
            "agent_reach.daily_run.harness_policy.min_cash_ratio_default",
            lambda settings: 0.5,
        )
        monkeypatch.setattr(
            "agent_reach.daily_run.intraday_min_cash.tsp_retreat_blocks_min_cash_relax",
            lambda *a, **k: True,
        )
        effective, note = effective_intraday_min_cash_ratio(
            _october_min_cash_settings(),
            lookback_mss=56.0,
        )
        assert effective == pytest.approx(0.5)
        assert note is None

    def test_relaxes_toward_attack_floor_when_mss_and_tsp_ok(self, monkeypatch):
        monkeypatch.setattr(
            "agent_reach.daily_run.intraday_min_cash.tsp_retreat_blocks_min_cash_relax",
            lambda *a, **k: False,
        )
        monkeypatch.setattr(
            "agent_reach.daily_run.harness_policy.min_cash_ratio_default",
            lambda settings: 0.5,
        )
        effective, note = effective_intraday_min_cash_ratio(
            _october_min_cash_settings(),
            lookback_mss=56.0,
        )
        assert effective == pytest.approx(0.35)
        assert note is not None
        assert "非 TSP 退潮" in note


class TestSmartAuditAndWarmthGate:
    def test_audit_fail_blocks_buy_not_sell(self):
        settings = {
            "harness_runtime": {
                "intraday_audit_policy": {"intraday_block_on_audit_fail": 1.0},
            }
        }
        report = {"audit_passed": False}
        buy_block = intraday_audit_block_reason(settings, report, trade_side="buy")
        sell_block = intraday_audit_block_reason(settings, report, trade_side="sell")
        assert buy_block is not None
        assert "买入" in buy_block or "审计" in buy_block
        assert sell_block is None

    def test_warmth_blocks_buy_only_not_defensive_sell_below_line(self):
        settings = {"harness": {"reading_signals": {"recovery_min_lookback": 50.0}}}
        signals = {"defensive_trim": True, "mss_forecast_miss": True}
        buy_block = mss_warmth_buy_block_reason(
            settings,
            lookback_mss=48.0,
            trade_signals=signals,
        )
        sell_block = defensive_trim_blocked_by_recovery_zone(
            settings,
            lookback_mss=48.0,
            trade_signals=signals,
        )
        assert buy_block is not None
        assert sell_block is None

    def test_warmth_allows_buy_at_or_above_line(self):
        settings = {"harness": {"reading_signals": {"recovery_min_lookback": 50.0}}}
        assert (
            mss_warmth_buy_block_reason(
                settings,
                lookback_mss=50.0,
                trade_signals={"defensive_trim": True},
            )
            is None
        )


class TestSmartDeployStepUpGate:
    def test_step_up_blocked_when_rolling_mtm_gate_fails(self):
        settings = {
            "quant_calibration": {
                "enabled": True,
                "rolling_mtm_gate_enabled": True,
                "rolling_mtm_min_sum": 0.0,
            }
        }
        with patch(
            "agent_reach.daily_run.quant_calibration.rolling_buy_mtm_gate",
            return_value=(False, "滚动5日少买MTM合计 -200 未验证加仓机会"),
        ), patch(
            "agent_reach.daily_run.quant_calibration.forecast_hit_rate_gate",
            return_value=(True, ""),
        ):
            out = evaluate_buy_deploy_step_up(
                _step_up_payload(),
                period_pnl=500.0,
                defensive_trim=False,
                settings=settings,
            )
        assert out["eligible"] is False
        assert any("MTM" in r for r in out["block_reasons"])

    def test_step_up_blocked_when_forecast_hit_rate_gate_fails(self):
        settings = {
            "quant_calibration": {
                "enabled": True,
                "forecast_hit_rate_gate_enabled": True,
                "forecast_hit_rate_min": 0.45,
            }
        }
        with patch(
            "agent_reach.daily_run.quant_calibration.rolling_buy_mtm_gate",
            return_value=(True, ""),
        ), patch(
            "agent_reach.daily_run.quant_calibration.forecast_hit_rate_gate",
            return_value=(False, "预测滚动命中率 30% 低于 45%，禁止 deploy step-up"),
        ):
            out = evaluate_buy_deploy_step_up(
                _step_up_payload(),
                period_pnl=500.0,
                defensive_trim=False,
                settings=settings,
            )
        assert out["eligible"] is False
        assert any("命中率" in r or "deploy step-up" in r for r in out["block_reasons"])

    def test_step_up_eligible_when_counterfactual_and_quant_gates_pass(self):
        settings = {
            "quant_calibration": {
                "enabled": True,
                "rolling_mtm_gate_enabled": True,
                "forecast_hit_rate_gate_enabled": True,
            }
        }
        with patch(
            "agent_reach.daily_run.quant_calibration.rolling_buy_mtm_gate",
            return_value=(True, ""),
        ), patch(
            "agent_reach.daily_run.quant_calibration.forecast_hit_rate_gate",
            return_value=(True, ""),
        ):
            out = evaluate_buy_deploy_step_up(
                _step_up_payload(mtm_pnl=1_200.0),
                period_pnl=800.0,
                defensive_trim=False,
                settings=settings,
            )
        assert out["eligible"] is True
        assert out["block_reasons"] == []

    def test_validation_streak_line_mentions_cash_guardrails(self):
        line = render_deploy_tighten_feishu_line(
            {
                "changed": True,
                "deploy_cap_before": 0.55,
                "deploy_cap": 0.45,
                "deploy_floor": 0.15,
                "reasons": ["指数预测区间连续未命中"],
            }
        )
        assert "现金护栏未绕过" in line


class TestSmartHarnessApplyGate:
    def test_apply_gate_blocks_policy_on_data_audit_fail(self):
        gate = evaluate_apply_gate(
            "data_audit",
            {
                "passed": False,
                "structured_review_complete": True,
                "issues": ["quote 过期"],
            },
            settings={"harness": {"apply_gate": {"enabled": True}}},
        )
        assert "policy" in gate.blocked_kinds
        assert "audit_failed" in gate.verification_signals


class TestSmartWatchlistBounds:
    def test_october_class_watchlist_min_default_five(self):
        settings = {"watchlist": {"min_size": 5, "max_size": 7}}
        assert watchlist_min_size(settings) == 5

    def test_max_watchlist_respects_total_symbol_cap(self):
        settings = {
            "watchlist": {"min_size": 5, "max_size": 7},
            "portfolio": {"max_total_symbols": 10},
        }
        portfolio = {
            "holdings": [
                {"code": "600001"},
                {"code": "600002"},
                {"code": "600003"},
            ],
            "watchlist": [],
        }
        assert max_watchlist_size(settings, portfolio) == 7
        assert effective_watchlist_min(settings, portfolio) == 5


class TestSmartProtectionLayer:
    def test_post_sell_cooldown_blocks_repeat_buy_while_sell_path_open(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from agent_reach.daily_run.protections.post_sell_cooldown import (
            evaluate_post_sell_cooldown,
        )

        settings = {
            "protections": {
                "enabled": True,
                "post_sell_cooldown": {
                    "enabled": True,
                    "min_scans_after_sell": 2,
                    "block_buy": True,
                    "block_sell": False,
                },
            }
        }
        prior = [
            {"trade_id": "T1", "code": "002415", "action": "sell", "portfolio_applied": True},
        ]
        now = datetime(2026, 10, 16, 10, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
        buy_lock = evaluate_post_sell_cooldown(
            code="002415",
            name="海康",
            side="buy",
            settings=settings,
            prior_trades=prior,
            now=now,
        )
        sell_lock = evaluate_post_sell_cooldown(
            code="002415",
            name="海康",
            side="sell",
            settings=settings,
            prior_trades=prior,
            now=now,
        )
        assert buy_lock is not None and buy_lock.lock is True
        assert sell_lock is None

    def test_protection_block_reason_surfaces_post_sell_cooldown(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        settings = {
            "protections": {
                "enabled": True,
                "post_sell_cooldown": {
                    "enabled": True,
                    "min_scans_after_sell": 2,
                },
            }
        }
        snapshot = {"macro_ctx": {"indices": {"sh000300": {"change_pct": 0.0}}}}
        report = {"code": "002415", "name": "海康"}
        prior = [
            {"trade_id": "T1", "code": "002415", "action": "sell", "portfolio_applied": True},
        ]
        now = datetime(2026, 10, 16, 10, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
        lock = protection_block_reason(
            snapshot=snapshot,
            report=report,
            side="buy",
            settings=settings,
            prior_trades=prior,
            now=now,
        )
        assert lock is not None
        assert lock.protection == "post_sell_cooldown"