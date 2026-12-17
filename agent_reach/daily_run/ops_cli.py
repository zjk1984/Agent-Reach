# -*- coding: utf-8
"""Daily-run ops CLI — quant PM digest + project progress."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Optional

from agent_reach.daily_run.dev_project_progress import (
    dev_project_progress_feishu_card,
    dev_project_progress_feishu_enabled,
    load_dev_project_progress_markdown,
    resolve_dev_project_progress_path,
)
from agent_reach.daily_run.project_progress import (
    load_and_build_project_progress,
    project_progress_feishu_card,
    project_progress_feishu_enabled,
    render_project_progress_markdown,
)
from agent_reach.daily_run.quant_digest import (
    load_and_build_quant_digest,
    quant_digest_feishu_card,
    render_quant_digest_markdown,
)
from agent_reach.daily_run.settings import load_settings


def add_ops_subparser(p_daily_sub: argparse._SubParsersAction) -> None:
    p_ops = p_daily_sub.add_parser("ops", help="Quant PM ops reports (digest, progress, health)")
    p_ops_sub = p_ops.add_subparsers(dest="ops_action", required=True)

    p_progress = p_ops_sub.add_parser(
        "project-progress",
        help="Daily 20:00 CST project progress (NAV, job_health, git HEAD) for Feishu",
    )
    p_progress.add_argument(
        "-o",
        "--output",
        default="",
        help="Write markdown to file (default: stdout only)",
    )
    p_progress.add_argument("--json", action="store_true", help="Print payload JSON instead of markdown")
    p_progress.add_argument(
        "--dry-run",
        action="store_true",
        help="Print Feishu card body (markdown) only; do not send",
    )
    p_progress.add_argument(
        "--push",
        action="store_true",
        help="Push single Feishu summary card (requires ops.project_progress_feishu.enabled)",
    )

    p_dev = p_ops_sub.add_parser(
        "dev-project-progress",
        help="Daily 20:00 CST dev/coordinator progress (merged PRs, queue, blockers) for Feishu",
    )
    p_dev.add_argument(
        "--file",
        default="",
        help="Markdown report path (default: ~/.agent-reach/daily_run/reports/dev-project-progress.md)",
    )
    p_dev.add_argument(
        "--dry-run",
        action="store_true",
        help="Print Feishu card body (markdown) only; do not send",
    )
    p_dev.add_argument(
        "--push",
        action="store_true",
        help="Push single Feishu card (requires ops.dev_project_progress_feishu.enabled)",
    )

    p_digest = p_ops_sub.add_parser(
        "quant-digest",
        help="Weekly performance digest (PnL, trades, job health, playbook delta)",
    )
    p_digest.add_argument(
        "--as-of",
        default="",
        help="ISO date for week anchor (default: today Shanghai)",
    )
    p_digest.add_argument(
        "-o",
        "--output",
        default="",
        help="Write markdown to file (default: stdout only)",
    )
    p_digest.add_argument("--json", action="store_true", help="Print payload JSON instead of markdown")
    p_digest.add_argument(
        "--push",
        action="store_true",
        help="Push single Feishu summary card (not full weekly close cards)",
    )

    p_recon = p_ops_sub.add_parser(
        "ledger-reconcile",
        help="Read-only ledger ↔ portfolio reconcile (default dry-run)",
    )
    p_recon.add_argument(
        "--as-of",
        default="",
        help="Reconcile as-of date (ISO, default: today Shanghai)",
    )
    p_recon.add_argument(
        "--ledger",
        default="",
        help="trade_ledger.jsonl path (default: ~/.agent-reach/daily_run/)",
    )
    p_recon.add_argument(
        "--portfolio",
        default="",
        help="portfolio.json path (default: ~/.agent-reach/daily_run/)",
    )
    p_recon.add_argument(
        "--focus",
        default="002583,000725",
        help="Comma-separated codes for cost/mark section (default: 002583,000725)",
    )
    p_recon.add_argument(
        "--mark-dates",
        default="2026-10-22,2026-10-23",
        help="Comma-separated dates for cost/mark probes",
    )
    p_recon.add_argument("--json", action="store_true", help="Print JSON payload instead of markdown")
    p_recon.add_argument(
        "--apply",
        action="store_true",
        help="Rewrite portfolio to seed+ledger FIFO (creates .bak); default is read-only",
    )
    p_recon.add_argument(
        "--push",
        action="store_true",
        help="Feishu card when material mismatch (uses existing Feishu config; skipped if ok)",
    )

    p_integrity = p_ops_sub.add_parser(
        "ledger-integrity",
        help="Read-only trade_ledger.jsonl anomaly scan (never mutates source)",
    )
    p_integrity.add_argument(
        "--ledger",
        default="",
        help="trade_ledger.jsonl path (default: ~/.agent-reach/daily_run/)",
    )
    p_integrity.add_argument("-o", "--output", default="", help="Write JSON or .md report to path")
    p_integrity.add_argument("--json", action="store_true", help="Print JSON to stdout")
    p_integrity.add_argument(
        "--markdown",
        action="store_true",
        help="With -o, write markdown; stdout stays JSON unless --markdown alone",
    )

    p_backup = p_ops_sub.add_parser(
        "weekly-backup",
        help="Weekly SQLite + portfolio snapshot backup with sha256 manifest (AR-44)",
    )
    p_backup.add_argument(
        "-o",
        "--output-dir",
        default="",
        help="Backup directory (default: ~/.agent-reach/daily_run/backups/weekly/YYYY-MM-DD)",
    )
    p_backup.add_argument("--as-of", default="", help="ISO date for folder name (default: today Shanghai)")
    p_backup.add_argument("--dry-run", action="store_true", help="Checksum sources only; do not copy files")
    p_backup.add_argument("--json", action="store_true", help="Print JSON result")
    p_backup.add_argument(
        "--force",
        action="store_true",
        help="Run even when ops.weekly_backup.enabled is false",
    )


def cmd_ops(args: argparse.Namespace) -> None:
    action = args.ops_action
    settings = load_settings()

    if action == "project-progress":
        payload = load_and_build_project_progress(settings=settings)

        if args.dry_run:
            _title, body, _tpl = project_progress_feishu_card(payload)
            if args.json:
                print(json.dumps(payload.to_dict(), ensure_ascii=False, indent=2))
            else:
                print(body)
            return

        if args.json:
            print(json.dumps(payload.to_dict(), ensure_ascii=False, indent=2))
        else:
            md = render_project_progress_markdown(payload)
            out_path = Path(args.output).expanduser() if args.output else None
            if out_path:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(md, encoding="utf-8")
                print(f"✅ progress written: {out_path}", file=sys.stderr)
            else:
                print(md)

        if args.push:
            if not project_progress_feishu_enabled(settings):
                print(
                    "⏭ project-progress Feishu skipped: ops.project_progress_feishu.enabled is false",
                    file=sys.stderr,
                )
                return
            from agent_reach.config import Config
            from agent_reach.integrations.feishu import FeishuError, feishu_mode, send_card

            if feishu_mode(Config()) is None:
                print("❌ Feishu push failed: not configured", file=sys.stderr)
                sys.exit(1)

            title, body, tpl = project_progress_feishu_card(payload)
            try:
                send_card(Config(), title, body, template=tpl)
                print("✅ Feishu project-progress card sent", file=sys.stderr)
            except FeishuError as exc:
                print(f"❌ Feishu push failed: {exc}", file=sys.stderr)
                sys.exit(1)
        return

    if action == "dev-project-progress":
        path = resolve_dev_project_progress_path(args.file or None)
        try:
            md = load_dev_project_progress_markdown(path)
        except (FileNotFoundError, ValueError) as exc:
            print(f"❌ dev-project-progress: {exc}", file=sys.stderr)
            sys.exit(1)

        title, body, tpl = dev_project_progress_feishu_card(md)

        if args.dry_run:
            print(body)
            return

        if not args.push:
            print(md)
            return

        if not dev_project_progress_feishu_enabled(settings):
            print(
                "⏭ dev-project-progress Feishu skipped: "
                "ops.dev_project_progress_feishu.enabled is false",
                file=sys.stderr,
            )
            return

        from agent_reach.config import Config
        from agent_reach.integrations.feishu import FeishuError, feishu_mode, send_card

        if feishu_mode(Config()) is None:
            print("❌ Feishu push failed: not configured", file=sys.stderr)
            sys.exit(1)

        try:
            send_card(Config(), title, body, template=tpl)
            print(f"✅ Feishu dev-project-progress card sent ({path})", file=sys.stderr)
        except FeishuError as exc:
            print(f"❌ Feishu push failed: {exc}", file=sys.stderr)
            sys.exit(1)
        return

    if action == "quant-digest":
        as_of: Optional[date] = date.fromisoformat(args.as_of) if args.as_of else None
        payload = load_and_build_quant_digest(as_of=as_of, settings=settings)

        if args.json:
            print(json.dumps(payload.to_dict(), ensure_ascii=False, indent=2))
        else:
            md = render_quant_digest_markdown(payload)
            out_path = Path(args.output).expanduser() if args.output else None
            if out_path:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(md, encoding="utf-8")
                print(f"✅ digest written: {out_path}")
            else:
                print(md)

        if args.push:
            from agent_reach.config import Config
            from agent_reach.integrations.feishu import FeishuError, send_card

            title, body, tpl = quant_digest_feishu_card(payload)
            try:
                send_card(Config(), title, body, template=tpl)
                print("✅ Feishu digest card sent", file=sys.stderr)
            except FeishuError as exc:
                print(f"❌ Feishu push failed: {exc}", file=sys.stderr)
                sys.exit(1)
        return

    if action == "weekly-backup":
        from agent_reach.daily_run.ops_sqlite_backup import run_weekly_backup

        as_of: Optional[date] = date.fromisoformat(args.as_of) if args.as_of else None
        out_dir = Path(args.output_dir).expanduser() if args.output_dir else None
        eff_settings = dict(settings)
        if args.force:
            eff_settings = dict(eff_settings)
            eff_ops = dict(eff_settings.get("ops") or {})
            eff_wb = dict(eff_ops.get("weekly_backup") or {})
            eff_wb["enabled"] = True
            eff_ops["weekly_backup"] = eff_wb
            eff_settings["ops"] = eff_ops

        result = run_weekly_backup(
            settings=eff_settings,
            backup_dir=out_dir,
            dry_run=args.dry_run,
            as_of=as_of,
        )
        if args.json:
            print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        else:
            lines = [
                f"weekly-backup ok={result.ok} skipped={result.skipped}",
                f"dir: {result.backup_dir}",
            ]
            if result.manifest_path:
                lines.append(f"manifest: {result.manifest_path}")
            if result.skip_reason:
                lines.append(f"reason: {result.skip_reason}")
            for art in result.artifacts:
                flag = "MISSING" if art.missing else "ok"
                digest = art.sha256 or "-"
                lines.append(f"  [{flag}] {art.logical_name} sha256={digest[:12]}… bytes={art.bytes}")
            print("\n".join(lines))
        sys.exit(0 if result.ok or result.skipped else 1)
        return

    if action == "ledger-reconcile":
        from agent_reach.daily_run.ledger_reconcile import (
            apply_portfolio_ledger_align,
            render_ledger_reconcile_markdown,
            run_ledger_reconcile,
        )

        as_of: Optional[date] = date.fromisoformat(args.as_of) if args.as_of else None
        ledger_path = Path(args.ledger).expanduser() if args.ledger else None
        portfolio_path = Path(args.portfolio).expanduser() if args.portfolio else None
        focus = [c.strip() for c in str(args.focus).split(",") if c.strip()]
        mark_dates = [date.fromisoformat(d.strip()) for d in str(args.mark_dates).split(",") if d.strip()]
        if args.apply:
            applied = apply_portfolio_ledger_align(
                settings=settings,
                portfolio_path=portfolio_path,
                ledger_path=ledger_path,
                as_of=as_of,
            )
            if args.json:
                print(json.dumps(applied, ensure_ascii=False, indent=2))
            else:
                print(
                    f"✅ portfolio 已按 seed + ledger 回放对齐 → {applied.get('portfolio_path')}\n"
                    f"   备份: {applied.get('backup_path') or '—'}\n"
                    f"   seed: {applied.get('seed_source')} · 应用流水 {applied.get('ledger_entries_applied')} 条"
                )
                print(render_ledger_reconcile_markdown(applied["reconcile"]))
            sys.exit(0 if applied.get("ok") else 1)
        result = run_ledger_reconcile(
            as_of=as_of,
            settings=settings,
            ledger_path=ledger_path,
            portfolio_path=portfolio_path,
            focus_codes=focus,
            mark_dates=mark_dates,
            dry_run=True,
        )
        if args.json:
            print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(render_ledger_reconcile_markdown(result))

        if args.push and not result.ok:
            from agent_reach.config import Config
            from agent_reach.daily_run.ledger_reconcile import ledger_reconcile_feishu_card
            from agent_reach.integrations.feishu import FeishuError, feishu_mode, send_card

            material = not (result.ledger_pnl_dual or {}).get("within_tolerance", True) or not (
                result.weekly_realized.within_tolerance if result.weekly_realized else True
            )
            if material and feishu_mode(Config()) is not None:
                title, body, tpl = ledger_reconcile_feishu_card(result)
                try:
                    send_card(Config(), title, body, template=tpl)
                    print("✅ Feishu ledger-reconcile card sent", file=sys.stderr)
                except FeishuError as exc:
                    print(f"❌ Feishu push failed: {exc}", file=sys.stderr)
        sys.exit(0 if result.ok else 1)
        return

    if action == "ledger-integrity":
        from agent_reach.daily_run.ledger_integrity import (
            render_ledger_integrity_markdown,
            scan_trade_ledger_integrity,
            write_ledger_integrity_report,
        )

        ledger_path = Path(args.ledger).expanduser() if args.ledger else None
        report = scan_trade_ledger_integrity(ledger_path, settings=settings)
        out_path = Path(args.output).expanduser() if args.output else None
        if out_path:
            write_ledger_integrity_report(
                report,
                output_path=out_path,
                as_markdown=bool(args.markdown or str(out_path).endswith(".md")),
            )
            print(f"✅ integrity report: {out_path}", file=sys.stderr)
        if args.json or not out_path or not args.markdown:
            if args.markdown and not args.json and not out_path:
                print(render_ledger_integrity_markdown(report))
            elif args.json or not out_path:
                print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        elif args.markdown and out_path:
            pass
        sys.exit(0 if report.ok else 1)
        return

    print(f"Unknown ops action: {action}")
    sys.exit(1)
