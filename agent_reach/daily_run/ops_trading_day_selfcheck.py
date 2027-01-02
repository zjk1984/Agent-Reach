# -*- coding: utf-8
"""08:15 CST read-only trading-day selfcheck (cron, quotes, job_health) — no repairs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.job_health import PRECHECK_HEALTH_JOBS, _load as load_job_health
from agent_reach.daily_run.job_health import assess_job_health_entry
from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.trade_calendar import is_trading_day, today_shanghai, trading_day_on_or_before

TRADING_DAY_SELFCHECK_SCHEMA_VERSION = 1

DEFAULT_STATUS_DIR = Path.home() / ".agent-reach" / "daily_run" / "ops"


def selfcheck_status_path(as_of: Optional[str] = None) -> Path:
    day = (as_of or today_shanghai().isoformat())[:10]
    return DEFAULT_STATUS_DIR / f"trading-day-selfcheck-{day}.json"


def _selfcheck_cfg(settings: dict[str, Any]) -> dict[str, Any]:
    raw = (settings.get("ops") or {}).get("trading_day_selfcheck") or {}
    fragments = raw.get("required_cron_fragments")
    if isinstance(fragments, list) and fragments:
        cron_frags = [str(x) for x in fragments]
    else:
        cron_frags = [
            "daily-run-local-cron.sh",
            "daily-run-local-cron.sh morning",
            "daily-run-local-cron.sh close",
            "ops-trading-day-precheck.sh",
            "ops-quote-probe.sh",
        ]
    return {
        "enabled": raw.get("enabled", True) is not False,
        "required_cron_fragments": cron_frags,
        "write_status": raw.get("write_status", True) is not False,
    }


@dataclass
class SelfCheckResult:
    name: str
    ok: bool
    detail: str
    severity: str = "fail"  # fail | warn | info

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "severity": self.severity,
        }


def _read_user_crontab() -> str:
    try:
        proc = subprocess.run(
            ["crontab", "-l"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return ""
        return proc.stdout or ""
    except (OSError, FileNotFoundError):
        return ""


def check_cron_entries(
    settings: dict[str, Any],
    *,
    crontab_text: Optional[str] = None,
) -> SelfCheckResult:
    cfg = _selfcheck_cfg(settings)
    required = cfg["required_cron_fragments"]
    text = crontab_text if crontab_text is not None else _read_user_crontab()
    if not text.strip():
        return SelfCheckResult(
            "cron",
            False,
            "无法读取用户 crontab（未安装或为空）",
            severity="warn",
        )
    missing = [frag for frag in required if frag not in text]
    if missing:
        return SelfCheckResult(
            "cron",
            False,
            f"缺少关键条目 fragment：{', '.join(missing)}",
            severity="warn",
        )
    return SelfCheckResult("cron", True, f"已匹配 {len(required)} 个关键 fragment", severity="info")


def check_trade_session_date(
    *,
    settings: dict[str, Any],
    portfolio: Optional[dict[str, Any]] = None,
    today: Optional[date] = None,
) -> SelfCheckResult:
    from agent_reach.daily_run.snapshot_builder import load_portfolio

    today = today or today_shanghai()
    trading, reason = is_trading_day(today, settings=settings)
    expected = today if trading else trading_day_on_or_before(today, settings=settings)

    if portfolio is None:
        try:
            portfolio = load_portfolio(settings=settings)
        except FileNotFoundError as exc:
            return SelfCheckResult("trade_session_date", False, f"无 portfolio：{exc}")

    raw = str(portfolio.get("trade_session_date") or "")[:10]
    if not raw:
        return SelfCheckResult(
            "trade_session_date",
            False,
            f"portfolio 缺 trade_session_date；期望 {expected.isoformat() if expected else '—'}（{reason}）",
            severity="warn",
        )
    try:
        sess = date.fromisoformat(raw)
    except ValueError:
        return SelfCheckResult("trade_session_date", False, f"trade_session_date 不可解析：{raw!r}")

    if expected and sess != expected:
        return SelfCheckResult(
            "trade_session_date",
            False,
            f"portfolio={sess.isoformat()}，期望当日/最近交易日 {expected.isoformat()}（今日：{reason}）",
            severity="warn",
        )
    return SelfCheckResult(
        "trade_session_date",
        True,
        f"portfolio.trade_session_date={sess.isoformat()}（期望 {expected.isoformat() if expected else '—'}）",
        severity="info",
    )


def _configured_quote_sources(settings: dict[str, Any]) -> list[str]:
    from agent_reach.daily_run.quote_fetch import DEFAULT_QUOTE_SOURCES

    raw = (settings.get("quote_fetch") or {}).get("sources")
    if isinstance(raw, list) and raw:
        return [str(s) for s in raw]
    return list(DEFAULT_QUOTE_SOURCES)


def _settings_for_single_quote_source(settings: dict[str, Any], source: str) -> dict[str, Any]:
    merged = dict(settings)
    qf = dict(merged.get("quote_fetch") or {})
    qf["sources"] = [source]
    qf["max_retries"] = min(int(qf.get("max_retries", 2)), 1)
    merged["quote_fetch"] = qf
    return merged


def _probe_quote_source(
    source: str,
    *,
    settings: dict[str, Any],
) -> tuple[bool, str]:
    """Lightweight connectivity probe aligned with quote_fetch source order."""
    code = "600519"
    if source in ("eastmoney", "sina", "tencent"):
        from agent_reach.daily_run.quote_fetch import fetch_quotes_map

        probe_settings = (
            settings if source == "eastmoney" else _settings_for_single_quote_source(settings, source)
        )
        try:
            result = fetch_quotes_map([code], settings=probe_settings)
            if code in (result.quotes or {}):
                src = ",".join(result.sources_used) or "unknown"
                return True, f"quote ok (sources={src})"
            err = (result.errors or {}).get(code) or "no quote"
            return False, str(err)[:120]
        except Exception as exc:
            return False, str(exc)[:120]

    if source == "akshare":
        try:
            import akshare as ak  # type: ignore
        except ImportError:
            return False, "akshare 未安装"
        try:
            df = ak.stock_zh_a_spot_em()
            if df is not None and len(df) > 0:
                return True, f"akshare rows={len(df)}"
            return False, "akshare 空表"
        except Exception as exc:
            return False, str(exc)[:120]

    if source == "xueqiu":
        from agent_reach.config import Config
        from agent_reach.doctor import check_all

        config = Config()
        channels = check_all(config)
        row = channels.get("xueqiu") or {}
        status = row.get("status")
        if status == "ok":
            return True, str(row.get("message") or "xueqiu channel ok")[:120]
        return False, str(row.get("message") or status or "xueqiu check failed")[:120]

    return False, f"unknown source {source}"


def check_quote_chain(*, settings: dict[str, Any]) -> list[SelfCheckResult]:
    from agent_reach.daily_run.quote_fetch import fetch_quotes_map

    out: list[SelfCheckResult] = []
    sources = _configured_quote_sources(settings)
    code = "600519"
    try:
        chain = fetch_quotes_map([code], settings=settings)
        chain_ok = code in (chain.quotes or {})
        used = ",".join(chain.sources_used) or "none"
        if chain_ok:
            detail = f"configured chain ok (sources_used={used})"
        else:
            err = (chain.errors or {}).get(code) or "no quote"
            detail = f"chain miss ({err}) sources_tried={used}"[:160]
        out.append(
            SelfCheckResult(
                "quote:chain",
                chain_ok,
                detail,
                severity="info" if chain_ok else "warn",
            )
        )
    except Exception as exc:
        out.append(
            SelfCheckResult(
                "quote:chain",
                False,
                str(exc)[:160],
                severity="warn",
            )
        )

    for src in sources:
        ok, detail = _probe_quote_source(src, settings=settings)
        out.append(
            SelfCheckResult(
                f"quote:{src}",
                ok,
                detail,
                severity="info" if ok else "warn",
            )
        )
    return out


def check_job_health_streak(*, settings: dict[str, Any]) -> list[SelfCheckResult]:
    job_health = load_job_health()
    jobs = (job_health or {}).get("jobs") or {}
    results: list[SelfCheckResult] = []
    for job in PRECHECK_HEALTH_JOBS:
        entry = jobs.get(job) or {}
        streak = int(entry.get("consecutive_failures") or 0)
        ok, detail = assess_job_health_entry(job, settings=settings, jobs=jobs)
        if streak >= 2:
            ok = False
            detail = f"{detail}；连续失败 {streak} 次"
        severity = "fail" if not ok and streak >= 2 else ("warn" if not ok else "info")
        results.append(SelfCheckResult(f"job_health:{job}", ok, detail, severity=severity))
    return results


def build_selfcheck_payload(
    results: list[SelfCheckResult],
    *,
    as_of: Optional[str] = None,
    exit_code: int = 0,
) -> dict[str, Any]:
    return {
        "schema_version": TRADING_DAY_SELFCHECK_SCHEMA_VERSION,
        "as_of": (as_of or today_shanghai().isoformat())[:10],
        "generated_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "exit_code": exit_code,
        "overall_ok": exit_code == 0,
        "checks": [r.to_dict() for r in results],
    }


def write_selfcheck_status(payload: dict[str, Any], *, path: Optional[Path] = None) -> Path:
    target = path or selfcheck_status_path(str(payload.get("as_of") or ""))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def run_trading_day_selfcheck(
    *,
    settings: Optional[dict[str, Any]] = None,
    skip_non_trading: bool = True,
    portfolio: Optional[dict[str, Any]] = None,
    crontab_text: Optional[str] = None,
    write_status: Optional[bool] = None,
) -> tuple[list[SelfCheckResult], dict[str, Any], int]:
    settings = settings or load_settings()
    cfg = _selfcheck_cfg(settings)
    today = today_shanghai()
    trading, reason = is_trading_day(today, settings=settings)

    results: list[SelfCheckResult] = [
        SelfCheckResult(
            "calendar",
            True,
            f"{today.isoformat()} {'交易日' if trading else '非交易日'} ({reason})",
            severity="info",
        )
    ]

    if not cfg["enabled"]:
        results.append(
            SelfCheckResult(
                "selfcheck",
                True,
                "已跳过 (ops.trading_day_selfcheck.enabled=false)",
                severity="info",
            )
        )
        payload = build_selfcheck_payload(results, as_of=today.isoformat(), exit_code=0)
        if write_status is not False and cfg["write_status"]:
            write_selfcheck_status(payload)
        return results, payload, 0

    if skip_non_trading and not trading:
        results.append(
            SelfCheckResult(
                "selfcheck",
                True,
                "非交易日跳过其余自检",
                severity="info",
            )
        )
        payload = build_selfcheck_payload(results, as_of=today.isoformat(), exit_code=0)
        if write_status is not False and cfg["write_status"]:
            write_selfcheck_status(payload)
        return results, payload, 0

    results.append(check_cron_entries(settings, crontab_text=crontab_text))
    results.append(
        check_trade_session_date(settings=settings, portfolio=portfolio, today=today)
    )
    results.extend(check_quote_chain(settings=settings))
    results.extend(check_job_health_streak(settings=settings))

    failed = [r for r in results if not r.ok and r.severity == "fail"]
    exit_code = 1 if failed else 0
    payload = build_selfcheck_payload(results, as_of=today.isoformat(), exit_code=exit_code)

    do_write = cfg["write_status"] if write_status is None else write_status
    status_path: Optional[Path] = None
    if do_write:
        status_path = write_selfcheck_status(payload)
    payload["status_path"] = str(status_path) if status_path else None
    return results, payload, exit_code


def format_selfcheck_summary(results: list[SelfCheckResult], *, exit_code: int) -> str:
    lines = ["=== ops-trading-day-selfcheck (08:15) ==="]
    for r in results:
        if r.ok:
            mark = "OK" if r.severity == "fail" else r.severity.upper()
        else:
            mark = "FAIL" if r.severity == "fail" else r.severity.upper()
        lines.append(f"[{mark}] {r.name}: {r.detail}")
    verdict = "PASS" if exit_code == 0 else "FAIL"
    lines.append(f"--- {verdict} (exit {exit_code}) ---")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Trading-day 08:15 read-only selfcheck")
    parser.add_argument("--json", action="store_true", help="Print JSON payload to stdout")
    parser.add_argument(
        "--force-non-trading",
        action="store_true",
        help="Run checks even on non-trading days",
    )
    parser.add_argument("--no-write", action="store_true", help="Do not write status JSON file")
    args = parser.parse_args(argv)

    if os.environ.get("OPS_SELFCHECK_SKIP_QUOTES", "").strip() in ("1", "true", "yes"):
        # Test hook: skip live quote probes
        pass

    results, payload, exit_code = run_trading_day_selfcheck(
        skip_non_trading=not args.force_non_trading,
        write_status=not args.no_write,
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_selfcheck_summary(results, exit_code=exit_code))
        if payload.get("status_path"):
            print(f"status: {payload['status_path']}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())