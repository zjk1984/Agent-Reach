# -*- coding: utf-8
"""Weekly MSS forecast spread grid → harness policy (AR-60)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.harness_evolution_optimizers import (
    _FORECAST_BOUNDS,
    format_forecast_policy_line,
)


def spread_optimize_harness_cfg(settings: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    raw = dict((settings or {}).get("mss_forecast") or {})
    block = dict(raw.get("spread_optimize_harness") or {})
    return {
        "enabled": block.get("enabled", False) is True,
        "harness_evolve": block.get("harness_evolve", True) is not False,
        "min_replay_days": max(1, int(block.get("min_replay_days", 2))),
        "min_hit_improvement_pp": float(block.get("min_hit_improvement_pp", 5.0)),
        "vol_hint_default": float(block.get("vol_hint_default", 1.0)),
        "base_spread_grid": [int(x) for x in (block.get("base_spread_grid") or [6, 8, 10, 12, 14])],
        "vol_multiplier_grid": [int(x) for x in (block.get("vol_multiplier_grid") or [4, 6, 8, 10])],
        "index_max_weeks": max(4, int(block.get("index_max_weeks", 26))),
    }


def spread_optimize_reports_dir() -> Path:
    return Path.home() / ".agent-reach" / "daily_run" / "reports" / "mss_spread_optimize"


def spread_optimize_index_path() -> Path:
    return spread_optimize_reports_dir() / "index.json"


def spread_optimize_week_path(week_start: str) -> Path:
    ws = str(week_start or "")[:10]
    return spread_optimize_reports_dir() / f"{ws}.json"


def _effective_spread(base_spread: float, vol_multiplier: float, vol_hint: float) -> float:
    return float(base_spread) + float(vol_multiplier) * float(vol_hint)


def _collect_replay_days(forecast: dict[str, Any]) -> list[dict[str, Any]]:
    actuals = dict(forecast.get("actuals") or {})
    days: list[dict[str, Any]] = []
    for ds in sorted(actuals.keys()):
        row = dict(actuals.get(ds) or {})
        pred = row.get("mss_predicted")
        actual = row.get("mss_actual")
        if not pred or len(pred) != 2 or actual is None:
            continue
        try:
            lo, hi = float(pred[0]), float(pred[1])
            act = float(actual)
        except (TypeError, ValueError):
            continue
        if lo > hi:
            lo, hi = hi, lo
        center = (lo + hi) / 2.0
        half = max((hi - lo) / 2.0, 0.5)
        days.append(
            {
                "date": str(ds)[:10],
                "center": center,
                "half_width": half,
                "actual": act,
                "mss_hit": row.get("mss_hit"),
            }
        )
    return days


def _hit_rate_for_params(
    days: list[dict[str, Any]],
    *,
    base_spread: float,
    vol_multiplier: float,
    vol_hint: float,
    ref_base: float,
    ref_vol: float,
) -> tuple[float, int, int]:
    old_eff = _effective_spread(ref_base, ref_vol, vol_hint)
    new_eff = _effective_spread(base_spread, vol_multiplier, vol_hint)
    if old_eff <= 0:
        old_eff = 1.0
    scale = new_eff / old_eff
    hits = 0
    for day in days:
        half = float(day["half_width"]) * scale
        center = float(day["center"])
        lo, hi = center - half, center + half
        act = float(day["actual"])
        if lo <= act <= hi:
            hits += 1
    total = len(days)
    rate = (hits / total * 100.0) if total else 0.0
    return rate, hits, total


def run_mss_spread_grid(
    forecast: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Grid-search base_spread / vol_multiplier against week MSS range replays."""
    cfg = spread_optimize_harness_cfg(settings)
    if not cfg["enabled"]:
        return {"skipped": True, "reason": "spread_optimize_harness disabled"}

    days = _collect_replay_days(forecast)
    if len(days) < cfg["min_replay_days"]:
        return {
            "skipped": True,
            "reason": f"MSS replay days {len(days)} < min {cfg['min_replay_days']}",
            "replay_days": len(days),
        }

    from agent_reach.daily_run.harness_policy import forecast_int_default

    ref_base = float(forecast_int_default(settings or {}, "base_spread"))
    ref_vol = float(forecast_int_default(settings or {}, "vol_multiplier"))
    vol_hint = float(cfg["vol_hint_default"])

    current_rate, current_hits, total = _hit_rate_for_params(
        days,
        base_spread=ref_base,
        vol_multiplier=ref_vol,
        vol_hint=vol_hint,
        ref_base=ref_base,
        ref_vol=ref_vol,
    )

    lo_bs, hi_bs = _FORECAST_BOUNDS["base_spread"]
    lo_vm, hi_vm = _FORECAST_BOUNDS["vol_multiplier"]

    best: Optional[dict[str, Any]] = None
    trials = 0
    for bs in cfg["base_spread_grid"]:
        for vm in cfg["vol_multiplier_grid"]:
            bs_f = max(lo_bs, min(hi_bs, float(bs)))
            vm_f = max(lo_vm, min(hi_vm, float(vm)))
            trials += 1
            rate, hits, _ = _hit_rate_for_params(
                days,
                base_spread=bs_f,
                vol_multiplier=vm_f,
                vol_hint=vol_hint,
                ref_base=ref_base,
                ref_vol=ref_vol,
            )
            if best is None or rate > float(best["hit_rate_pct"]) or (
                rate == float(best["hit_rate_pct"])
                and (bs_f + vm_f) < float(best["base_spread"]) + float(best["vol_multiplier"])
            ):
                best = {
                    "base_spread": round(bs_f, 1),
                    "vol_multiplier": round(vm_f, 1),
                    "hit_rate_pct": round(rate, 2),
                    "hits": hits,
                    "total": total,
                }

    assert best is not None
    improvement = round(float(best["hit_rate_pct"]) - current_rate, 2)
    recommend = improvement >= cfg["min_hit_improvement_pp"]

    ws = str(forecast.get("week_start") or "")[:10]
    we = str(forecast.get("week_end") or "")[:10]
    return {
        "skipped": False,
        "week_start": ws,
        "week_end": we,
        "trials": trials,
        "replay_days": len(days),
        "current": {
            "base_spread": ref_base,
            "vol_multiplier": ref_vol,
            "hit_rate_pct": round(current_rate, 2),
            "hits": current_hits,
            "total": total,
        },
        "best": best,
        "hit_improvement_pp": improvement,
        "recommend_harness": recommend,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def spread_optimize_to_harness_evidence(result: dict[str, Any]) -> dict[str, Any]:
    if result.get("skipped") or not result.get("recommend_harness"):
        return {
            "memory": [],
            "policy": [],
            "playbook": [],
            "plan": [],
            "summary": "mss_spread_optimize no recommendation",
        }

    best = dict(result.get("best") or {})
    cur = dict(result.get("current") or {})
    memory = [
        (
            f"MSS spread grid {result.get('week_start')}~{result.get('week_end')}: "
            f"命中率 {cur.get('hit_rate_pct')}%→{best.get('hit_rate_pct')}% "
            f"({result.get('replay_days')} 交易日 replay)"
        ),
    ]
    policy_line = format_forecast_policy_line(
        {"base_spread": best["base_spread"], "vol_multiplier": best["vol_multiplier"]},
        rationale=f"grid +{result.get('hit_improvement_pp')}pp",
    )
    policy = [policy_line] if policy_line else []
    playbook = [
        (
            f"MSS spread 周度 grid：base_spread {cur.get('base_spread')}→{best.get('base_spread')} "
            f"vol_multiplier {cur.get('vol_multiplier')}→{best.get('vol_multiplier')}"
        ),
    ]
    plan = ["mss_spread_optimize：周六 weekly 复核 effective spread 与 grid 建议"]
    return {
        "memory": memory,
        "policy": policy,
        "playbook": playbook,
        "plan": plan,
        "summary": f"mss_spread grid +{result.get('hit_improvement_pp')}pp",
    }


def _index_compact_row(record: dict[str, Any]) -> dict[str, Any]:
    best = record.get("best") or {}
    return {
        "week_start": record.get("week_start"),
        "hit_rate_pct": best.get("hit_rate_pct"),
        "base_spread": best.get("base_spread"),
        "vol_multiplier": best.get("vol_multiplier"),
        "recommend_harness": record.get("recommend_harness"),
        "path": record.get("path"),
    }


def load_spread_optimize_index(*, max_weeks: int = 26) -> list[dict[str, Any]]:
    path = spread_optimize_index_path()
    if not path.is_file():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(rows, list):
        return []
    return rows[-max_weeks:]


def save_spread_optimize_index(rows: list[dict[str, Any]], *, max_weeks: int = 26) -> None:
    path = spread_optimize_index_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = rows[-max_weeks:]
    path.write_text(json.dumps(trimmed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def persist_mss_spread_optimize_closure(
    forecast: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Saturday weekly: persist grid result; optional harness refine when recommend."""
    cfg = spread_optimize_harness_cfg(settings)
    if not cfg["enabled"]:
        return {"skipped": True, "reason": "spread_optimize_harness disabled"}

    result = run_mss_spread_grid(forecast, settings=settings)
    if result.get("skipped"):
        return result

    week_path = spread_optimize_week_path(str(result.get("week_start") or ""))
    week_path.parent.mkdir(parents=True, exist_ok=True)
    record = {**result, "path": str(week_path)}
    week_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    index_rows = load_spread_optimize_index(max_weeks=cfg["index_max_weeks"])
    compact = _index_compact_row(record)
    index_rows = [r for r in index_rows if r.get("week_start") != compact.get("week_start")]
    index_rows.append(compact)
    index_rows.sort(key=lambda r: str(r.get("week_start") or ""))
    save_spread_optimize_index(index_rows, max_weeks=cfg["index_max_weeks"])

    harness: dict[str, Any] = {"skipped": True, "reason": "harness_evolve off or no recommend"}
    if cfg["harness_evolve"] and result.get("recommend_harness"):
        harness = apply_mss_spread_optimize_harness_refinement(forecast, settings=settings, grid_result=result)

    return {
        "skipped": False,
        "path": str(week_path),
        "week_start": result.get("week_start"),
        "record": record,
        "harness_refine": harness,
    }


def apply_mss_spread_optimize_harness_refinement(
    forecast: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
    grid_result: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    from agent_reach.daily_run.harness_skill_base import apply_skill_refinement

    cfg = spread_optimize_harness_cfg(settings)
    if not cfg["enabled"]:
        return {"skipped": True, "reason": "spread_optimize_harness disabled", "job": "mss_spread_optimize"}
    if not cfg["harness_evolve"]:
        return {"skipped": True, "reason": "spread_optimize_harness.harness_evolve disabled", "job": "mss_spread_optimize"}

    result = grid_result or run_mss_spread_grid(forecast, settings=settings)
    if result.get("skipped"):
        return {**result, "job": "mss_spread_optimize"}
    if not result.get("recommend_harness"):
        return {
            "skipped": True,
            "reason": f"improvement {result.get('hit_improvement_pp')}pp below threshold",
            "job": "mss_spread_optimize",
            "grid": result,
        }

    evidence = spread_optimize_to_harness_evidence(result)
    evidence["forge_domain"] = {
        "week_start": result.get("week_start"),
        "best": result.get("best"),
        "current": result.get("current"),
        "trials": result.get("trials"),
    }
    evidence["rigor_domain"] = dict(evidence["forge_domain"])
    refine = apply_skill_refinement("mss_spread_optimize", evidence, settings=settings)
    return {**refine, "grid": result, "job": "mss_spread_optimize"}


def apply_mss_spread_optimize_from_weekly_report(
    report: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    from agent_reach.daily_run.week_forecast import load_forecast

    ws = str(report.get("week_start") or "")[:10]
    if not ws:
        return {"skipped": True, "reason": "no week_start", "job": "mss_spread_optimize"}
    try:
        forecast = load_forecast(date.fromisoformat(ws))
    except ValueError:
        forecast = None
    if not forecast:
        return {"skipped": True, "reason": "no week forecast on disk", "job": "mss_spread_optimize"}
    return apply_mss_spread_optimize_harness_refinement(forecast, settings=settings)