# -*- coding: utf-8
"""Ops job_health Feishu + auto-resume behavior."""

from __future__ import annotations

import json
from datetime import date, datetime
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from agent_reach.daily_run import job_health as jh


def test_feishu_ops_notify_skips_without_credentials():
    settings = {"ops": {"push_job_health_fail": True}}
    with patch("agent_reach.integrations.feishu.feishu_mode", return_value=None):
        assert jh.feishu_ops_notify_enabled(settings) is False
        out = jh.notify_scheduled_job_failure(
            "close",
            error="boom",
            streak=1,
            settings=settings,
        )
    assert out == {"skipped": True, "reason": "feishu_unconfigured_or_disabled"}


def test_feishu_ops_notify_respects_push_flag():
    settings = {"ops": {"push_job_health_fail": False}}
    with patch("agent_reach.integrations.feishu.feishu_mode", return_value="webhook"):
        assert jh.feishu_ops_notify_enabled(settings) is False


@patch("agent_reach.integrations.feishu.send_card", return_value={"code": 0})
@patch("agent_reach.integrations.feishu.feishu_mode", return_value="webhook")
def test_notify_scheduled_job_failure_sends(_mode, send_card):
    settings = {"ops": {"push_job_health_fail": True}}
    out = jh.notify_scheduled_job_failure(
        "morning",
        error="timeout",
        streak=2,
        settings=settings,
        config=MagicMock(),
    )
    assert out == {"code": 0}
    send_card.assert_called_once()
    args, kwargs = send_card.call_args
    assert "morning" in args[1]
    assert kwargs.get("template") == "red"


def test_assess_job_health_stale_close():
    settings = {"trade_calendar": {"enabled": False}}
    today = date(2026, 10, 20)
    prev = date(2026, 10, 19)
    jobs = {
        "close": {
            "consecutive_failures": 0,
            "last_success_at": "2026-10-16T10:30:00+00:00",
        },
    }
    with patch.object(jh, "today_shanghai", return_value=today), patch.object(
        jh, "trading_day_before", return_value=prev
    ):
        ok, detail = jh.assess_job_health_entry("close", settings=settings, jobs=jobs)
    assert not ok
    assert "2026-10-16" in detail


def test_assess_job_health_maps_weekend_timestamp_to_prev_trading_day():
    """2026-10-19 precheck: close stamped Sat 10-17 CST still counts as Fri session."""
    settings = {"trade_calendar": {"enabled": True}}
    today = date(2026, 10, 19)
    prev = date(2026, 10, 16)
    jobs = {
        "close": {
            "consecutive_failures": 0,
            "last_success_at": "2026-10-17T08:31:57+00:00",
        },
    }
    with patch.object(jh, "today_shanghai", return_value=today), patch.object(
        jh, "trading_day_before", return_value=prev
    ):
        ok, detail = jh.assess_job_health_entry("close", settings=settings, jobs=jobs)
    assert ok, detail


def test_assess_job_health_ignores_stale_streak_when_last_success_fresh():
    settings = {"trade_calendar": {"enabled": True}}
    today = date(2026, 10, 19)
    prev = date(2026, 10, 16)
    jobs = {
        "morning": {
            "consecutive_failures": 1,
            "last_error": "audit",
            "last_success_at": "2026-10-17T00:18:21+00:00",
        },
    }
    with patch.object(jh, "today_shanghai", return_value=today), patch.object(
        jh, "trading_day_before", return_value=prev
    ):
        ok, detail = jh.assess_job_health_entry("morning", settings=settings, jobs=jobs)
    assert ok, detail


