# -*- coding: utf-8
"""One-click morning / close workflows for daily_run_skill."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.close_cards import close_card_layout_enabled
from agent_reach.daily_run.pipeline import evaluate_snapshot, render_symbol_decision_markdown
from agent_reach.daily_run.report_push import (
    push_report_sections,
    render_close_sections,
    render_morning_sections,
    split_push_enabled,
)
from agent_reach.daily_run.settings import effective_settings, load_settings
from agent_reach.daily_run.close_code_review import render_code_review_markdown
from agent_reach.daily_run.close_research import render_research_markdown, run_exa_research
from agent_reach.daily_run.curve_analysis import analyze_intraday_curve, render_curve_markdown
from agent_reach.daily_run.experience import append_experience_entry, render_experience_markdown
from agent_reach.daily_run.team import (
    enrich_with_team_or_experts,
    expert_card_enabled,
    render_team_markdown,
    team_first_enabled,
)
from agent_reach.daily_run.verify import render_close_verify_markdown, verify_snapshots

try:
    from loguru import logger
except ImportError:  # pragma: no cover
    import logging

    logger = logging.getLogger("agent_reach.daily_run.workflows")


def _workflow_harness_error(errors: list[str], context: str, exc: BaseException) -> None:
    msg = f"{context}: {exc}"
    errors.append(msg)
    logger.warning("daily-run workflow harness error: {}", msg)


def _default_baseline_path() -> Path:
    return Path.home() / ".agent-reach" / "daily_run" / "last_morning.json"


def _baseline_session_date(data: dict[str, Any]) -> Optional[date]:
    """Best-effort trading session date embedded in a morning baseline snapshot."""
    for key in ("morning_date", "baseline_saved_at", "as_of"):
        raw = data.get(key)
        if not raw:
            continue
        try:
            return date.fromisoformat(str(raw)[:10])
        except ValueError:
            continue
    return None


def _load_morning_baseline_from_holdings(*, session: Optional[date] = None) -> Optional[dict[str, Any]]:
    """Load the newest per-symbol morning baseline for current portfolio holdings."""
    import json

    from agent_reach.daily_run.snapshot_builder import _normalize_code, load_portfolio
    from agent_reach.daily_run.trade_calendar import today_shanghai

    day = session or today_shanghai()
    pf = load_portfolio() or {}
    codes = [
        _normalize_code(str(h.get("code") or ""))
        for h in (pf.get("holdings") or [])
        if isinstance(h, dict) and _normalize_code(str(h.get("code") or ""))
    ]
    best: Optional[dict[str, Any]] = None
    best_at = ""
    for code in codes:
        per = morning_baseline_path(code)
        if not per.is_file():
            continue
        try:
            data = json.loads(per.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(data, dict):
            continue
        if _baseline_session_date(data) != day:
            continue
        saved = str(data.get("baseline_saved_at") or data.get("as_of") or "")
        if saved >= best_at:
            best = data
            best_at = saved
    return best


def _holdings_baseline_snapshot(holdings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from agent_reach.daily_run.snapshot_builder import _normalize_code

    out: list[dict[str, Any]] = []
    for h in holdings:
        code = _normalize_code(str(h.get("code", "")))
        if not code:
            continue
        row: dict[str, Any] = {
            "code": code,
            "name": h.get("name") or code,
        }
        for key in (
            "shares",
            "cost",
            "price",
            "change_pct",
            "market_value",
            "unrealized_pnl",
            "quote_source",
        ):
            if h.get(key) is not None:
                row[key] = h[key]
        shares = row.get("shares")
        price = row.get("price")
        if shares is not None and price is not None and row.get("market_value") is None:
            row["market_value"] = round(int(shares) * float(price), 2)
        out.append(row)
    return out


def _merge_holdings_for_baseline(
    snap_holdings: list[dict[str, Any]],
    cfg_holdings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge morning snapshot quotes onto live portfolio.json holdings."""
    from agent_reach.daily_run.snapshot_builder import _normalize_code

    snap_by_code: dict[str, dict[str, Any]] = {}
    for h in snap_holdings:
        code = _normalize_code(str(h.get("code", "")))
        if code:
            snap_by_code[code] = dict(h)

    merged: list[dict[str, Any]] = []
    for h in cfg_holdings:
        code = _normalize_code(str(h.get("code", "")))
        if not code:
            continue
        row = dict(h)
        snap = snap_by_code.get(code)
        if snap:
            for key in ("price", "change_pct", "market_value", "quote_source"):
                if snap.get(key) is not None:
                    row[key] = snap[key]
        merged.append(row)
    return merged


