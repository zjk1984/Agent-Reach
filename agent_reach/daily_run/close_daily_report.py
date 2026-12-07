# -*- coding: utf-8
"""Persist 11-field trading-day close daily report (TASK-05 format) after successful close."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.trade_calendar import today_shanghai

CLOSE_DAILY_REPORT_SCHEMA_VERSION = 1

_MISSING_PREFIX = "缺"


def _missing(reason: str) -> str:
    return f"{_MISSING_PREFIX}：{reason}"


def default_reports_dir() -> Path:
    return Path.home() / ".agent-reach" / "daily_run" / "reports"


def close_daily_report_path(session_date: str, *, base_dir: Optional[Path] = None) -> Path:
    day = str(session_date)[:10]
    root = base_dir or default_reports_dir()
    return root / f"close-daily-{day}.md"


def close_daily_json_path(session_date: str, *, base_dir: Optional[Path] = None) -> Path:
    day = str(session_date)[:10]
    root = base_dir or default_reports_dir()
    return root / f"close-daily-{day}.json"


def _close_daily_cfg(settings: Optional[dict[str, Any]]) -> dict[str, Any]:
    raw = ((settings or {}).get("ops") or {}).get("close_daily_report") or {}
    mirror = raw.get("mirror_dir") or raw.get("project_mirror_dir")
    return {
        "enabled": raw.get("enabled", True) is not False,
        "inception_date": str(raw.get("inception_date") or raw.get("paper_start_date") or "").strip(),
        "mirror_dir": str(mirror).strip() if mirror else "",
    }


def resolve_inception_date(
    *,
    settings: Optional[dict[str, Any]] = None,
    history_path: Optional[Path] = None,
) -> tuple[Optional[date], str]:
    """Paper NAV inception for cumulative excess (config first, then oldest pnl history row)."""
    cfg = _close_daily_cfg(settings)
    if cfg["inception_date"]:
        try:
            return date.fromisoformat(cfg["inception_date"][:10]), "ops.close_daily_report.inception_date"
        except ValueError:
            return None, "invalid inception_date in settings"

    from agent_reach.daily_run.daily_pnl_history import default_pnl_history_path, load_daily_pnl_history

    rows = load_daily_pnl_history(path=history_path or default_pnl_history_path())
    dated = [r for r in rows if r.date and r.end_total is not None]
    if not dated:
        return None, "pnl_history empty"
    dated.sort(key=lambda r: r.date)
    try:
        return date.fromisoformat(dated[0].date[:10]), "pnl_history earliest end_total"
    except ValueError:
        return None, "pnl_history date parse error"


def _benchmark_index_day(
    session_day: date,
    *,
    settings: Optional[dict[str, Any]] = None,
) -> tuple[Optional[float], Optional[str], str]:
    from agent_reach.daily_run.weekly_card_metrics import (
        _DEFAULT_BENCHMARK_KEY,
        _DEFAULT_BENCHMARK_NAME,
        _index_info_on_day,
    )

    cfg = (settings or {}).get("weekly_report") or {}
    index_key = str(cfg.get("benchmark_index_key") or _DEFAULT_BENCHMARK_KEY)
    index_name = str(cfg.get("benchmark_index_name") or _DEFAULT_BENCHMARK_NAME)
    info = _index_info_on_day(session_day, index_key)
    if not info:
        return None, index_name, _missing(f"market_review 无 {index_key} ({session_day.isoformat()})")
    change = info.get("change_pct")
    if change is None:
        return None, index_name, _missing(f"指数快照无 change_pct ({index_key})")
    try:
        return float(change), index_name, ""
    except (TypeError, ValueError):
        return None, index_name, _missing("指数 change_pct 不可解析")


def _summarize_trades(summary: dict[str, Any], *, session_date: str) -> str:
    day = session_date[:10]
    rows: list[dict[str, Any]] = []
    for key in ("intraday_trades", "trades"):
        for tr in summary.get(key) or []:
            if not isinstance(tr, dict):
                continue
            td = str(tr.get("date") or tr.get("trade_date") or tr.get("session_date") or "")[:10]
            if td and td != day:
                continue
            rows.append(tr)

    if not rows:
        pc = str(summary.get("position_change") or "").strip()
        if pc and pc != "无调仓":
            return f"0 笔（备注：{pc}）"
        return "0 笔；无成交"

    buys = sum(1 for t in rows if str(t.get("side") or t.get("action") or "").lower() in ("buy", "买入", "b"))
    sells = sum(1 for t in rows if str(t.get("side") or t.get("action") or "").lower() in ("sell", "卖出", "s"))
    other = len(rows) - buys - sells
    parts = [f"{len(rows)} 笔"]
    direction: list[str] = []
    if buys:
        direction.append(f"买 {buys}")
    if sells:
        direction.append(f"卖 {sells}")
    if other:
        direction.append(f"其他 {other}")
    parts.append("；".join(direction) if direction else "方向未标注")
    parts.append("来源：close manifest / ledger")
    return "，".join(parts)


def _daily_pnl_block(summary: dict[str, Any]) -> str:
    lines: list[str] = []
    if summary.get("realized_pnl") is not None:
        lines.append(f"- 当日已实现：¥{float(summary['realized_pnl']):+,.2f}")
    else:
        lines.append(f"- 当日已实现：{_missing('无 ledger 当日成交')}")
    stock_pnl = summary.get("stock_pnl")
    if stock_pnl is None:
        stock_pnl = summary.get("day_mv_change")
    if stock_pnl is not None:
        lines.append(f"- 持仓浮盈变动：¥{float(stock_pnl):+,.2f}")
    else:
        lines.append(f"- 持仓浮盈变动：{_missing('缺少开盘/收盘市值')}")
    return "\n".join(lines)


def _cumulative_realized_block(
    summary: dict[str, Any],
    *,
    settings: Optional[dict[str, Any]] = None,
) -> str:
    from agent_reach.daily_run.harness_finance import analyze_ledger_portfolio_pnl_dual_read

    dual = analyze_ledger_portfolio_pnl_dual_read(summary, settings=settings)
    dual_dict = dual.to_dict()
    if dual_dict.get("material"):
        return f"缺/不可信：ledger（{'; '.join(dual_dict.get('flags') or ['material mismatch'])[:200]}）"
    if dual_dict.get("flags") and not dual_dict.get("within_tolerance", True):
        return f"缺/不可信：ledger（{'; '.join(dual_dict['flags'])[:200]}）"

    val = summary.get("cumulative_realized_pnl")
    if val is None:
        return _missing("close_portfolio_summary 无 cumulative_realized_pnl")
    return f"¥{float(val):+,.2f}（来源：FIFO · close_portfolio_summary / 系统轨）"


def _portfolio_total_cash(summary: dict[str, Any], portfolio: Optional[dict[str, Any]]) -> str:
    total = summary.get("end_total")
    cash = summary.get("cash")
    if portfolio:
        total = total if total is not None else portfolio.get("total")
        cash = cash if cash is not None else portfolio.get("cash")
    parts: list[str] = []
    if total is not None:
        parts.append(f"total ¥{float(total):,.2f}")
    else:
        parts.append(f"total {_missing('portfolio 无 total')}")
    if cash is not None:
        parts.append(f"cash ¥{float(cash):,.2f}")
    else:
        parts.append(f"cash {_missing('portfolio 无 cash')}")
    return "；".join(parts)


def _daily_excess_block(
    summary: dict[str, Any],
    bench_pct: Optional[float],
    bench_name: str,
) -> str:
    port_pct = summary.get("daily_pnl_pct")
    if port_pct is None:
        return _missing("无组合当日收益率 daily_pnl_pct")
    if bench_pct is None:
        return _missing(f"无基准当日涨幅（{bench_name}）")
    excess = round(float(port_pct) - float(bench_pct), 2)
    sign = "+" if excess >= 0 else ""
    return f"{sign}{excess:.2f} pp（组合 {float(port_pct):+.2f}% − {bench_name} {float(bench_pct):+.2f}%）"


def _cumulative_excess_block(
    session_day: date,
    *,
    end_total: Optional[float],
    settings: Optional[dict[str, Any]] = None,
) -> str:
    inception, inception_src = resolve_inception_date(settings=settings)
    if inception is None:
        return _missing(f"无纸面起算日（{inception_src}）")
    if end_total is None:
        return _missing("无当日 end_total")

    from agent_reach.daily_run.weekly_card_metrics import fetch_benchmark_period_return
    from agent_reach.daily_run.weekly_signals import portfolio_return_between

    port_cum = portfolio_return_between(
        inception,
        session_day,
        settings=settings,
        end_total_hint=float(end_total),
    )
    bench = fetch_benchmark_period_return(inception, session_day, settings=settings)
    bench_pct = bench.get("return_pct") if bench.get("ok") else None
    if port_cum is None:
        return _missing(f"无法计算组合累计收益（起算 {inception.isoformat()} · {inception_src}）")
    if bench_pct is None:
        err = bench.get("error") or "benchmark"
        return _missing(f"无基准累计涨幅（{err}）")
    excess = round(float(port_cum) - float(bench_pct), 2)
    sign = "+" if excess >= 0 else ""
    return (
        f"{sign}{excess:.2f} pp（组合累计 {float(port_cum):+.2f}% − "
        f"{bench.get('name') or '沪深300'} {float(bench_pct):+.2f}%；"
        f"起算 {inception.isoformat()} · {inception_src}）"
    )


def _current_drawdown_block(
    *,
    settings: Optional[dict[str, Any]] = None,
    include_today: Optional[float] = None,
    session_date: Optional[str] = None,
) -> str:
    from agent_reach.daily_run.daily_pnl_history import default_pnl_history_path, load_daily_pnl_history
    from agent_reach.daily_run.weekly_card_metrics import _daily_close_totals

    rows = load_daily_pnl_history(path=default_pnl_history_path())
    daily_totals = [{"date": r.date, "total": r.end_total} for r in rows if r.end_total is not None]
    day = (session_date or "")[:10]
    if include_today is not None and day:
        replaced = False
        for row in daily_totals:
            if str(row.get("date") or "")[:10] == day:
                row["total"] = include_today
                replaced = True
                break
        if not replaced:
            daily_totals.append({"date": day, "total": include_today})

    closes = _daily_close_totals(daily_totals)
    if len(closes) < 1:
        return _missing("pnl_history 无净值序列")

    peak = closes[0][1]
    for _, px in closes:
        if px > peak:
            peak = px
    current = closes[-1][1]
    if peak <= 0:
        return _missing("峰值净值 ≤ 0")
    dd = round((peak - current) / peak * 100.0, 2)
    if dd <= 0:
        return f"{dd:.2f}%（净值 {current:,.2f} 处于或创历史新高 {peak:,.2f} · 市值法）"
    return f"-{dd:.2f}%（自高点 {peak:,.2f} 至当前 {current:,.2f} · 市值法 total）"


def _holdings_count_block(summary: dict[str, Any]) -> str:
    n = summary.get("holdings_count")
    if n is None:
        return _missing("无 holdings_count")
    wl = summary.get("watchlist_count")
    base = f"{int(n)} 只（仅持仓，不含观察池"
    if wl is not None:
        base += f"；观察池 {int(wl)} 只"
    base += "）"
    return base


def _anomalies_block(
    *,
    audit: Optional[Any] = None,
    harness_errors: Optional[list[str]] = None,
    extra_notes: Optional[list[str]] = None,
) -> str:
    items: list[str] = []
    if audit is not None:
        if not getattr(audit, "passed", True):
            for issue in getattr(audit, "issues", None) or []:
                items.append(f"数据审计：{issue}")
        for w in getattr(audit, "warnings", None) or []:
            items.append(f"审计警告：{w}")
    for err in harness_errors or []:
        items.append(f"harness：{err[:160]}")
    for note in extra_notes or []:
        text = str(note).strip()
        if text:
            items.append(text)
    if not items:
        return "无"
    return "；".join(items)


@dataclass
class CloseDailyReportPayload:
    schema_version: int = CLOSE_DAILY_REPORT_SCHEMA_VERSION
    session_date: str = ""
    title: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    track: str = "系统轨"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "session_date": self.session_date,
            "title": self.title,
            "track": self.track,
            "fields": dict(self.fields),
        }


def build_close_daily_report(
    *,
    portfolio_summary: dict[str, Any],
    settings: Optional[dict[str, Any]] = None,
    portfolio: Optional[dict[str, Any]] = None,
    market_review: Optional[dict[str, Any]] = None,
    audit: Optional[Any] = None,
    harness_errors: Optional[list[str]] = None,
    anomaly_notes: Optional[list[str]] = None,
) -> CloseDailyReportPayload:
    session_date = str(portfolio_summary.get("as_of") or today_shanghai().isoformat())[:10]
    try:
        session_day = date.fromisoformat(session_date)
    except ValueError:
        session_day = today_shanghai()
        session_date = session_day.isoformat()

    bench_pct, bench_name, bench_missing = _benchmark_index_day(session_day, settings=settings)
    if market_review and bench_pct is None:
        indices = market_review.get("indices") or {}
        for key in ("sh000300", "000300"):
            info = indices.get(key)
            if isinstance(info, dict) and info.get("change_pct") is not None:
                bench_pct = float(info["change_pct"])
                bench_name = str(info.get("name") or "沪深300")
                bench_missing = ""
                break

    bench_daily_line = (
        f"{float(bench_pct):+.2f}%（{bench_name}）"
        if bench_pct is not None
        else bench_missing or _missing("无沪深300当日涨幅")
    )

    fields = {
        "date": session_date,
        "trades": _summarize_trades(portfolio_summary, session_date=session_date),
        "daily_pnl": _daily_pnl_block(portfolio_summary),
        "cumulative_realized": _cumulative_realized_block(portfolio_summary, settings=settings),
        "portfolio_total_cash": _portfolio_total_cash(portfolio_summary, portfolio),
        "benchmark_daily": bench_daily_line,
        "daily_excess": _daily_excess_block(
            portfolio_summary, bench_pct, bench_name or "沪深300"
        ),
        "cumulative_excess": _cumulative_excess_block(
            session_day,
            end_total=portfolio_summary.get("end_total"),
            settings=settings,
        ),
        "current_drawdown": _current_drawdown_block(
            settings=settings,
            include_today=portfolio_summary.get("end_total"),
            session_date=session_date,
        ),
        "holdings_count": _holdings_count_block(portfolio_summary),
        "anomalies": _anomalies_block(
            audit=audit,
            harness_errors=harness_errors,
            extra_notes=anomaly_notes,
        ),
    }

    title = f"收盘日报 · {session_date}（北京时间）"
    return CloseDailyReportPayload(session_date=session_date, title=title, fields=fields)


def render_close_daily_report_markdown(payload: CloseDailyReportPayload | dict[str, Any]) -> str:
    data = payload.to_dict() if isinstance(payload, CloseDailyReportPayload) else payload
    title = str(data.get("title") or "")
    fields = data.get("fields") or {}
    lines = [
        f"# {title}",
        "",
        f"**轨道：** {data.get('track') or '系统轨'}",
        "",
        "| # | 字段 | 内容 |",
        "|---|------|------|",
        f"| 1 | 日期 | {fields.get('date', '')} |",
        f"| 2 | 当日成交 | {fields.get('trades', '')} |",
        f"| 3 | 当日盈亏 | {fields.get('daily_pnl', '').replace(chr(10), '<br>')} |",
        f"| 4 | 累计已实现 | {fields.get('cumulative_realized', '')} |",
        f"| 5 | 组合总值与现金 | {fields.get('portfolio_total_cash', '')} |",
        f"| 6 | 当日基准涨幅 | {fields.get('benchmark_daily', '')} |",
        f"| 7 | 当日超额 | {fields.get('daily_excess', '')} |",
        f"| 8 | 累计超额 | {fields.get('cumulative_excess', '')} |",
        f"| 9 | 当前回撤 | {fields.get('current_drawdown', '')} |",
        f"| 10 | 持仓只数 | {fields.get('holdings_count', '')} |",
        f"| 11 | 异常事项 | {fields.get('anomalies', '')} |",
        "",
        "_自动生成 · close job 成功链路 · 禁止估算字段_",
        "",
    ]
    return "\n".join(lines)


def persist_close_daily_report(
    *,
    portfolio_summary: dict[str, Any],
    settings: Optional[dict[str, Any]] = None,
    portfolio: Optional[dict[str, Any]] = None,
    market_review: Optional[dict[str, Any]] = None,
    audit: Optional[Any] = None,
    harness_errors: Optional[list[str]] = None,
    anomaly_notes: Optional[list[str]] = None,
    base_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Write markdown (+ JSON fields) under ~/.agent-reach/daily_run/reports/."""
    cfg = _close_daily_cfg(settings)
    if not cfg["enabled"]:
        return {"skipped": True, "reason": "ops.close_daily_report.enabled=false"}

    payload = build_close_daily_report(
        portfolio_summary=portfolio_summary,
        settings=settings,
        portfolio=portfolio,
        market_review=market_review,
        audit=audit,
        harness_errors=harness_errors,
        anomaly_notes=anomaly_notes,
    )
    md = render_close_daily_report_markdown(payload)
    session_date = payload.session_date
    report_dir = base_dir or default_reports_dir()
    report_dir.mkdir(parents=True, exist_ok=True)
    md_path = close_daily_report_path(session_date, base_dir=report_dir)
    json_path = close_daily_json_path(session_date, base_dir=report_dir)
    md_path.write_text(md, encoding="utf-8")
    json_path.write_text(
        json.dumps(payload.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    mirror_paths: list[str] = []
    mirror_dir = cfg["mirror_dir"]
    if mirror_dir:
        mirror_root = Path(mirror_dir).expanduser()
        try:
            mirror_root.mkdir(parents=True, exist_ok=True)
            m_md = close_daily_report_path(session_date, base_dir=mirror_root)
            m_json = close_daily_json_path(session_date, base_dir=mirror_root)
            m_md.write_text(md, encoding="utf-8")
            m_json.write_text(json_path.read_text(encoding="utf-8"), encoding="utf-8")
            mirror_paths = [str(m_md), str(m_json)]
        except OSError:
            pass

    return {
        "ok": True,
        "markdown_path": str(md_path),
        "json_path": str(json_path),
        "mirror_paths": mirror_paths,
        "payload": payload.to_dict(),
    }