def test_record_job_outcome_success_clears_morning_streak(tmp_path, monkeypatch):
    path = tmp_path / "job_health.json"
    path.write_text(
        '{"jobs": {"morning": {"consecutive_failures": 2, "last_error": "audit", '
        '"last_success_at": "2026-10-17T00:18:21+00:00"}}}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(jh, "health_path", lambda: path)
    session = date(2026, 10, 19)
    with patch.object(jh, "today_shanghai", return_value=session), patch.object(
        jh,
        "_shanghai_now",
        return_value=datetime(2026, 10, 29, 7, 0, tzinfo=ZoneInfo("Asia/Shanghai")),
    ):
        streak = jh.record_job_outcome("morning", success=True)
    assert streak == 0
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["jobs"]["morning"]["consecutive_failures"] == 0
    assert data["jobs"]["morning"]["last_error"] is None
    assert jh.shanghai_date_of_iso(data["jobs"]["morning"]["last_success_at"]) == session


def test_morning_precheck_before_0830_expects_prev_session_only():
    settings = {"trade_calendar": {"enabled": False}}
    today = date(2026, 10, 20)
    prev = date(2026, 10, 19)
    jobs = {
        "morning": {
            "consecutive_failures": 0,
            "last_success_at": "2026-10-19T00:30:00+00:00",
        },
    }
    early = datetime(2026, 10, 20, 6, 50, tzinfo=ZoneInfo("Asia/Shanghai"))
    with patch.object(jh, "today_shanghai", return_value=today), patch.object(
        jh, "trading_day_before", return_value=prev
    ), patch.object(
        jh, "is_trading_day", return_value=(True, "ok")
    ), patch.object(jh, "_shanghai_now", return_value=early):
        ok, detail = jh.assess_job_health_entry("morning", settings=settings, jobs=jobs)
    assert ok, detail


def test_close_precheck_before_close_session_expects_prev_only():
    settings = {"trade_calendar": {"enabled": False}}
    today = date(2026, 10, 20)
    prev = date(2026, 10, 19)
    jobs = {
        "close": {
            "consecutive_failures": 0,
            "last_success_at": "2026-10-19T10:30:00+00:00",
        },
    }
    morning_open = datetime(2026, 10, 20, 9, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    with patch.object(jh, "today_shanghai", return_value=today), patch.object(
        jh, "trading_day_before", return_value=prev
    ), patch.object(
        jh, "is_trading_day", return_value=(True, "ok")
    ), patch.object(jh, "_shanghai_now", return_value=morning_open):
        ok, detail = jh.assess_job_health_entry("close", settings=settings, jobs=jobs)
    assert ok, detail
    jobs2 = {
        "close": {
            "consecutive_failures": 0,
            "last_success_at": "2026-10-16T10:30:00+00:00",
        },
    }
    with patch.object(jh, "today_shanghai", return_value=today), patch.object(
        jh, "trading_day_before", return_value=prev
    ), patch.object(
        jh, "is_trading_day", return_value=(True, "ok")
    ), patch.object(jh, "_shanghai_now", return_value=morning_open):
        ok2, _ = jh.assess_job_health_entry("close", settings=settings, jobs=jobs2)
    assert not ok2


def test_reconcile_stale_job_health_persists(tmp_path, monkeypatch):
    settings = {"trade_calendar": {"enabled": True}}
    today = date(2026, 10, 19)
    prev = date(2026, 10, 16)
    path = tmp_path / "job_health.json"
    path.write_text(
        '{"jobs": {"morning": {"consecutive_failures": 1, "last_error": "x", '
        '"last_success_at": "2026-10-17T00:18:21+00:00"}}}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(jh, "health_path", lambda: path)
    with patch.object(jh, "today_shanghai", return_value=today), patch.object(
        jh, "trading_day_before", return_value=prev
    ):
        assert jh.reconcile_stale_job_health(settings=settings) is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["jobs"]["morning"]["consecutive_failures"] == 0
    assert data["jobs"]["morning"]["last_error"] is None


def test_close_has_resumable_checkpoint(tmp_path, monkeypatch):
    from agent_reach.daily_run import job_checkpoint as jc

    ck_dir = tmp_path / "checkpoints"
    ck_dir.mkdir()
    day = "2026-10-20"
    path = ck_dir / f"close_{day}.json"
    path.write_text(
        '{"job":"close","date":"2026-10-20","steps":{"688008":{"status":"done"},"002273":{"status":"pending"}}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(jc, "step_checkpoint_dir", lambda: ck_dir)
    monkeypatch.setattr(jc, "today_shanghai", lambda: date(2026, 10, 20))
    assert jh.close_has_resumable_checkpoint() is True


def test_attempt_auto_resume_close_skips_when_disabled():
    settings = {"ops": {"auto_resume_close": False}}
    with patch.object(jh, "close_has_resumable_checkpoint", return_value=True):
        out = jh.attempt_auto_resume_close(settings=settings)
    assert out["skipped"] and out["reason"] == "auto_resume_close_disabled"


@patch("agent_reach.daily_run.schedule.run_scheduled", return_value={"job": "close", "ok": True})
def test_attempt_auto_resume_close_runs_schedule(run_scheduled):
    settings = {"ops": {"auto_resume_close": True}}
    with patch.object(jh, "close_has_resumable_checkpoint", return_value=True):
        out = jh.attempt_auto_resume_close(settings=settings, push=False)
    assert out["resumed"] is True
    run_scheduled.assert_called_once_with(
        "close",
        push=False,
        config=None,
        auto_heal=False,
    )


@patch("agent_reach.daily_run.job_health.notify_ops_precheck_fail")
def test_precheck_main_notifies_on_fail(notify_mock, capsys):
    from agent_reach.daily_run import ops_trading_day_precheck as pre

    fail = pre.CheckResult("disk", False, "low space")
    with patch.object(
        pre,
        "run_precheck",
        return_value=([fail], 1),
    ), patch.object(pre, "load_settings", return_value={"ops": {}}):
        code = pre.main(["--force-non-trading", "--no-fetch"])
    assert code == 1
    notify_mock.assert_called_once()


@patch("agent_reach.daily_run.job_health.notify_ops_precheck_fail")
def test_precheck_main_skips_notify_on_pass(notify_mock):
    from agent_reach.daily_run import ops_trading_day_precheck as pre

    ok = pre.CheckResult("git", True, "fine")
    with patch.object(pre, "run_precheck", return_value=([ok], 0)):
        code = pre.main(["--force-non-trading", "--no-fetch"])
    assert code == 0
    notify_mock.assert_not_called()