def enrich_morning_baseline(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Ensure morning baseline carries portfolio total and a holdings snapshot."""
    from agent_reach.daily_run.portfolio_manager import _recalc_totals
    from agent_reach.daily_run.snapshot_builder import load_portfolio
    from agent_reach.daily_run.symbols import build_enriched_symbols

    baseline = dict(snapshot)
    pf_block = dict(baseline.get("portfolio") or {})
    pf_cfg = load_portfolio()

    snap_holdings = list(pf_block.get("holdings") or baseline.get("holdings") or [])
    cfg_holdings = list(pf_cfg.get("holdings") or [])
    merged = _merge_holdings_for_baseline(snap_holdings, cfg_holdings)
    holdings = _holdings_baseline_snapshot(merged)
    missing_codes = [
        str(h.get("code") or "")
        for h in holdings
        if h.get("code") and h.get("price") is None
    ]
    if missing_codes:
        from agent_reach.daily_run.quote_fetch import fetch_quotes_map
        from agent_reach.daily_run.settings import load_settings

        quotes = fetch_quotes_map(missing_codes, settings=load_settings()).quotes
        for h in holdings:
            code = str(h.get("code") or "")
            q = quotes.get(code) or {}
            if h.get("price") is None and q.get("price") is not None:
                h["price"] = q["price"]
            if h.get("change_pct") is None and q.get("change_pct") is not None:
                h["change_pct"] = q["change_pct"]
            shares = h.get("shares")
            price = h.get("price")
            if shares is not None and price is not None and h.get("market_value") is None:
                h["market_value"] = round(int(shares) * float(price), 2)

    pf_work: dict[str, Any] = {
        "total": pf_cfg.get("total") if pf_cfg.get("total") is not None else pf_block.get("total"),
        "cash": pf_cfg.get("cash") if pf_cfg.get("cash") is not None else pf_block.get("cash"),
        "cash_ratio": (
            pf_cfg.get("cash_ratio")
            if pf_cfg.get("cash_ratio") is not None
            else pf_block.get("cash_ratio")
        ),
        "holdings": holdings,
    }
    if holdings:
        _recalc_totals(pf_work, build_enriched_symbols(baseline))
    baseline["portfolio"] = pf_work

    if baseline.get("watchlist") is None:
        watchlist = pf_cfg.get("watchlist") or []
        if watchlist:
            baseline["watchlist"] = [dict(w) for w in watchlist]

    baseline.setdefault(
        "baseline_saved_at",
        baseline.get("as_of") or datetime.now(timezone.utc).isoformat(),
    )
    return baseline


def _attach_intraday_scans(snapshot: dict[str, Any], *, code: Optional[str] = None) -> dict[str, Any]:
    """Merge today's intraday scans into close snapshot (source of truth)."""
    from agent_reach.daily_run.intraday import load_state

    enriched = dict(snapshot)
    sym = code or enriched.get("code")
    state = load_state(code=sym)
    if not state.scans:
        return enriched
    enriched["intraday_scans"] = state.scans
    enriched["mss_intraday_actual"] = [
        float(s["mss_final"]) for s in state.scans if s.get("mss_final") is not None
    ]
    return enriched


def run_morning(
    snapshot: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
    doctor_channels: Optional[dict[str, dict]] = None,
    plugin_names: Optional[list[str]] = None,
    team_first: Optional[bool] = None,
    push: bool = True,
    start_notify: bool = True,
    skip_narrative: bool = False,
    title: Optional[str] = None,
    config=None,
    include_news_pulse: bool = True,
) -> dict[str, Any]:
    """
    Full morning pipeline:
    snapshot → audit/verdict/gate → Feishu push
    """
    cfg = effective_settings(settings)
    steps: list[str] = []
    morning_harness_errors: list[str] = []

    if start_notify and push:
        _send_start_notification(config, cfg)
        steps.append("start_notify")

    snapshot = dict(snapshot)
    snapshot.setdefault("report_type", "premarket")
    snapshot.setdefault("as_of", datetime.now(timezone.utc).isoformat())

    if team_first is None:
        use_team = team_first_enabled(cfg, workflow="morning")
    else:
        from agent_reach.daily_run.team import experts_enabled

        use_team = bool(team_first) and experts_enabled(cfg, workflow="morning")

    enriched, expert_steps = enrich_with_team_or_experts(
        snapshot,
        cfg,
        workflow="morning",
        plugin_names=plugin_names,
        team_first=use_team if team_first is not None else None,
    )
    steps.extend(expert_steps)
    if not expert_steps:
        steps.append("snapshot")

    evaluation = evaluate_snapshot(enriched, cfg, doctor_channels=doctor_channels)
    try:
        from agent_reach.daily_run.mss_tsp_arbitration import arbitrate_mss_tsp

        arbitrate_mss_tsp(
            evaluation,
            settings=cfg,
            job="morning",
            snapshot=enriched,
        )
    except Exception:
        pass
    steps.append("evaluate")

    audit = evaluation["audit"]
    gate = evaluation["gate"]
    report = evaluation["report"]

    if not audit.passed:
        raise RuntimeError(f"数据审计未通过：{audit.summary()}")
    if not gate.passed:
        raise RuntimeError(f"质量门禁未通过：{gate.summary()}")

    from agent_reach.daily_run.agent_pipeline import build_agent_trace, build_pipeline_handoff

    pipeline_handoff = build_pipeline_handoff(enriched, evaluation, workflow="morning")
    agent_trace = build_agent_trace(enriched, evaluation, workflow="morning")

    plan_close: dict[str, Any] = {}
    if datetime.now().weekday() == 0:
        from agent_reach.daily_run.harness import close_open_plans

        plan_close = close_open_plans(settings=cfg)
        if plan_close.get("count"):
            steps.append(f"harness_plans_closed_{plan_close['count']}")

    morning_harness_result: dict[str, Any] = {}
    try:
        from agent_reach.daily_run.morning_harness import apply_morning_harness_refinement

        morning_harness_result = apply_morning_harness_refinement(
            {
                "snapshot": enriched,
                "evaluation": evaluation,
                "harness_plan_closeout": plan_close,
            },
            settings=cfg,
        )
    except Exception as exc:
        _workflow_harness_error(morning_harness_errors, "morning_harness", exc)
        morning_harness_result = {"skipped": True, "error": str(exc)}

    xueqiu_hit_record: dict[str, Any] = {}
    try:
        from agent_reach.daily_run.xueqiu_hit_outcomes import record_xueqiu_hit_fingerprints

        xueqiu_hit_record = record_xueqiu_hit_fingerprints(enriched, settings=cfg)
    except Exception as exc:
        _workflow_harness_error(morning_harness_errors, "xueqiu_hit_record", exc)

    team_md = render_team_markdown(enriched) if expert_card_enabled(cfg, workflow="morning") else ""
    report_md = render_symbol_decision_markdown(report, snapshot=enriched)
    news_pulse_md = ""
    if include_news_pulse:
        from agent_reach.daily_run.berkshire.news_pulse import render_news_pulse_for_workflow

        news_pulse_md = render_news_pulse_for_workflow(
            enriched.get("portfolio") or {},
            settings=cfg,
            workflow="morning",
        )
    morning_narrative: dict[str, Any] = {"skipped": True, "reason": "deferred"}
    if not skip_narrative:
        from agent_reach.daily_run.hot_news_morning_isolation import (
            generate_morning_narrative_resilient,
        )

        morning_narrative = generate_morning_narrative_resilient(
            enriched,
            report,
            settings=cfg,
            doctor_channels=doctor_channels,
        )
        if morning_narrative.get("degraded"):
            _workflow_harness_error(
                morning_harness_errors,
                "morning_narrative",
                RuntimeError(str(morning_narrative.get("degraded_reason") or "degraded")),
            )
    push_harness_summary = _harness_push_summary_enabled(cfg, report_kind="morning")
    harness_md = ""
    if push_harness_summary:
        from agent_reach.daily_run.harness import format_harness_push_markdown

        harness_payload = {"morning": morning_harness_result}
        if plan_close.get("count"):
            harness_payload["harness_plan_closeout"] = plan_close
        harness_md = format_harness_push_markdown(
            harness_payload,
            job="morning",
            harness_errors=morning_harness_errors,
        )

    feishu_result = None
    if push:
        from agent_reach.daily_run.morning_cards import (
            build_single_morning_card_context,
            morning_card_layout_enabled,
            render_morning_card_sections,
        )

        if morning_card_layout_enabled(cfg):
            run_payload = {
                "snapshot": enriched,
                "evaluation": evaluation,
                "team_markdown": team_md,
                "harness_markdown": harness_md,
                "llm_narrative": morning_narrative,
            }
            morning_ctx = build_single_morning_card_context(run_payload, settings=cfg)
            from agent_reach.daily_run.close_morning_handoff import (
                build_morning_handoff,
                save_morning_handoff,
            )
            from agent_reach.daily_run.morning_signals import build_action_checklist_rows
            from agent_reach.daily_run.am_open_overlay import build_am_open_overlay_from_ctx

            am_overlay = build_am_open_overlay_from_ctx(morning_ctx, settings=cfg)
            save_morning_handoff(
                build_morning_handoff(
                    morning_ctx,
                    build_action_checklist_rows(morning_ctx),
                    am_open_overlay=am_overlay,
                    pipeline_handoff=pipeline_handoff,
                    agent_trace=agent_trace,
                )
            )
            steps.append("am_open_overlay")
            sections = render_morning_card_sections(morning_ctx)
            if news_pulse_md:
                from agent_reach.daily_run.report_push import ReportSection

                sections.append(
                    ReportSection(category="news_pulse", title="📡 新闻脉搏", body=news_pulse_md)
                )
        else:
            from agent_reach.daily_run.am_open_overlay import (
                build_am_open_overlay_from_run,
                merge_am_open_into_handoff,
            )

            merge_am_open_into_handoff(
                build_am_open_overlay_from_run(
                    {"snapshot": enriched, "evaluation": evaluation},
                    settings=cfg,
                )
            )
            steps.append("am_open_overlay")
            sections = render_morning_sections(
                team_markdown=team_md,
                report_markdown=report_md,
                report=report,
                harness_markdown=harness_md,
                narrative=morning_narrative,
                macro_signals=enriched.get("macro_signals"),
                news_pulse_markdown=news_pulse_md,
            )
        from agent_reach.daily_run.executive_block import build_executive_context

        feishu_result = push_report_sections(
            sections,
            settings=cfg,
            config=config,
            report_type="premarket",
            fallback_title=title or _morning_title(report),
            split=split_push_enabled(cfg, report_kind="morning"),
            executive_context=build_executive_context(
                "morning",
                settings=cfg,
                portfolio_summary=enriched.get("portfolio"),
                primary_report=report,
            ),
        )
        steps.append("push")
        if feishu_result.get("mode") == "split":
            steps.append(f"push_split_{feishu_result.get('count', 0)}")

    followup_steps = push_harness_followups(
        settings=cfg,
        config=config,
        report_kind="morning",
        harness_result={"morning": morning_harness_result},
        harness_errors=morning_harness_errors,
        push=push,
        summary_in_main_push=push_harness_summary,
    )
    steps.extend(followup_steps)

    return {
        "steps": steps,
        "snapshot": enriched,
        "evaluation": evaluation,
        "pipeline_handoff": pipeline_handoff,
        "agent_trace": agent_trace,
        "markdown": "\n\n---\n\n".join(
            p for p in (team_md, report_md, news_pulse_md) if p
        ),
        "team_markdown": team_md,
        "report_markdown": report_md,
        "news_pulse_markdown": news_pulse_md,
        "llm_narrative": morning_narrative,
        "feishu": feishu_result,
        "harness_plan_closeout": plan_close,
        "harness_morning": morning_harness_result,
        "harness_markdown": harness_md,
        "xueqiu_hit_record": xueqiu_hit_record,
        **({"harness_errors": morning_harness_errors} if morning_harness_errors else {}),
    }


def _harness_push_summary_enabled(settings: dict[str, Any], *, report_kind: str) -> bool:
    harness_cfg = settings.get("harness") or {}
    if report_kind == "close":
        return bool(harness_cfg.get("push_summary_on_close", False))
    if report_kind == "weekly":
        if "push_summary_on_weekly" in harness_cfg:
            return bool(harness_cfg.get("push_summary_on_weekly"))
        return bool(harness_cfg.get("push_summary_on_close", False))
    if report_kind == "forecast":
        if "push_summary_on_forecast" in harness_cfg:
            return bool(harness_cfg.get("push_summary_on_forecast"))
        return bool(harness_cfg.get("push_summary_on_close", False))
    if report_kind == "morning":
        if "push_summary_on_morning" in harness_cfg:
            return bool(harness_cfg.get("push_summary_on_morning"))
        return bool(harness_cfg.get("push_summary_on_close", False))
    if report_kind == "intraday":
        if "push_summary_on_intraday" in harness_cfg:
            return bool(harness_cfg.get("push_summary_on_intraday"))
        return False
    if report_kind == "midday":
        if "push_summary_on_midday" in harness_cfg:
            return bool(harness_cfg.get("push_summary_on_midday"))
        return False
    return False


def _harness_errors_push_enabled(settings: dict[str, Any]) -> bool:
    harness_cfg = settings.get("harness") or {}
    return bool(harness_cfg.get("push_harness_errors_on_feishu", True))


def _harness_rollback_push_enabled(settings: dict[str, Any]) -> bool:
    harness_cfg = settings.get("harness") or {}
    return bool(harness_cfg.get("push_rollback_on_feishu", True))


def _harness_card_template(settings: dict[str, Any], report_kind: str) -> str:
    templates = (settings.get("report") or {})
    mapping = {
        "close": templates.get("feishu_template_verify", "purple"),
        "weekly": templates.get("feishu_template_weekly", "blue"),
        "forecast": templates.get("feishu_template_forecast", "blue"),
        "morning": templates.get("feishu_template_premarket", "orange"),
        "intraday": templates.get("feishu_template_intraday", "blue"),
    }
    return str(mapping.get(report_kind, "blue"))


def _harness_card_title(report_kind: str) -> str:
    titles = {
        "close": "🧬 Harness 进化 · 收盘",
        "weekly": "🧬 Harness 进化 · 周报",
        "forecast": "🧬 Harness 进化 · 预测",
        "morning": "🧬 Harness 进化 · 早盘",
        "intraday": "🧬 Harness 进化 · 盘中",
    }
    return titles.get(report_kind, f"🧬 Harness 进化 · {report_kind}")


def _push_harness_summary_card(
    harness_result: dict[str, Any],
    *,
    settings: dict[str, Any],
    config: Any,
    report_kind: str,
    title: Optional[str] = None,
    template: Optional[str] = None,
    harness_errors: Optional[list[str]] = None,
    body: Optional[str] = None,
    week_start: Optional[str] = None,
    week_end: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    from agent_reach.daily_run.harness import format_harness_push_markdown
    from agent_reach.daily_run.report_push import ReportSection, push_report_sections

    harness_md = body or format_harness_push_markdown(
        harness_result,
        job=report_kind,
        harness_errors=harness_errors,
        week_start=week_start,
        week_end=week_end,
        settings=settings,
    )
    if not harness_md.strip():
        return None
    card_title = title or _harness_card_title(report_kind)
    return push_report_sections(
        [ReportSection(category="harness", title=card_title, body=harness_md)],
        settings=settings,
        config=config,
        report_type=report_kind,
        fallback_title=card_title,
        template=template or _harness_card_template(settings, report_kind),
        split=False,
    )


def push_harness_followups(
    *,
    settings: dict[str, Any],
    config: Any,
    report_kind: str,
    harness_result: Optional[dict[str, Any]] = None,
    harness_errors: Optional[list[str]] = None,
    push: bool = True,
    summary_in_main_push: bool = False,
) -> list[str]:
    """Push standalone harness rollback/errors cards when not embedded in main report."""
    steps: list[str] = []
    if not push:
        return steps

    harness_result = harness_result or {}
    errors = list(harness_errors or [])
    rollback = harness_result.get("auto_rollback") or {}

    if rollback.get("triggered") and _harness_rollback_push_enabled(settings) and not summary_in_main_push:
        from agent_reach.daily_run.harness import format_harness_rollback_markdown, format_harness_errors_markdown

        body = format_harness_rollback_markdown(rollback, job=report_kind)
        errors_md = format_harness_errors_markdown(errors) if _harness_errors_push_enabled(settings) else ""
        if errors_md:
            body = f"{body}\n\n{errors_md}"
        if _push_harness_summary_card(
            harness_result,
            settings=settings,
            config=config,
            report_kind=report_kind,
            title=f"⚠️ {_harness_card_title(report_kind)} · 回滚",
            template="red",
            body=body,
        ):
            steps.append("push_harness_rollback")
        return steps

    if errors and _harness_errors_push_enabled(settings) and not summary_in_main_push:
        from agent_reach.daily_run.harness import format_harness_errors_markdown

        body = format_harness_errors_markdown(errors)
        if _push_harness_summary_card(
            harness_result,
            settings=settings,
            config=config,
            report_kind=report_kind,
            title=f"⚠️ {_harness_card_title(report_kind)} · 异常",
            template="red",
            body=body,
        ):
            steps.append("push_harness_errors")
    return steps


def push_scheduled_harness_card(
    *,
    job: str,
    harness_result: dict[str, Any],
    settings: dict[str, Any],
    config: Any,
    push: bool = True,
    harness_errors: Optional[list[str]] = None,
) -> list[str]:
    """Push harness summary card for scheduled jobs (e.g. intraday post-hook)."""
    steps: list[str] = []
    if not push or not _harness_push_summary_enabled(settings, report_kind=job):
        return push_harness_followups(
            settings=settings,
            config=config,
            report_kind=job,
            harness_result=harness_result,
            harness_errors=harness_errors,
            push=push,
            summary_in_main_push=False,
        )

    if _push_harness_summary_card(
        harness_result,
        settings=settings,
        config=config,
        report_kind=job,
        harness_errors=harness_errors,
    ):
        steps.append("push_harness_summary")
    return steps


def _attach_close_session_refinements(
    harness_result: dict[str, Any],
    *,
    harness_skills_report: Any = None,
    experience_harness: Optional[dict[str, Any]] = None,
) -> None:
    if harness_skills_report is not None:
        harness_result["close_skills"] = harness_skills_report.to_dict()
    if experience_harness and experience_harness.get("refinement_id"):
        harness_result["experience"] = experience_harness


def _run_close_harness_layer_ab(
    *,
    enriched: dict[str, Any],
    verify_dict: dict[str, Any],
    curve: Any,
    forecast_review: Any,
    portfolio_summary_obj: Any,
    settings: dict[str, Any],
    harness_skills_report: Any = None,
    experience_harness: Optional[dict[str, Any]] = None,
    skip_layer_b: bool = False,
    step_plan: Any = None,
) -> dict[str, Any]:
    from agent_reach.daily_run.close_harness_skills import run_close_layer_a_refinement
    from agent_reach.daily_run.close_harness_subset import resolve_close_harness_step_plan, skipped_close_subset_step
    from agent_reach.daily_run.harness import refine_after_job_llm

    plan = step_plan or resolve_close_harness_step_plan(settings, snapshot=enriched)
    if not skip_layer_b and plan.skip_close_layer_b:
        skip_layer_b = True

    curve_payload = curve.to_dict() if curve is not None and hasattr(curve, "to_dict") else curve
    close_evidence = {
        "snapshot": enriched,
        "verify": verify_dict,
        "curve": curve_payload,
        "forecast_review": forecast_review.to_dict() if forecast_review else None,
        "name": enriched.get("name"),
        "portfolio_summary": portfolio_summary_obj.to_dict() if portfolio_summary_obj else None,
    }
    layer_a = run_close_layer_a_refinement(close_evidence, settings=settings, step_plan=plan)
    if skip_layer_b:
        if plan.mode == "subset" and not plan.step_enabled("close_layer_b"):
            layer_b = skipped_close_subset_step("close_layer_b", plan=plan)
        else:
            layer_b = {"skipped": True, "reason": "deferred"}
    elif not plan.step_enabled("close_layer_b"):
        layer_b = skipped_close_subset_step("close_layer_b", plan=plan)
    else:
        layer_b = refine_after_job_llm("close", evidence=close_evidence, settings=settings)
    harness_result = {"layer_a": layer_a, "layer_b": layer_b}
    _attach_close_session_refinements(
        harness_result,
        harness_skills_report=harness_skills_report,
        experience_harness=experience_harness,
    )
    if harness_skills_report is not None:
        harness_skills_report.close_layer_a = layer_a
        enriched["harness_skills"] = harness_skills_report.to_dict()
    return harness_result


def run_merged_close_harness_layer_b(
    *,
    symbol_results: list[dict[str, Any]],
    primary_snapshot: dict[str, Any],
    portfolio_summary_obj: Any,
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Portfolio-level close Harness Layer B after merge_by_category symbol runs."""
    from agent_reach.daily_run.harness import build_merged_close_harness_evidence, refine_after_job_llm

    layer_a_parts: list[dict[str, Any]] = []
    close_skills: list[dict[str, Any]] = []
    experience_harness: Optional[dict[str, Any]] = None
    for row in symbol_results:
        inner = row.get("result") or {}
        harness = inner.get("harness") or {}
        part = harness.get("layer_a")
        if isinstance(part, dict) and not part.get("skipped"):
            layer_a_parts.append(part)
        skills = harness.get("close_skills")
        if isinstance(skills, dict):
            close_skills.append(skills)
        exp = harness.get("experience")
        if isinstance(exp, dict) and exp.get("refinement_id") and experience_harness is None:
            experience_harness = exp

    evidence = build_merged_close_harness_evidence(
        symbol_results,
        primary_snapshot=primary_snapshot,
        portfolio_summary=portfolio_summary_obj.to_dict() if portfolio_summary_obj else None,
    )
    layer_b = refine_after_job_llm("close", evidence=evidence, settings=settings)
    harness_result: dict[str, Any] = {
        "layer_a": {
            "merged": True,
            "symbol_count": len(symbol_results),
            "parts": layer_a_parts[:6],
        },
        "layer_b": layer_b,
    }
    if close_skills:
        harness_result["close_skills"] = {"merged": True, "parts": close_skills[:6]}
    if experience_harness:
        harness_result["experience"] = experience_harness
    return harness_result


def _finalize_close_harness(
    harness_result: dict[str, Any],
    *,
    portfolio_summary_obj: Any,
    settings: dict[str, Any],
    harness_errors: Optional[list[str]] = None,
) -> str:
    from agent_reach.daily_run.harness import auto_rollback_on_bad_trade, format_harness_push_markdown

    rollback = auto_rollback_on_bad_trade(
        portfolio_summary=portfolio_summary_obj.to_dict() if portfolio_summary_obj else None,
        harness_result=harness_result,
        settings=settings,
        job="close",
    )
    if rollback.get("triggered"):
        harness_result["auto_rollback"] = rollback
    return format_harness_push_markdown(
        harness_result,
        job="close",
        harness_errors=harness_errors,
    )


def run_close(
    current: dict[str, Any],
    baseline: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
    plugin_names: Optional[list[str]] = None,
    team_first: Optional[bool] = None,
    push: bool = True,
    skip_narrative: bool = False,
    skip_harness_layer_b: bool = False,
    skip_exa_research: bool = False,
    title: Optional[str] = None,
    config=None,
    intraday_scans: Optional[list[dict[str, Any]]] = None,
    intraday_trades: Optional[list[dict[str, Any]]] = None,
    watchlist_adjust: Optional[dict[str, Any]] = None,
    code_review: Optional[dict[str, Any]] = None,
    verify_dict: Optional[dict[str, Any]] = None,
    portfolio_summary: bool = True,
    experts_already_ran: bool = False,
    include_news_pulse: bool = True,
) -> dict[str, Any]:
    """Close workflow: Team-First experts → verify baseline vs current → Feishu push."""
    cfg = effective_settings(settings)
    harness_errors: list[str] = []
    current = _attach_intraday_scans(dict(current), code=current.get("code"))
    current.setdefault("report_type", "close")

    enriched = current
    team_md = ""
    if team_first is None:
        use_team = team_first_enabled(cfg, workflow="close")
    else:
        from agent_reach.daily_run.team import experts_enabled

        use_team = bool(team_first) and experts_enabled(cfg, workflow="close")

    from agent_reach.daily_run.kronos_predictor import attach_kronos_to_snapshot, is_kronos_enabled

    if is_kronos_enabled(cfg):
        enriched = attach_kronos_to_snapshot(dict(current), settings=cfg)

    if not experts_already_ran:
        enriched, _expert_steps = enrich_with_team_or_experts(
            enriched,
            cfg,
            workflow="close",
            plugin_names=plugin_names,
            team_first=use_team if team_first is not None else None,
        )

    if use_team and expert_card_enabled(cfg, workflow="close"):
        team_md = render_team_markdown(enriched)

    if verify_dict is not None:
        from agent_reach.daily_run.verify import verify_from_dict

        verify = verify_from_dict(verify_dict)
    else:
        verify = verify_snapshots(baseline, enriched, cfg)
    verify_dict = verify.to_dict()

    curve = None
    curve_md = ""
    mss_actual = enriched.get("mss_intraday_actual") or []
    scan_ids = [str(s.get("scan_id") or f"S{i + 1}") for i, s in enumerate(enriched.get("intraday_scans") or [])]
    if mss_actual:
        pred = baseline.get("mss_range")
        pred_tuple = (float(pred[0]), float(pred[1])) if pred and len(pred) == 2 else None
        curve = analyze_intraday_curve(
            [float(x) for x in mss_actual if x is not None],
            predicted_range=pred_tuple,
            scan_ids=scan_ids or None,
        )
        curve_md = render_curve_markdown(curve)

    research_results: list[dict[str, Any]] = []
    research_md = ""
    earnings_md = ""
    if not skip_exa_research:
        from agent_reach.daily_run.berkshire.config import berkshire_enabled
        from agent_reach.daily_run.berkshire.earnings_team_lite import (
            earnings_team_as_research_results,
            earnings_team_cfg,
            earnings_team_has_success,
            render_earnings_team_markdown,
            run_earnings_team_lite,
        )

        et_cfg = earnings_team_cfg(cfg)
        if berkshire_enabled(cfg, key="earnings_team_lite") and et_cfg.get("prefer_over_exa_research"):
            earnings_results = run_earnings_team_lite(enriched, cfg)
            if earnings_team_has_success(earnings_results):
                earnings_md = render_earnings_team_markdown(earnings_results) or ""
                research_results = earnings_team_as_research_results(earnings_results)
            elif earnings_results:
                research_results = earnings_team_as_research_results(earnings_results)
        if not earnings_md:
            fallback = run_exa_research(enriched, cfg)
            if fallback:
                research_results = fallback
            research_md = render_research_markdown(enriched, research_results=research_results, settings=cfg) or ""
        else:
            research_md = earnings_md

    report_audit_md = ""
    fin_checks = None
    from agent_reach.daily_run.berkshire.config import berkshire_enabled

    if berkshire_enabled(cfg):
        from agent_reach.daily_run.berkshire.financial_rigor import verify_snapshot_financials
        from agent_reach.daily_run.berkshire.report_audit import (
            audit_card_context,
            render_report_audit_markdown,
        )

        fin_checks = verify_snapshot_financials(enriched)
        audit = audit_card_context(
            snapshot=enriched,
            settings=cfg,
            financial_checks=fin_checks,
            research_results=research_results or None,
            workflow="close",
        )
        report_audit_md = render_report_audit_markdown(audit) or ""
        if audit.get("prefix") and title:
            title = f"{audit['prefix']}{title}"

    portfolio_review_md = ""
    pf = enriched.get("portfolio") or {}
    if pf:
        from agent_reach.daily_run.berkshire.portfolio_review import (
            render_portfolio_review_markdown,
            review_portfolio,
        )

        review = review_portfolio(pf, settings=cfg)
        portfolio_review_md = render_portfolio_review_markdown(review) or ""

    news_pulse_md = ""
    if include_news_pulse and pf:
        from agent_reach.daily_run.berkshire.news_pulse import render_news_pulse_for_workflow

        news_pulse_md = render_news_pulse_for_workflow(
            pf, settings=cfg, max_symbols=3, workflow="close"
        ) or ""

    extra_parts: list[str] = []
    wl_md = ""
    if watchlist_adjust is not None:
        from agent_reach.daily_run.watchlist_manager import (
            WatchlistAdjustResult,
            WatchlistChange,
            render_watchlist_adjust_markdown,
        )

        wl_md = render_watchlist_adjust_markdown(
            WatchlistAdjustResult(
                applied=bool(watchlist_adjust.get("applied")),
                portfolio={},
                changes=[
                    WatchlistChange(**c) for c in (watchlist_adjust.get("changes") or [])
                ],
                message=str(watchlist_adjust.get("message") or ""),
                unchanged_reasons=list(watchlist_adjust.get("unchanged_reasons") or []),
            )
        )
        if wl_md:
            extra_parts.append(wl_md)

    cr_md = ""
    cr_obj = None
    code_walk_narrative: dict[str, Any] = {"skipped": True, "reason": "no code review"}
    decision_reflection: dict[str, Any] = {"skipped": True, "reason": "deferred"}
    risk_debate_narrative: dict[str, Any] = {"skipped": True, "reason": "deferred"}
    invest_debate_narrative: dict[str, Any] = {"skipped": True, "reason": "close scope"}
    if code_review is not None:
        from agent_reach.daily_run.close_code_review import CodeReviewResult

        cr_obj = (
            code_review
            if isinstance(code_review, CodeReviewResult)
            else CodeReviewResult.from_dict(code_review)
        )
        cr_md = render_code_review_markdown(cr_obj)
        if cr_md:
            extra_parts.append(cr_md)
        review_cfg = cfg.get("close_code_review") or {}
        if review_cfg.get("enabled") is not False:
            from agent_reach.daily_run.code_walk_harness import code_walk_has_interpretation_content
            from agent_reach.daily_run.report_narrative import generate_code_walk_narrative

            cr_dict = cr_obj.to_dict()
            if code_walk_has_interpretation_content(cr_dict):
                code_walk_narrative = generate_code_walk_narrative(cr_dict, settings=cfg)

    forecast_review = None
    forecast_review_md = ""
    improvements_md = ""
    improvements = None
    mss_for_review = enriched.get("mss_final")
    if mss_for_review is None:
        mss_for_review = verify_dict.get("current_mss")
    try:
        from agent_reach.daily_run.week_forecast_tracker import (
            render_forecast_review_markdown,
            review_active_forecast,
        )
        forecast_review = review_active_forecast(
            enriched,
            settings=cfg,
            mss_actual=mss_for_review,
        )
        if forecast_review:
            forecast_review_md = render_forecast_review_markdown(forecast_review)
    except Exception as exc:
        _workflow_harness_error(harness_errors, "forecast_review", exc)

    try:
        from agent_reach.daily_run.forecast_eval_loop import run_eval_loop_at_close

        run_eval_loop_at_close(
            enriched,
            settings=cfg,
            mss_actual=mss_for_review,
        )
    except Exception as exc:
        _workflow_harness_error(harness_errors, "forecast_eval_loop", exc)

    xueqiu_hit_settle: dict[str, Any] = {}
    try:
        from agent_reach.daily_run.xueqiu_hit_outcomes import settle_xueqiu_hits

        xueqiu_hit_settle = settle_xueqiu_hits(
            baseline,
            enriched,
            verify_dict,
            settings=cfg,
        )
    except Exception as exc:
        _workflow_harness_error(harness_errors, "xueqiu_hit_settle", exc)

    exp_append = append_experience_entry(
        enriched,
        verify_dict,
        curve=curve,
        research=research_results,
        settings=cfg,
        forecast_review=forecast_review.to_dict() if forecast_review else None,
        xueqiu_hit_settle=xueqiu_hit_settle,
    )
    exp_path = exp_append.path
    experience_harness = exp_append.harness
    exp_md = render_experience_markdown(limit=3, settings=cfg) or ""
    try:
        from agent_reach.daily_run.xueqiu_hit_outcomes import render_xueqiu_hit_outcomes_markdown

        xq_hit_md = render_xueqiu_hit_outcomes_markdown(
            settled=xueqiu_hit_settle.get("entries") or [],
        )
        if xq_hit_md:
            exp_md = (exp_md + "\n\n" + xq_hit_md).strip() if exp_md else xq_hit_md
    except Exception as exc:
        _workflow_harness_error(harness_errors, "xueqiu_hit_markdown", exc)

    if cfg.get("close_improvements", {}).get("enabled", True):
        from agent_reach.daily_run.close_improvements import (
            generate_close_improvements,
            render_improvements_markdown,
        )

        curve_payload = curve.to_dict() if hasattr(curve, "to_dict") else curve
        improvements = generate_close_improvements(
            baseline=baseline,
            current=enriched,
            verify=verify_dict,
            settings=cfg,
            curve=curve_payload,
            scans=enriched.get("intraday_scans"),
            trades=intraday_trades,
            watchlist_adjust=watchlist_adjust,
            forecast_review=forecast_review.to_dict() if forecast_review else None,
        )
        improvements_md = render_improvements_markdown(improvements) or ""

    verify_md = render_close_verify_markdown(verify, forecast_review_md=forecast_review_md)

    market_review_md = ""
    market_review_obj = None
    from agent_reach.daily_run.market_review import (
        get_or_collect_market_review,
        market_review_enabled,
        render_market_review_markdown,
    )
    from agent_reach.daily_run.redfox_collector import attach_redfox_close_markdown, redfox_enabled

    if market_review_enabled(cfg):
        market_review_obj = get_or_collect_market_review(settings=cfg)
        if market_review_obj:
            market_review_md = render_market_review_markdown(market_review_obj, snapshot=enriched)
            enriched["market_review"] = market_review_obj
            emotion = market_review_obj.get("emotion")
            if isinstance(emotion, dict) and emotion:
                from agent_reach.daily_run.emotion_mss_fusion import apply_emotion_to_mss_breakdown
                from agent_reach.daily_run.market_breadth_collector import emotion_conclusion_supported

                enriched["market_emotion"] = emotion
                if emotion_conclusion_supported(emotion):
                    enriched["mss_breakdown"] = apply_emotion_to_mss_breakdown(
                        enriched.get("mss_breakdown") or {},
                        emotion,
                        settings=cfg,
                    )

    redfox_md = ""
    if redfox_enabled(cfg):
        redfox_md, redfox_result = attach_redfox_close_markdown(
            enriched,
            market_review_obj,
            settings=cfg,
        )
        if redfox_result:
            enriched["redfox"] = redfox_result.to_dict()
        if redfox_md:
            market_review_md = (
                (market_review_md + "\n\n" + redfox_md) if market_review_md else redfox_md
            )

    portfolio_md = ""
    portfolio_summary_obj = None
    pnl_target_cycle: dict[str, Any] | None = None
    if portfolio_summary:
        from agent_reach.daily_run.close_portfolio_summary import (
            build_close_portfolio_summary,
            render_close_portfolio_markdown,
        )

        portfolio_summary_obj = build_close_portfolio_summary(
            enriched,
            baseline,
            trades=intraday_trades,
            intraday_trades=intraday_trades,
            watchlist_adjust=watchlist_adjust,
            settings=cfg,
        )
        from agent_reach.daily_run.pnl_target import run_pnl_target_close_cycle
        from agent_reach.daily_run.sell_rules_whatif import (
            build_buy_rules_whatif,
            build_intraday_friction_whatif,
            build_intraday_sell_whatif,
            build_sell_rules_whatif,
        )

        pnl_target_cycle = run_pnl_target_close_cycle(
            portfolio_summary_obj.to_dict(),
            settings=cfg,
        )
        sell_rules_whatif = build_sell_rules_whatif(
            summary=portfolio_summary_obj.to_dict(),
            baseline=baseline,
            current=enriched,
            settings=cfg,
        ).to_dict()
        buy_rules_whatif = build_buy_rules_whatif(
            summary=portfolio_summary_obj.to_dict(),
            baseline=baseline,
            current=enriched,
            intraday_trades=intraday_trades,
            settings=cfg,
        ).to_dict()
        intraday_friction_whatif = build_intraday_friction_whatif(
            summary=portfolio_summary_obj.to_dict(),
            baseline=baseline,
            current=enriched,
            intraday_trades=intraday_trades,
            settings=cfg,
        ).to_dict()
        intraday_sell_whatif = build_intraday_sell_whatif(
            summary=portfolio_summary_obj.to_dict(),
            baseline=baseline,
            current=enriched,
            intraday_trades=intraday_trades,
            settings=cfg,
        ).to_dict()
        portfolio_summary_obj.sell_rules_whatif = sell_rules_whatif
        portfolio_summary_obj.buy_rules_whatif = buy_rules_whatif
        portfolio_summary_obj.intraday_friction_whatif = intraday_friction_whatif
        portfolio_summary_obj.intraday_sell_whatif = intraday_sell_whatif
        portfolio_md = render_close_portfolio_markdown(
            portfolio_summary_obj,
            pnl_target_cycle=pnl_target_cycle,
            sell_rules_whatif=sell_rules_whatif,
            buy_rules_whatif=buy_rules_whatif,
            intraday_friction_whatif=intraday_friction_whatif,
            intraday_sell_whatif=intraday_sell_whatif,
        )
        from agent_reach.daily_run.daily_pnl_history import append_daily_pnl

        append_daily_pnl(
            portfolio_summary_obj.to_dict(),
            source="close",
        )

    technical_watch_md = ""
    technical_watch_result: dict[str, Any] = {}
    try:
        from agent_reach.daily_run.snapshot_builder import _normalize_code
        from agent_reach.daily_run.technical_scenario_watch import run_close_technical_watch

        technical_watch_result = run_close_technical_watch(
            enriched,
            settings=cfg,
            symbols=(
                [_normalize_code(str(enriched.get("code")))]
                if not portfolio_summary and enriched.get("code")
                else None
            ),
            register=True,
            render=portfolio_summary,
        )
        technical_watch_md = technical_watch_result.get("markdown") or ""
    except Exception as exc:
        _workflow_harness_error(harness_errors, "technical_watch", exc)

    from agent_reach.daily_run.auditor import run_data_audit

    audit = run_data_audit(enriched, cfg)
    harness_skills_report = None
    close_step_plan = None
    try:
        from agent_reach.daily_run.close_harness_skills import run_close_harness_refinements
        from agent_reach.daily_run.close_harness_subset import resolve_close_harness_step_plan

        close_step_plan = resolve_close_harness_step_plan(cfg, snapshot=enriched)
        if not skip_harness_layer_b and close_step_plan.skip_close_layer_b:
            skip_harness_layer_b = True

        harness_skills_report = run_close_harness_refinements(
            verify=verify_dict,
            improvements=improvements,
            audit=audit,
            forecast_review=forecast_review.to_dict() if forecast_review else None,
            watchlist_adjust=watchlist_adjust,
            portfolio_summary=portfolio_summary_obj.to_dict() if portfolio_summary_obj else None,
            pnl_target_cycle=pnl_target_cycle,
            snapshot=enriched,
            market_review=market_review_obj,
            settings=cfg,
            step_plan=close_step_plan,
        )
        enriched["harness_skills"] = harness_skills_report.to_dict()
    except Exception as exc:
        _workflow_harness_error(harness_errors, "close_harness_skills", exc)
        enriched["harness_skills"] = {"skipped": True, "error": str(exc)}

    audit_lines: list[str] = []
    if not audit.passed:
        audit_lines.append(f"**数据审计未通过：** {'；'.join(audit.issues)}")
    if audit.warnings:
        audit_lines.append("**审计警告：**")
        audit_lines.extend(f"- {w}" for w in audit.warnings)
    if audit_lines:
        audit_block = "\n".join(audit_lines)
        verify_md = audit_block + ("\n\n---\n\n" + verify_md if verify_md else "")

    md = "\n\n---\n\n".join(
        p
        for p in [
            market_review_md,
            team_md,
            curve_md,
            research_md,
            report_audit_md,
            portfolio_review_md,
            news_pulse_md,
            *extra_parts,
            improvements_md,
            technical_watch_md,
            exp_md,
            verify_md,
            portfolio_md,
        ]
        if p
    )

    curve_payload = curve.to_dict() if curve is not None and hasattr(curve, "to_dict") else curve
    close_narrative: dict[str, Any] = {"skipped": True, "reason": "deferred"}

    # Harness layer A/B always runs before narrative/push (regardless of
    # push_summary_on_close), mirroring morning/weekly/forecast: the flag only
    # controls whether the harness summary is *embedded in the main card*,
    # not whether/when the refinement itself executes.
    push_harness_summary = _harness_push_summary_enabled(cfg, report_kind="close")
    harness_result: dict[str, Any] = {}
    harness_md = ""
    try:
        harness_result = _run_close_harness_layer_ab(
            enriched=enriched,
            verify_dict=verify_dict,
            curve=curve,
            forecast_review=forecast_review,
            portfolio_summary_obj=portfolio_summary_obj,
            settings=cfg,
            harness_skills_report=harness_skills_report,
            experience_harness=experience_harness,
            skip_layer_b=skip_harness_layer_b,
            step_plan=close_step_plan,
        )
        if not skip_harness_layer_b:
            if push_harness_summary:
                harness_md = _finalize_close_harness(
                    harness_result,
                    portfolio_summary_obj=portfolio_summary_obj,
                    settings=cfg,
                    harness_errors=harness_errors,
                )
            else:
                # Not embedded in the main card, but auto-rollback safety
                # must not depend on push_summary_on_close.
                from agent_reach.daily_run.harness import auto_rollback_on_bad_trade

                rollback = None
                try:
                    rollback = auto_rollback_on_bad_trade(
                        portfolio_summary=portfolio_summary_obj.to_dict() if portfolio_summary_obj else None,
                        harness_result=harness_result,
                        settings=cfg,
                        job="close",
                    )
                except Exception as exc:
                    _workflow_harness_error(harness_errors, "close_harness_auto_rollback", exc)
                if rollback and rollback.get("triggered"):
                    harness_result["auto_rollback"] = rollback
    except Exception as exc:
        _workflow_harness_error(harness_errors, "close_harness_layer_ab", exc)
        harness_result = {"skipped": True, "error": str(exc)}

    if not skip_narrative:
        from agent_reach.daily_run.report_narrative import generate_close_narrative

        portfolio_dict = portfolio_summary_obj.to_dict() if portfolio_summary_obj else None
        if portfolio_dict is not None and harness_result:
            portfolio_dict = dict(portfolio_dict)
            portfolio_dict["harness_result"] = harness_result
        close_narrative = generate_close_narrative(
            snapshot=enriched,
            verify=verify_dict,
            portfolio_summary=portfolio_dict,
            curve=curve_payload,
            forecast_review=forecast_review.to_dict() if forecast_review else None,
            settings=cfg,
        )
        from agent_reach.daily_run.ta_patterns import (
            build_close_reflection_context,
            generate_decision_reflection,
            generate_risk_debate_narrative,
            persist_decision_reflection,
        )

        reflection_ctx = build_close_reflection_context(
            snapshot=enriched,
            verify=verify_dict,
            portfolio_summary=portfolio_dict,
            forecast_review=forecast_review.to_dict() if forecast_review else None,
            team_review=enriched.get("team_review"),
        )
        decision_reflection = generate_decision_reflection(reflection_ctx, settings=cfg)
        persist_decision_reflection(decision_reflection, job_scope="close", settings=cfg)
        risk_debate_narrative = generate_risk_debate_narrative(enriched, settings=cfg)

    feishu_result = None
    if push:
        audit_cfg = cfg.get("data_audit", {})
        if not audit.passed and audit_cfg.get("close_block_on_audit_fail", True):
            raise RuntimeError(f"收盘数据审计未通过：{audit.summary()}")

        from agent_reach.config import Config

        cfg_obj = config or Config()
        if close_card_layout_enabled(cfg):
            from agent_reach.daily_run.close_cards import (
                build_single_close_card_context,
                render_close_card_sections,
            )

            close_ctx = build_single_close_card_context(
                {
                    "snapshot": enriched,
                    "verify": verify_dict,
                    "portfolio_summary": portfolio_summary_obj.to_dict()
                    if portfolio_summary_obj
                    else None,
                    "market_review": market_review_obj,
                    "forecast_review": forecast_review.to_dict() if forecast_review else None,
                    "technical_watch": technical_watch_result,
                    "research": research_results,
                    "close_improvements": improvements.to_dict() if improvements else None,
                    "llm_narrative": close_narrative,
                    "harness": harness_result,
                    "watchlist_adjust_markdown": wl_md,
                    "code_review_markdown": cr_md,
                    "code_walk_narrative": code_walk_narrative,
                    "decision_reflection": decision_reflection,
                    "risk_debate_narrative": risk_debate_narrative,
                },
                settings=cfg,
            )
            from agent_reach.daily_run.close_morning_handoff import build_close_handoff, save_close_handoff

            save_close_handoff(build_close_handoff(close_ctx))
            sections = render_close_card_sections(close_ctx)
            if news_pulse_md:
                from agent_reach.daily_run.report_push import ReportSection

                sections.append(
                    ReportSection(category="news_pulse", title="📡 新闻脉搏", body=news_pulse_md)
                )
        else:
            sections = render_close_sections(
            verify_name=verify.name or verify.code or "大盘",
            market_markdown=market_review_md,
            team_markdown=team_md,
            curve_markdown=curve_md,
            research_markdown=research_md or "",
            experience_markdown=exp_md or "",
            verify_markdown=verify_md,
            portfolio_markdown=portfolio_md,
            harness_markdown=harness_md,
            watchlist_adjust_markdown=wl_md,
            code_review_markdown=cr_md,
            code_walk_narrative=code_walk_narrative,
            decision_reflection=decision_reflection,
            risk_debate_narrative=risk_debate_narrative,
            forecast_review_markdown="",
            close_improvements_markdown=improvements_md,
            technical_watch_markdown=technical_watch_md,
            narrative=close_narrative,
            macro_signals=enriched.get("macro_signals"),
            news_pulse_markdown=news_pulse_md,
        )
        from agent_reach.daily_run.executive_block import build_executive_context
        from agent_reach.daily_run.symbols import portfolio_from_snapshot
        from agent_reach.daily_run.watchlist_manager import (
            watchlist_floor_executive_anomaly,
            watchlist_floor_metrics,
        )

        _wl_floor = watchlist_floor_metrics(portfolio_from_snapshot(enriched), cfg)
        _wl_exec_anomaly = watchlist_floor_executive_anomaly(
            _wl_floor,
            adjust_applied=bool(watchlist_adjust.get("applied")) if watchlist_adjust else None,
        )
        feishu_result = push_report_sections(
            sections,
            settings=cfg,
            config=cfg_obj,
            report_type="verify",
            fallback_title=title or f"🧠 收盘复盘 · {verify.name or verify.code or '大盘'}",
            template=cfg.get("report", {}).get("feishu_template_verify", "purple"),
            split=split_push_enabled(cfg, report_kind="close"),
            executive_context=build_executive_context(
                "close",
                settings=cfg,
                portfolio_summary=portfolio_summary_obj.to_dict()
                if portfolio_summary_obj
                else None,
                primary_report=verify_dict,
                anomalies=[_wl_exec_anomaly] if _wl_exec_anomaly else None,
            ),
        )

    from agent_reach.daily_run.prior_close import save_close_baseline

    close_baseline_path = save_close_baseline(snapshot=enriched, verify=verify_dict)

    followup_steps = push_harness_followups(
        settings=cfg,
        config=config,
        report_kind="close",
        harness_result=harness_result,
        harness_errors=harness_errors,
        push=push,
        summary_in_main_push=push_harness_summary,
    )

    from agent_reach.daily_run.watchlist_manager import (
        WatchlistAdjustResult,
        WatchlistChange,
        is_watchlist_adjust_enabled,
        watchlist_adjust_manifest_summary,
    )

    wl_result_for_manifest = None
    if watchlist_adjust is not None:
        wl_result_for_manifest = WatchlistAdjustResult(
            applied=bool(watchlist_adjust.get("applied")),
            portfolio={},
            changes=[WatchlistChange(**c) for c in (watchlist_adjust.get("changes") or [])],
            message=str(watchlist_adjust.get("message") or ""),
            unchanged_reasons=list(watchlist_adjust.get("unchanged_reasons") or []),
        )
    wl_manifest = watchlist_adjust_manifest_summary(
        wl_result_for_manifest,
        enabled=is_watchlist_adjust_enabled(cfg),
        portfolio=portfolio_from_snapshot(enriched),
        settings=cfg,
    )

    result: dict[str, Any] = {
        "verify": verify_dict,
        "snapshot": enriched,
        "markdown": md,
        "team_markdown": team_md,
        "curve_markdown": curve_md,
        "research_markdown": research_md,
        "news_pulse_markdown": news_pulse_md,
        "experience_markdown": exp_md,
        "verify_markdown": verify_md,
        "market_review_markdown": market_review_md,
        "market_review": market_review_obj,
        "portfolio_markdown": portfolio_md,
        "portfolio_summary": portfolio_summary_obj.to_dict() if portfolio_summary_obj else None,
        "watchlist_adjust": watchlist_adjust,
        "watchlist_adjust_summary": wl_manifest,
        "watchlist_adjust_markdown": wl_md,
        "code_review_markdown": cr_md,
        "code_walk_narrative": code_walk_narrative,
        "decision_reflection": decision_reflection,
        "risk_debate_narrative": risk_debate_narrative,
        "forecast_review_markdown": forecast_review_md,
        "close_improvements_markdown": improvements_md,
        "close_improvements": improvements.to_dict() if improvements else None,
        "technical_watch_markdown": technical_watch_md,
        "technical_watch": technical_watch_result,
        "llm_narrative": close_narrative,
        "research": research_results,
        "experience_path": str(exp_path),
        "feishu": feishu_result,
        "close_baseline_path": str(close_baseline_path) if close_baseline_path else None,
        "forecast_review": forecast_review.to_dict() if forecast_review else None,
        "harness": harness_result,
        "audit": {
            "passed": audit.passed,
            "issues": audit.issues,
            "warnings": audit.warnings,
        },
        "harness_followup_steps": followup_steps,
    }
    if harness_errors:
        result["harness_errors"] = harness_errors

    if portfolio_summary_obj is not None and audit.passed:
        try:
            from agent_reach.daily_run.close_daily_report import persist_close_daily_report
            from agent_reach.daily_run.snapshot_builder import load_portfolio

            anomaly_notes: list[str] = []
            if enriched.get("baseline_note"):
                anomaly_notes.append(str(enriched["baseline_note"]))
            try:
                close_pf = load_portfolio(settings=cfg)
            except FileNotFoundError:
                close_pf = pf if isinstance(pf, dict) else None
            else:
                close_pf = close_pf if isinstance(close_pf, dict) else None
            close_daily = persist_close_daily_report(
                portfolio_summary=portfolio_summary_obj.to_dict(),
                settings=cfg,
                portfolio=close_pf,
                market_review=market_review_obj,
                audit=audit,
                harness_errors=harness_errors or None,
                anomaly_notes=anomaly_notes or None,
            )
            if close_daily.get("ok"):
                result["close_daily_report"] = close_daily
        except Exception as exc:
            _workflow_harness_error(harness_errors, "close_daily_report", exc)

    try:
        from agent_reach.daily_run.storage.hooks import maybe_auto_distill

        storage_distill = maybe_auto_distill(cfg)
        if storage_distill and not storage_distill.get("skipped"):
            result["storage_distill"] = storage_distill
    except Exception as exc:
        _workflow_harness_error(harness_errors, "storage_distill", exc)
    return result


def prepare_close_run(
    snapshot: dict[str, Any],
    baseline: dict[str, Any],
    portfolio: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
    scans: Optional[list[dict[str, Any]]] = None,
    trades: Optional[list[dict[str, Any]]] = None,
    attach_intraday: bool = True,
) -> dict[str, Any]:
    """Shared pre-close pipeline for schedule cron and CLI."""
    cfg = effective_settings(settings)
    steps: list[str] = []
    snap = dict(snapshot)
    pf_work = portfolio
    scan_list = list(scans or [])
    trade_list = list(trades or [])

    if attach_intraday and scan_list:
        snap.setdefault("intraday_scans", scan_list)
        if not snap.get("mss_intraday_actual"):
            snap["mss_intraday_actual"] = [
                s.get("mss_final") for s in scan_list if s.get("mss_final") is not None
            ]

    from agent_reach.daily_run.close_code_review import run_close_code_review
    from agent_reach.daily_run.snapshot_builder import save_portfolio
    from agent_reach.daily_run.symbols import sync_snapshot_portfolio
    from agent_reach.daily_run.watchlist_manager import (
        adjust_watchlist,
        collect_intraday_sold_codes,
        is_watchlist_adjust_enabled,
    )

    snap, expert_steps = enrich_with_team_or_experts(snap, cfg, workflow="close")
    steps.extend(expert_steps)

    verify_result = verify_snapshots(baseline, snap, cfg)
    verify_out = verify_result.to_dict()
    steps.append("verify")

    wl_result = None
    wl_adjust_error: str | None = None
    portfolio_dirty = False
    wl_enabled = is_watchlist_adjust_enabled(cfg)
    if wl_enabled:
        try:
            wl_result = adjust_watchlist(
                pf_work,
                snap,
                cfg,
                "close",
                verify=verify_out,
                sold_codes=collect_intraday_sold_codes(cfg),
            )
        except Exception as exc:
            wl_adjust_error = str(exc)
            logger.exception("watchlist adjust failed during prepare_close_run")
        else:
            if wl_result.applied:
                pf_work = wl_result.portfolio
                portfolio_dirty = True
                steps.append("watchlist_adjust")

    code_review_result = run_close_code_review(
        portfolio=pf_work,
        snapshot=snap,
        settings=cfg,
        scans=scan_list,
        trades=trade_list,
    )
    steps.append("code_review")
    if code_review_result.portfolio_changed and code_review_result.portfolio:
        pf_work = code_review_result.portfolio
        portfolio_dirty = True

    if portfolio_dirty:
        save_portfolio(pf_work)
        sync_snapshot_portfolio(snap, pf_work)
        steps.append("portfolio_save")

    from agent_reach.daily_run.watchlist_manager import watchlist_adjust_manifest_summary
    from agent_reach.daily_run.watchlist_adjust_manifest import record_watchlist_adjust_for_manifest

    wl_summary = watchlist_adjust_manifest_summary(
        wl_result,
        enabled=wl_enabled,
        error=wl_adjust_error,
        portfolio=pf_work,
        settings=cfg,
    )
    wl_adjust_dict = wl_result.to_dict() if wl_result else None
    if wl_adjust_error and wl_adjust_dict is None:
        wl_adjust_dict = {
            "applied": False,
            "message": wl_summary.get("message") or wl_adjust_error,
            "changes": [],
            "error": wl_adjust_error[:500],
        }
    record_watchlist_adjust_for_manifest(
        watchlist_adjust=wl_adjust_dict,
        watchlist_adjust_summary=wl_summary,
    )
    return {
        "snapshot": snap,
        "portfolio": pf_work,
        "verify": verify_out,
        "pre_verify": verify_out,
        "watchlist_adjust": wl_adjust_dict,
        "watchlist_adjust_summary": wl_summary,
        "code_review": code_review_result.to_dict(),
        "steps": steps,
    }


def morning_baseline_path(code: str) -> Path:
    from agent_reach.daily_run.snapshot_builder import _normalize_code

    norm = _normalize_code(str(code))
    return Path.home() / ".agent-reach" / "daily_run" / "baselines" / "morning" / f"{norm}.json"


def save_morning_baseline(
    snapshot: dict[str, Any],
    path: Optional[Path] = None,
    *,
    code: Optional[str] = None,
    primary_code: Optional[str] = None,
) -> Path:
    """Persist morning snapshot for later close verification."""
    import json

    from agent_reach.daily_run.snapshot_builder import _normalize_code

    norm = _normalize_code(str(code or snapshot.get("code") or ""))
    record = enrich_morning_baseline(snapshot)
    written: Optional[Path] = None
    if norm and norm != "MARKET":
        out = morning_baseline_path(norm)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written = out
        try:
            from agent_reach.daily_run.storage.hooks import on_baseline

            on_baseline("morning", norm, record, source_path=str(out))
        except Exception:
            pass

    pc = _normalize_code(str(primary_code)) if primary_code else None
    if path is not None or (pc and norm == pc):
        legacy = path or _default_baseline_path()
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return legacy
    if written:
        return written
    out = path or _default_baseline_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def load_morning_baseline(path: Optional[Path] = None, *, code: Optional[str] = None) -> dict[str, Any]:
    import json

    from agent_reach.daily_run.snapshot_builder import _normalize_code

    def _load_from_db(norm: str) -> Optional[dict[str, Any]]:
        try:
            from agent_reach.daily_run.storage.config import path_under_daily_run_data
            from agent_reach.daily_run.storage.readers import read_morning_baseline_from_store
            from agent_reach.daily_run.settings import load_settings

            per = morning_baseline_path(norm)
            legacy = _default_baseline_path()
            if legacy.exists() and not path_under_daily_run_data(legacy):
                return None
            if path_under_daily_run_data(per.parent) or path_under_daily_run_data(legacy.parent):
                from agent_reach.daily_run.storage.config import storage_db_reads_allowed

                if not storage_db_reads_allowed(load_settings(), file_path=legacy):
                    return None
                hit = read_morning_baseline_from_store(norm, settings=load_settings())
                if hit:
                    return hit
        except Exception:
            pass
        return None

    if code:
        norm = _normalize_code(str(code))
        db_row = _load_from_db(norm)
        if db_row:
            return db_row
        per = morning_baseline_path(norm)
        if per.exists():
            return json.loads(per.read_text(encoding="utf-8"))
        legacy = _default_baseline_path()
        if legacy.exists():
            data = json.loads(legacy.read_text(encoding="utf-8"))
            if _normalize_code(str(data.get("code", ""))) == norm:
                return data
        raise FileNotFoundError(
            f"未找到 {norm} 的早盘基线：{per}，请先运行 daily-run morning --save-baseline"
        )

    if path is None:
        from agent_reach.daily_run.trade_calendar import today_shanghai

        hit = _load_morning_baseline_from_holdings(session=today_shanghai())
        if hit:
            return hit
        try:
            from agent_reach.daily_run.close_morning_handoff import load_morning_handoff
            from agent_reach.daily_run.snapshot_builder import load_portfolio

            handoff = load_morning_handoff(morning_day=today_shanghai())
            if handoff:
                for code in [
                    _normalize_code(str(h.get("code") or ""))
                    for h in ((load_portfolio() or {}).get("holdings") or [])
                    if isinstance(h, dict)
                ]:
                    if not code:
                        continue
                    per = morning_baseline_path(code)
                    if per.is_file():
                        data = json.loads(per.read_text(encoding="utf-8"))
                        if isinstance(data, dict) and (data.get("portfolio") or {}).get("cash") is not None:
                            merged = dict(data)
                            merged["morning_handoff"] = handoff
                            return merged
        except Exception:
            pass

    p = path or _default_baseline_path()
    if path is None:
        try:
            from agent_reach.daily_run.snapshot_builder import load_portfolio

            primary = _normalize_code(str((load_portfolio() or {}).get("primary_code") or ""))
            if primary:
                db_row = _load_from_db(primary)
                if db_row:
                    return db_row
        except Exception:
            pass
    if not p.exists():
        raise FileNotFoundError(f"未找到早盘基线：{p}，请先运行 daily-run morning --save-baseline")
    legacy = json.loads(p.read_text(encoding="utf-8"))
    if path is None:
        from agent_reach.daily_run.trade_calendar import today_shanghai

        legacy_day = _baseline_session_date(legacy)
        if legacy_day is not None and legacy_day != today_shanghai():
            raise FileNotFoundError(
                f"legacy 早盘基线日期 {legacy_day} 与今日 {today_shanghai()} 不符，"
                f"请先运行 daily-run morning --save-baseline"
            )
    return legacy


def _morning_title(report: dict[str, Any]) -> str:
    name = report.get("name") or report.get("code") or "大盘"
    verdict = report.get("verdict", "")
    return f"🌅 股票大师 · {name} · {verdict}"


def _push_markdown(
    title: str,
    markdown: str,
    settings: dict[str, Any],
    config,
    *,
    report_type: str = "premarket",
    template: Optional[str] = None,
) -> dict[str, Any]:
    from agent_reach.config import Config
    from agent_reach.integrations.feishu import send_card
    from agent_reach.daily_run.panel.config import prepend_panel_card_header

    cfg_obj = config or Config()
    templates = settings.get("report", {})
    tpl = template or templates.get(f"feishu_template_{report_type}", "blue")
    card_md = prepend_panel_card_header(markdown, settings=settings)
    return send_card(cfg_obj, title, card_md, template=tpl)


def scheduled_start_notify_enabled(settings: dict[str, Any]) -> bool:
    sched = settings.get("schedule") or {}
    return sched.get("start_notify", True) is not False


def _scheduled_start_duration_hint(job: str, *, symbol_count: int = 1) -> str:
    if symbol_count <= 1:
        hints = {
            "morning": "1–3 分钟",
            "intraday": "3–8 分钟",
            "close": "5–15 分钟",
            "weekly": "2–5 分钟",
            "forecast": "2–5 分钟",
        }
        return hints.get(job, "1–5 分钟")
    low = max(1, int(symbol_count * 0.4))
    high = max(low + 1, int(symbol_count * 1.3))
    return f"约 {low}–{high} 分钟"


def scheduled_start_context(job: str, settings: dict[str, Any]) -> dict[str, Any]:
    """Build symbol_count / scan_id for scheduled start cards; skip=True when job won't run."""
    from agent_reach.daily_run.snapshot_builder import load_portfolio
    from agent_reach.daily_run.symbols import resolve_target_symbols

    pf = load_portfolio()
    symbol_count = 1
    scan_id: Optional[str] = None
    targets: list[str] = []

    if job in ("morning", "midday", "intraday", "close"):
        targets = resolve_target_symbols(pf, settings, workflow=job if job != "midday" else "intraday")
        symbol_count = len(targets) or 1

    if job in ("intraday", "midday"):
        from agent_reach.daily_run.intraday import next_scan_id_for_codes

        scan_id, at_limit = next_scan_id_for_codes(targets or None)
        if at_limit:
            return {"skip": True}

    return {"symbol_count": symbol_count, "scan_id": scan_id}


def send_scheduled_job_start_notification(
    job: str,
    config,
    settings: dict[str, Any],
    *,
    symbol_count: int = 1,
    scan_id: Optional[str] = None,
) -> None:
    from agent_reach.config import Config
    from agent_reach.integrations.feishu import send_card

    cfg = config or Config()
    templates = settings.get("report", {})
    template_keys = {
        "morning": "feishu_template_premarket",
        "midday": "feishu_template_midday",
        "intraday": "feishu_template_intraday",
        "close": "feishu_template_close",
        "weekly": "feishu_template_weekly",
        "forecast": "feishu_template_forecast",
    }
    default_templates = {
        "morning": "orange",
        "midday": "blue",
        "intraday": "blue",
        "close": "purple",
        "weekly": "blue",
        "forecast": "blue",
    }
    tpl_key = template_keys.get(job, "feishu_template_premarket")
    tpl = templates.get(tpl_key, default_templates.get(job, "blue"))
    duration = _scheduled_start_duration_hint(job, symbol_count=symbol_count)
    symbol_suffix = f" · {symbol_count}只" if symbol_count > 1 else ""

    if job == "morning":
        title = "🌅 早盘分析已启动" + symbol_suffix
        pipeline = "**数据审计** → **MSS 决策** → 飞书推送"
    elif job == "midday":
        scan_label = scan_id or "S?"
        title = f"☀️ 午盘 {scan_label} 已启动{symbol_suffix}"
        pipeline = "**宏观刷新** → **Lookback 锚点** → 飞书推送"
    elif job == "intraday":
        scan_label = scan_id or "S?"
        title = f"📊 盘中 {scan_label} 已启动{symbol_suffix}"
        pipeline = "**数据收集** → **Lookback MSS** → 飞书推送"
    elif job == "close":
        title = "🌆 收盘复盘已启动" + symbol_suffix
        pipeline = "**验证** → **深度复盘** → 飞书推送"
    elif job == "weekly":
        title = "📅 周报已启动"
        pipeline = "**本周 PnL** → **持仓/观察池** → 飞书推送"
    elif job == "forecast":
        title = "🔮 下周预测已启动"
        pipeline = "**宏观/板块** → **下周展望** → 飞书推送"
    else:
        title = f"⏱️ {job} 已启动"
        pipeline = "定时任务执行中"

    body = (
        "**股票大师 daily_run_skill**\n\n"
        f"正在执行：{pipeline}\n\n"
        f"预计完成时间：**{duration}**"
    )
    try:
        from agent_reach.daily_run.panel.config import prepend_panel_card_header

        body = prepend_panel_card_header(body, settings=settings)
    except Exception:
        pass
    send_card(cfg, title, body, template=tpl)


def _send_start_notification(config, settings: dict[str, Any]) -> None:
    """Backward-compatible morning-only alias (manual CLI)."""
    send_scheduled_job_start_notification("morning", config, settings)


def run_weekly(
    snapshot: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
    push: bool = True,
    title: Optional[str] = None,
    config=None,
    portfolio: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Saturday weekly summary: PnL, holdings, watchlist, hot sectors → Feishu."""
    from agent_reach.daily_run.weekly_digest import save_weekly_digest
    from agent_reach.daily_run.weekly_report import (
        generate_weekly_report,
        render_weekly_markdown,
        weekly_report_title,
    )

    cfg = effective_settings(settings)
    weekly_cfg = cfg.get("weekly_report") or {}
    harness_errors: list[str] = []
    if weekly_cfg.get("enabled", True) is False:
        return {"steps": ["skipped"], "message": "weekly_report disabled", "feishu": None}

    steps: list[str] = ["generate"]
    report = generate_weekly_report(snapshot, cfg, portfolio=portfolio)
    digest_path = save_weekly_digest(report.to_dict())
    steps.append("digest")

    from agent_reach.daily_run.week_forecast import next_trading_week_range
    from agent_reach.daily_run.weekly_close_loop import save_weekly_outlook_plan

    next_start, next_end = next_trading_week_range(report.week_end + timedelta(days=1))
    save_weekly_outlook_plan(
        week_end=report.week_end,
        week_start=report.week_start,
        next_week_outlook=report.next_week_outlook,
        target_week_start=next_start,
        target_week_end=next_end,
    )
    steps.append("outlook_plan_saved")

    from agent_reach.daily_run.weekly_analytics import save_weekly_issues

    if report.pending_issues:
        save_weekly_issues(report.pending_issues)
        steps.append("pending_issues_saved")

    from agent_reach.daily_run.watchlist_candidates import update_candidates_from_weekly

    wl_candidates = update_candidates_from_weekly(report, cfg)
    report.watchlist_candidates_update = wl_candidates
    steps.append("watchlist_candidates")

    from agent_reach.daily_run.skill_improvements_apply import apply_weekly_skill_closure

    skill_writeback = apply_weekly_skill_closure(report.to_dict(), cfg)
    if skill_writeback.get("skipped"):
        steps.append("skill_writeback_skipped")
    else:
        steps.append("skill_writeback")

    from agent_reach.daily_run.skill_rejected import refresh_rejected_strategies_for_week

    rejected_refresh = refresh_rejected_strategies_for_week(report.to_dict(), cfg)
    if rejected_refresh.get("skipped"):
        steps.append("rejected_refresh_skipped")
    else:
        steps.append("rejected_refresh")
        if rejected_refresh.get("archived"):
            steps.append(f"rejected_archived_{rejected_refresh['archived']}")
        if rejected_refresh.get("added"):
            steps.append(f"rejected_added_{len(rejected_refresh['added'])}")
        try:
            from agent_reach.daily_run.rejected_whatif_harness import (
                apply_weekly_rejected_whatif_harness_refinement,
            )

            rejected_whatif_refine = apply_weekly_rejected_whatif_harness_refinement(
                report.to_dict(),
                refresh_result=rejected_refresh,
                settings=cfg,
            )
            if not rejected_whatif_refine.get("skipped"):
                steps.append("rejected_whatif_harness")
        except Exception as exc:
            _workflow_harness_error(harness_errors, "rejected_whatif_harness", exc)
        if skill_writeback.get("synced_skills"):
            steps.append(f"skill_sync_{len(skill_writeback['synced_skills'])}")
        if skill_writeback.get("applied_config"):
            steps.append(f"settings_applied_{len(skill_writeback['applied_config'])}")
        audit = skill_writeback.get("skill_audit") or {}
        if audit and audit.get("ok") is not False:
            steps.append("skill_audit")
            if audit.get("fixes"):
                steps.append(f"skill_audit_fixes_{len(audit['fixes'])}")
        gates = audit.get("gates") or {}
        if gates and gates.get("ok") is False and not gates.get("skipped"):
            steps.append("skill_gates_failed")

    harness_result: dict[str, Any] = {}
    layer_a_refinement_id = ""
    weekly_skills_report = None
    try:
        from agent_reach.daily_run.weekly_harness_skills import (
            run_weekly_harness_refinements,
            run_weekly_layer_a_refinement,
        )

        weekly_skills_report = run_weekly_harness_refinements(
            report.to_dict(),
            settings=cfg,
            skill_writeback=skill_writeback,
        )
        harness_result["finance_variance"] = weekly_skills_report.finance_variance
        harness_result["finance_close_plan"] = weekly_skills_report.finance_close_plan
        harness_result["run_guard"] = weekly_skills_report.run_guard

        weekly_evidence = {
            "report": report.to_dict(),
            "applied_config": skill_writeback.get("applied_config") or [],
        }
        layer_a = run_weekly_layer_a_refinement(weekly_evidence, settings=cfg)
        harness_result["layer_a"] = layer_a
        weekly_skills_report.weekly_layer_a = layer_a
        if layer_a.get("refinement_id"):
            layer_a_refinement_id = str(layer_a["refinement_id"])
            steps.append("harness_layer_a")
        if weekly_skills_report.run_guard.get("refinement_id"):
            steps.append("harness_run_guard")
        harness_result["weekly_skills"] = weekly_skills_report.to_dict()
    except Exception as exc:
        _workflow_harness_error(harness_errors, "weekly_harness_layer_a", exc)
        harness_result["layer_a"] = {"skipped": True, "error": str(exc)}

    gates = ((skill_writeback.get("skill_audit") or {}).get("gates") or {})
    block_push = bool(gates.get("block_weekly_push"))
    gate_alert: str = ""
    if block_push:
        from agent_reach.daily_run.skill_gates import format_gate_alert_markdown

        gate_alert = format_gate_alert_markdown(gates)
        steps.append("push_blocked_skill_gates")

    try:
        from agent_reach.daily_run.harness import refine_after_job_llm

        weekly_evidence = {
            "report": report.to_dict(),
            "applied_config": skill_writeback.get("applied_config") or [],
        }
        layer_b = refine_after_job_llm("weekly", evidence=weekly_evidence, settings=cfg)
        harness_result["layer_b"] = layer_b
        if layer_b.get("refinement_id"):
            steps.append("harness_layer_b")
    except Exception as exc:
        _workflow_harness_error(harness_errors, "weekly_harness_layer_b", exc)
        harness_result["layer_b"] = {"skipped": True, "error": str(exc)}

    harness_result["weekly_skills"] = harness_result.get("weekly_skills") or (
        weekly_skills_report.to_dict() if weekly_skills_report is not None else {}
    )

    rollback: dict[str, Any] = {"skipped": True}
    if not block_push:
        from agent_reach.daily_run.harness import auto_rollback_on_bad_trade

        try:
            rollback = auto_rollback_on_bad_trade(
                portfolio_summary={"weekly_pnl_pct": report.weekly_pnl_pct},
                harness_result=harness_result,
                settings=cfg,
                job="weekly",
            )
        except Exception as exc:
            _workflow_harness_error(harness_errors, "weekly_harness_auto_rollback", exc)
            rollback = {"skipped": True, "error": str(exc)}
        if rollback.get("triggered"):
            harness_result["auto_rollback"] = rollback

    cfg = effective_settings(settings)

    from agent_reach.daily_run.report_narrative import generate_weekly_narrative

    report.llm_narrative = generate_weekly_narrative(
        report.to_dict(),
        settings=cfg,
        harness_result=harness_result,
    )
    from agent_reach.daily_run.ta_patterns import (
        build_weekly_invest_debate_context,
        build_weekly_reflection_context,
        generate_decision_reflection,
        generate_invest_debate_narrative,
        persist_decision_reflection,
    )

    report.decision_reflection = generate_decision_reflection(
        build_weekly_reflection_context(report.to_dict()),
        settings=cfg,
    )
    persist_decision_reflection(report.decision_reflection, job_scope="weekly", settings=cfg)
    report.invest_debate_narrative = generate_invest_debate_narrative(
        build_weekly_invest_debate_context(report.to_dict()),
        settings=cfg,
    )
    from agent_reach.daily_run.thesis_evolution import attach_weekly_thesis_evolution

    report.thesis_evolution = attach_weekly_thesis_evolution(report.to_dict(), settings=cfg)
    steps.append("llm_narrative")
    steps.append("thesis_evolution")

    md = render_weekly_markdown(report)
    from agent_reach.daily_run.berkshire.news_pulse import append_news_pulse_markdown

    weekly_pf = dict(portfolio or snapshot.get("portfolio") or {})
    if not weekly_pf.get("watchlist") and getattr(report, "watchlist", None):
        weekly_pf["watchlist"] = list(report.watchlist)
    if not weekly_pf.get("holdings") and getattr(report, "holdings", None):
        weekly_pf["holdings"] = list(report.holdings)
    md = append_news_pulse_markdown(md, weekly_pf, settings=cfg, workflow="weekly")
    steps.append("render")

    feishu_result = None
    if push and not block_push:
        from agent_reach.config import Config

        from agent_reach.daily_run.report_push import (
            push_report_sections,
            render_weekly_push_sections,
            split_push_enabled,
        )

        cfg_obj = config or Config()
        sections = render_weekly_push_sections(report)
        from agent_reach.daily_run.deepseek_interpretation_cards import append_job_interpretation_report_section

        sections = append_job_interpretation_report_section(
            sections,
            report.decision_reflection,
            job="decision_reflection",
            category="decision_reflection",
            settings=cfg,
        )
        sections = append_job_interpretation_report_section(
            sections,
            report.invest_debate_narrative,
            job="invest_debate",
            category="invest_debate_interpretation",
            settings=cfg,
        )
        from agent_reach.daily_run.berkshire.news_pulse import append_news_pulse_section

        sections = append_news_pulse_section(
            sections,
            weekly_pf,
            settings=cfg,
            workflow="weekly",
        )
        feishu_result = push_report_sections(
            sections,
            settings=cfg,
            config=cfg_obj,
            report_type="weekly",
            fallback_title=title or weekly_report_title(report),
            template=cfg.get("report", {}).get("feishu_template_weekly", "blue"),
            split=split_push_enabled(cfg, report_kind="weekly"),
        )
        steps.append("push")
        if feishu_result.get("mode") == "split":
            steps.append(f"push_split_{feishu_result.get('count', 0)}")
    elif push and block_push and gate_alert:
        from agent_reach.config import Config
        from agent_reach.daily_run.report_push import ReportSection, push_report_sections

        cfg_obj = config or Config()
        feishu_result = push_report_sections(
            [ReportSection(category="weekly_insights", title="Skill 门禁", body=gate_alert)],
            settings=cfg,
            config=cfg_obj,
            report_type="weekly",
            fallback_title="⛔ 周六 Skill 门禁未通过",
            template="red",
            split=False,
        )
        steps.append("push_gate_alert")

    if push and not block_push:
        from agent_reach.config import Config

        cfg_obj = config or Config()
        summary_enabled = _harness_push_summary_enabled(cfg, report_kind="weekly")
        if summary_enabled and _push_harness_summary_card(
            harness_result,
            settings=cfg,
            config=cfg_obj,
            report_kind="weekly",
            harness_errors=harness_errors,
            week_start=str(report.week_start or ""),
            week_end=str(report.week_end or ""),
        ):
            steps.append("push_harness_summary")
        steps.extend(
            push_harness_followups(
                settings=cfg,
                config=cfg_obj,
                report_kind="weekly",
                harness_result=harness_result,
                harness_errors=harness_errors,
                push=True,
                summary_in_main_push=summary_enabled,
            )
        )

    layer_b_refinement_id = ""
    for layer in (harness_result.get("layer_b") or {},):
        if isinstance(layer, dict) and layer.get("refinement_id"):
            layer_b_refinement_id = str(layer["refinement_id"])
            break
    if layer_b_refinement_id and layer_b_refinement_id != layer_a_refinement_id:
        from agent_reach.daily_run.skill_improvements_apply import annotate_weekly_harness_audit

        audit_note = annotate_weekly_harness_audit(
            week_start=str(report.week_start or ""),
            week_end=str(report.week_end or ""),
            refinement_id=layer_b_refinement_id,
            settings=cfg,
            skip_sync=True,
        )
        steps.append("harness_skill_annotate")
        skill_writeback["harness_annotation"] = audit_note
        if (audit_note.get("skill_changed") or audit_note.get("fragment_changed")) and weekly_cfg.get(
            "skill_sync_local", True
        ) is not False:
            from agent_reach.daily_run.skill_improvements_apply import sync_canonical_skill_to_local

            sync_canonical_skill_to_local(cfg)
            steps.append("skill_sync_post_harness")

    return {
        "steps": steps,
        "report": report.to_dict(),
        "digest_path": str(digest_path),
        "watchlist_candidates": wl_candidates,
        "skill_writeback": skill_writeback,
        "llm_narrative": report.llm_narrative,
        "harness": harness_result,
        "markdown": md,
        "feishu": feishu_result,
        **({"harness_errors": harness_errors} if harness_errors else {}),
    }


def run_forecast(
    snapshot: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
    push: bool = True,
    title: Optional[str] = None,
    config=None,
    portfolio: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Sunday next-week forecast: MSS paths, symbols, news → Feishu."""
    from agent_reach.daily_run.week_forecast import (
        attach_forecast_narrative,
        forecast_title,
        generate_week_forecast,
        persist_week_forecast,
        render_forecast_markdown,
    )

    cfg = effective_settings(settings)
    wf_cfg = cfg.get("week_forecast") or {}
    harness_errors: list[str] = []
    if wf_cfg.get("enabled", True) is False:
        return {"steps": ["skipped"], "message": "week_forecast disabled", "feishu": None}

    from agent_reach.daily_run.xueqiu_cookie_health import refresh_xueqiu_cookie_from_browser

    cookie_refresh = refresh_xueqiu_cookie_from_browser(settings=cfg, config=config)
    steps: list[str] = []
    if wf_cfg.get("xueqiu_cookie_auto_refresh_from_browser", True) is not False:
        steps.append("xueqiu_cookie_refresh")

    steps.append("generate")
    forecast = generate_week_forecast(snapshot, cfg, portfolio=portfolio)
    forecast.xueqiu_cookie_refresh = cookie_refresh

    # Harness refinements run before narrative/push (mirrors run_weekly) so the
    # 规则解读 card and harness-summary followup reflect the same-day forecast_calibrate
    # evidence instead of arriving after the user already saw the main forecast card.
    harness_result: dict[str, Any] = {}
    try:
        from agent_reach.daily_run.forecast_harness_skills import (
            run_forecast_harness_refinements,
            run_forecast_layer_a_refinement,
        )
        from agent_reach.daily_run.harness import refine_after_job_llm

        forecast_dict = forecast.to_dict()
        skills_report = run_forecast_harness_refinements(forecast_dict, settings=cfg)
        forecast_evidence = {"forecast": forecast_dict}
        layer_a = run_forecast_layer_a_refinement(forecast_evidence, settings=cfg)
        layer_b = refine_after_job_llm("forecast", evidence=forecast_evidence, settings=cfg)
        harness_result = {
            "forecast_calibrate": skills_report.forecast_calibrate,
            "layer_a": layer_a,
            "layer_b": layer_b,
            "forecast_skills": skills_report.to_dict(),
        }
    except Exception as exc:
        _workflow_harness_error(harness_errors, "forecast_harness", exc)
        harness_result = {"skipped": True, "error": str(exc)}

    attach_forecast_narrative(forecast, settings=cfg, harness_result=harness_result)
    steps.append("llm_narrative")

    from datetime import timedelta

    from agent_reach.daily_run.forecast_structured import attach_structured_forecast
    from agent_reach.daily_run.weekly_digest import load_weekly_digest
    from agent_reach.daily_run.weekly_signals import build_next_week_outlook

    pf = portfolio or snapshot.get("portfolio") or {}
    week_start = (
        forecast.week_start
        if hasattr(forecast, "week_start") and isinstance(getattr(forecast, "week_start"), date)
        else date.fromisoformat(str(forecast.to_dict()["week_start"]))
    )
    prior_friday = week_start - timedelta(days=3)
    digest = load_weekly_digest()
    from agent_reach.daily_run.close_morning_handoff import load_close_handoff

    handoff = load_close_handoff(close_day=prior_friday, settings=cfg) or {}
    saved_outlook = handoff.get("next_week_outlook")
    if isinstance(saved_outlook, dict) and saved_outlook.get("operation_plan"):
        outlook = saved_outlook
        steps.append("outlook_from_close_handoff")
    else:
        outlook = build_next_week_outlook(
            week_end=prior_friday,
            holdings=list(pf.get("holdings") or []),
            watchlist=list(pf.get("watchlist") or []),
            settings=cfg,
            watchlist_intel=getattr(forecast, "watchlist_intel", None) or snapshot.get("watchlist_intel"),
        )
    enriched = attach_structured_forecast(
        {**forecast.to_dict(), "_snapshot": snapshot},
        portfolio=pf,
        settings=cfg,
        digest=digest,
        outlook=outlook,
    )
    forecast.structured_predictions = enriched.get("structured_predictions") or {}
    forecast.operation_plans = enriched.get("operation_plans") or []
    forecast.prior_week_verification = enriched.get("prior_week_verification") or {}
    forecast.risk_calendar = enriched.get("risk_calendar") or []
    forecast.operation_matrix = enriched.get("operation_matrix") or {}
    forecast.portfolio_snapshot = pf
    forecast.harness_result = harness_result
    forecast.outlook = outlook
    steps.append("structured_forecast")

    from agent_reach.daily_run.ta_patterns import (
        build_forecast_invest_debate_context,
        build_forecast_reflection_context,
        generate_decision_reflection,
        generate_invest_debate_narrative,
        persist_decision_reflection,
    )

    forecast_dict = forecast.to_dict()
    forecast.decision_reflection = generate_decision_reflection(
        build_forecast_reflection_context(forecast_dict),
        settings=cfg,
    )
    persist_decision_reflection(forecast.decision_reflection, job_scope="forecast", settings=cfg)
    forecast.invest_debate_narrative = generate_invest_debate_narrative(
        build_forecast_invest_debate_context(forecast_dict),
        settings=cfg,
    )
    steps.append("ta_patterns")

    from agent_reach.daily_run.thesis_evolution import attach_forecast_thesis_evolution

    forecast.thesis_evolution = attach_forecast_thesis_evolution(forecast.to_dict(), settings=cfg)
    steps.append("thesis_evolution")

    try:
        from agent_reach.daily_run.week_open_overlay import build_and_save_week_open_overlay

        week_open_path = build_and_save_week_open_overlay(
            {**forecast.to_dict(), "outlook": outlook},
            outlook=outlook,
            settings=cfg,
        )
        if week_open_path:
            steps.append("week_open_overlay")
    except Exception as exc:
        _workflow_harness_error(harness_errors, "week_open_overlay", exc)

    prune_result = None
    prune_feishu = None
    try:
        from agent_reach.daily_run.storage import storage_enabled
        from agent_reach.daily_run.storage.config import prune_settings
        from agent_reach.daily_run.storage.prune import push_prune_result_card, run_scheduled_prune

        prune_cfg = prune_settings(cfg)
        if storage_enabled(cfg) and prune_cfg.get("auto_on_forecast", True):
            prune_result = run_scheduled_prune(settings=cfg)
            forecast.storage_prune = prune_result or {}
            steps.append("storage_prune")
            if push and prune_cfg.get("push_card", True) is not False:
                from agent_reach.config import Config

                cfg_obj = config or Config()
                prune_feishu = push_prune_result_card(
                    prune_result,
                    settings=cfg,
                    config=cfg_obj,
                )
                if prune_feishu:
                    steps.append("push_storage_prune")
    except Exception as exc:
        _workflow_harness_error(harness_errors, "storage_prune", exc)

    path = persist_week_forecast(forecast)
    steps.append("persist")

    md = render_forecast_markdown(forecast)
    from agent_reach.daily_run.berkshire.news_pulse import append_news_pulse_markdown

    md = append_news_pulse_markdown(md, pf, settings=cfg, workflow="forecast")
    steps.append("render")

    feishu_result = None
    if push:
        from agent_reach.config import Config

        from agent_reach.daily_run.report_push import (
            push_report_sections,
            render_forecast_push_sections,
            split_push_enabled,
        )

        cfg_obj = config or Config()
        sections = render_forecast_push_sections(forecast)
        from agent_reach.daily_run.deepseek_interpretation_cards import append_job_interpretation_report_section

        sections = append_job_interpretation_report_section(
            sections,
            forecast.decision_reflection,
            job="decision_reflection",
            category="decision_reflection",
            settings=cfg,
        )
        sections = append_job_interpretation_report_section(
            sections,
            forecast.invest_debate_narrative,
            job="invest_debate",
            category="invest_debate_interpretation",
            settings=cfg,
        )
        from agent_reach.daily_run.berkshire.news_pulse import append_news_pulse_section

        sections = append_news_pulse_section(
            sections,
            pf,
            settings=cfg,
            workflow="forecast",
        )
        feishu_result = push_report_sections(
            sections,
            settings=cfg,
            config=cfg_obj,
            report_type="forecast",
            fallback_title=title or forecast_title(forecast),
            template=cfg.get("report", {}).get("feishu_template_forecast", "blue"),
            split=split_push_enabled(cfg, report_kind="forecast"),
        )
        steps.append("push")
        if feishu_result.get("mode") == "split":
            steps.append(f"push_split_{feishu_result.get('count', 0)}")

    if push:
        from agent_reach.config import Config

        cfg_obj = config or Config()
        steps.extend(
            push_harness_followups(
                settings=cfg,
                config=cfg_obj,
                report_kind="forecast",
                harness_result=harness_result,
                harness_errors=harness_errors,
                push=True,
                summary_in_main_push=True,
            )
        )

    return {
        "steps": steps,
        "xueqiu_cookie_refresh": cookie_refresh,
        "forecast": forecast.to_dict(),
        "forecast_path": str(path),
        "harness": harness_result,
        "markdown": md,
        "feishu": feishu_result,
        "storage_prune": prune_result,
        "storage_prune_feishu": prune_feishu,
        **({"harness_errors": harness_errors} if harness_errors else {}),
    }
