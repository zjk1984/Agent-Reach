# -*- coding: utf-8
"""Trade ledger integrity scan + trade_id allocation (TASK-07 / AR-7)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional

from agent_reach.daily_run.portfolio_manager import (
    TradeAction,
    _actions_fingerprint,
    _normalize_code,
    default_ledger_path,
    dedupe_trade_ledger_entries,
    ledger_entry_fingerprint,
)
from agent_reach.daily_run.realized_pnl import load_ledger_entries

_TRADE_ID_NUM_RE = re.compile(r"^T(\d+)")


@dataclass
class LedgerAnomaly:
    kind: str
    severity: str
    line_no: int
    trade_id: Optional[str]
    detail: str
    related_lines: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "severity": self.severity,
            "line_no": self.line_no,
            "trade_id": self.trade_id,
            "detail": self.detail,
            "related_lines": list(self.related_lines),
        }


@dataclass
class LedgerIntegrityReport:
    ledger_path: str
    line_count: int
    entry_count: int
    parse_errors: int
    anomalies: list[LedgerAnomaly]
    duplicate_trade_id_groups: dict[str, list[int]]
    ok: bool

    @property
    def anomaly_count(self) -> int:
        return len(self.anomalies)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ledger_path": self.ledger_path,
            "line_count": self.line_count,
            "entry_count": self.entry_count,
            "parse_errors": self.parse_errors,
            "anomaly_count": self.anomaly_count,
            "anomalies": [a.to_dict() for a in self.anomalies],
            "duplicate_trade_id_groups": dict(self.duplicate_trade_id_groups),
            "ok": self.ok,
        }


@dataclass
class TradeLedgerAppendPlan:
    should_append: bool
    trade_id: Optional[str]
    skip_reason: Optional[str] = None


def _integrity_cfg(settings: Optional[dict[str, Any]]) -> dict[str, Any]:
    block = dict((settings or {}).get("ledger_integrity") or {})
    return {
        "trade_id_policy": str(block.get("trade_id_policy") or "suffix_symbol").strip().lower(),
        "block_duplicate_fingerprint": block.get("block_duplicate_fingerprint", True) is not False,
    }


def iter_ledger_lines(path: Path) -> Iterator[tuple[int, Optional[dict[str, Any]], Optional[str]]]:
    if not path.is_file():
        return
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        text = line.strip()
        if not text:
            continue
        try:
            yield line_no, json.loads(text), None
        except json.JSONDecodeError as exc:
            yield line_no, None, str(exc)


def _primary_action_code(entry: dict[str, Any]) -> str:
    for action in entry.get("actions") or []:
        code = _normalize_code(str(action.get("code") or ""))
        if code:
            return code
    return ""


def _fill_fingerprint(entry: dict[str, Any]) -> str:
    """Stable hash key for identical fills (ignores at / trade_id)."""
    parts: list[str] = []
    for action in entry.get("actions") or []:
        parts.append(
            "|".join(
                [
                    str(action.get("side") or ""),
                    _normalize_code(str(action.get("code") or "")),
                    str(int(action.get("shares") or 0)),
                    f"{float(action.get('price') or 0):.4f}",
                    f"{float(action.get('amount') or 0):.2f}",
                    f"{float(action.get('commission') or 0):.2f}",
                ]
            )
        )
    return "fill::" + "||".join(sorted(parts))


def max_numeric_trade_index(entries: list[dict[str, Any]]) -> int:
    best = 0
    for entry in entries:
        tid = str(entry.get("trade_id") or "")
        m = _TRADE_ID_NUM_RE.match(tid)
        if m:
            best = max(best, int(m.group(1)))
    return best


def allocate_global_trade_id(*, path: Optional[Path] = None, entries: Optional[list[dict[str, Any]]] = None) -> str:
    rows = entries if entries is not None else load_ledger_entries(path=path or default_ledger_path())
    return f"T{max_numeric_trade_index(rows) + 1}"


def _resolve_conflicting_trade_id(
    preferred: str,
    actions: list[TradeAction],
    *,
    used_ids: set[str],
    policy: str,
) -> str:
    if preferred and preferred not in used_ids:
        return preferred
    if not preferred:
        return preferred

    code = ""
    if actions:
        code = _normalize_code(str(actions[0].code))

    if policy == "reject":
        raise ValueError(f"trade_id {preferred} already present in ledger")

    if policy == "suffix_global":
        n = 2
        while True:
            cand = f"{preferred}#{n}"
            if cand not in used_ids:
                return cand
            n += 1

    # default: suffix_symbol then numeric
    if code:
        base = f"{preferred}@{code}"
        if base not in used_ids:
            return base
        n = 2
        while True:
            cand = f"{base}#{n}"
            if cand not in used_ids:
                return cand
            n += 1

    n = 2
    while True:
        cand = f"{preferred}#{n}"
        if cand not in used_ids:
            return cand
        n += 1


def prepare_trade_ledger_append(
    actions: list[TradeAction],
    *,
    trade_id: Optional[str],
    path: Optional[Path] = None,
    settings: Optional[dict[str, Any]] = None,
) -> TradeLedgerAppendPlan:
    """Decide whether to append and resolve a globally unique trade_id (read-only on ledger)."""
    if not actions:
        return TradeLedgerAppendPlan(should_append=False, trade_id=trade_id, skip_reason="no actions")

    p = path or default_ledger_path()
    cfg = _integrity_cfg(settings)
    prior = load_ledger_entries(path=p)
    used_ids = {str(e.get("trade_id") or "").strip() for e in prior if str(e.get("trade_id") or "").strip()}

    action_fp = _actions_fingerprint(actions)
    from agent_reach.daily_run.trade_calendar import today_shanghai

    today = today_shanghai().isoformat()
    for entry in prior:
        if str(entry.get("at") or "")[:10] != today:
            continue
        entry_actions_fp = "||".join(
            sorted(
                "|".join(
                    [
                        str(a.get("side") or ""),
                        _normalize_code(str(a.get("code") or "")),
                        str(int(a.get("shares") or 0)),
                        f"{float(a.get('price') or 0):.4f}",
                        f"{float(a.get('amount') or 0):.2f}",
                    ]
                )
                for a in entry.get("actions") or []
            )
        )
        if entry_actions_fp == action_fp:
            tid = str(entry.get("trade_id") or trade_id or "")
            return TradeLedgerAppendPlan(
                should_append=False,
                trade_id=tid or trade_id,
                skip_reason="duplicate fingerprint (idempotent)",
            )

    resolved = trade_id
    if trade_id and trade_id in used_ids:
        resolved = _resolve_conflicting_trade_id(
            trade_id,
            actions,
            used_ids=used_ids,
            policy=cfg["trade_id_policy"],
        )
    elif not trade_id:
        resolved = allocate_global_trade_id(path=p, entries=prior)

    if cfg["block_duplicate_fingerprint"]:
        fill_key = _fill_fingerprint({"actions": [a.to_dict() for a in actions]})
        for entry in prior:
            if _fill_fingerprint(entry) == fill_key:
                return TradeLedgerAppendPlan(
                    should_append=False,
                    trade_id=str(entry.get("trade_id") or resolved),
                    skip_reason="duplicate fill fingerprint",
                )

    return TradeLedgerAppendPlan(should_append=True, trade_id=resolved)


def _find_orphan_sells(entries: list[dict[str, Any]]) -> list[LedgerAnomaly]:
    from collections import deque

    from agent_reach.daily_run.realized_pnl import _apply_buy, _apply_sell, _lot_shares

    lots: dict[str, deque] = {}
    anomalies: list[LedgerAnomaly] = []
    for idx, entry in enumerate(entries):
        line_no = int(entry.get("_line_no") or idx + 1)
        day = str(entry.get("at") or "")[:10]
        for action in entry.get("actions") or []:
            side = action.get("side")
            code = _normalize_code(str(action.get("code") or ""))
            if side == "buy":
                _apply_buy(lots, action, buy_date=day)
            elif side == "sell" and code:
                avail = _lot_shares(lots.get(code) or deque())
                shares = int(action.get("shares") or 0)
                if shares > avail:
                    anomalies.append(
                        LedgerAnomaly(
                            kind="orphan_sell",
                            severity="review",
                            line_no=line_no,
                            trade_id=str(entry.get("trade_id") or "") or None,
                            detail=f"{code} sell {shares} shares with only {avail} in FIFO lots",
                        )
                    )
                _apply_sell(lots, action, sell_date=day, opening_costs={})
    return anomalies


def scan_trade_ledger_integrity(
    path: Optional[Path] = None,
    *,
    settings: Optional[dict[str, Any]] = None,
) -> LedgerIntegrityReport:
    p = path or default_ledger_path()
    anomalies: list[LedgerAnomaly] = []
    entries: list[dict[str, Any]] = []
    line_count = 0
    parse_errors = 0

    for line_no, row, err in iter_ledger_lines(p):
        line_count += 1
        if err or row is None:
            parse_errors += 1
            anomalies.append(
                LedgerAnomaly(
                    kind="invalid_json",
                    severity="blocking",
                    line_no=line_no,
                    trade_id=None,
                    detail=err or "empty object",
                )
            )
            continue
        tagged = dict(row)
        tagged["_line_no"] = line_no
        entries.append(tagged)

    by_trade_id: dict[str, list[int]] = {}
    by_ledger_fp: dict[str, list[int]] = {}
    by_fill_fp: dict[str, list[int]] = {}

    for entry in entries:
        line_no = int(entry["_line_no"])
        tid = str(entry.get("trade_id") or "").strip()
        if not tid:
            anomalies.append(
                LedgerAnomaly(
                    kind="missing_trade_id",
                    severity="review",
                    line_no=line_no,
                    trade_id=None,
                    detail="entry has actions but no trade_id",
                )
            )
        else:
            by_trade_id.setdefault(tid, []).append(line_no)

        lfp = ledger_entry_fingerprint(entry)
        by_ledger_fp.setdefault(lfp, []).append(line_no)
        ffp = _fill_fingerprint(entry)
        by_fill_fp.setdefault(ffp, []).append(line_no)

    duplicate_groups = {tid: lines for tid, lines in by_trade_id.items() if len(lines) > 1}

    for tid, lines in sorted(duplicate_groups.items()):
        line_entries = [e for e in entries if int(e["_line_no"]) in lines]
        fps = {ledger_entry_fingerprint(e) for e in line_entries}
        same_payload = len(fps) == 1
        anomalies.append(
            LedgerAnomaly(
                kind="duplicate_trade_id_same_fill" if same_payload else "duplicate_trade_id",
                severity="review" if same_payload else "blocking",
                line_no=lines[0],
                trade_id=tid,
                detail=(
                    f"trade_id appears {len(lines)}× on lines {lines}"
                    + (" (identical fill)" if same_payload else " (conflicting payloads)")
                ),
                related_lines=lines[1:],
            )
        )

    for fp, lines in by_ledger_fp.items():
        if len(lines) < 2:
            continue
        anomalies.append(
            LedgerAnomaly(
                kind="duplicate_ledger_fingerprint",
                severity="review",
                line_no=lines[0],
                trade_id=None,
                detail=f"same calendar-day action fingerprint on lines {lines}",
                related_lines=lines[1:],
            )
        )

    for fp, lines in by_fill_fp.items():
        if len(lines) < 2:
            continue
        # skip if already flagged as duplicate_trade_id_same_fill
        anomalies.append(
            LedgerAnomaly(
                kind="duplicate_fill_fingerprint",
                severity="blocking",
                line_no=lines[0],
                trade_id=None,
                detail=f"identical fill payload on lines {lines} (distinct at/trade_id)",
                related_lines=lines[1:],
            )
        )

    clean = [{k: v for k, v in e.items() if k != "_line_no"} for e in entries]
    deduped = dedupe_trade_ledger_entries(clean)
    if len(deduped) < len(clean):
        anomalies.append(
            LedgerAnomaly(
                kind="dedupe_shrink",
                severity="review",
                line_no=0,
                trade_id=None,
                detail=f"dedupe_trade_ledger_entries would drop {len(clean) - len(deduped)} rows",
            )
        )

    anomalies.extend(_find_orphan_sells(entries))

    blocking = [a for a in anomalies if a.severity == "blocking"]
    ok = not blocking and parse_errors == 0

    return LedgerIntegrityReport(
        ledger_path=str(p),
        line_count=line_count,
        entry_count=len(entries),
        parse_errors=parse_errors,
        anomalies=anomalies,
        duplicate_trade_id_groups=duplicate_groups,
        ok=ok,
    )


def render_ledger_integrity_markdown(report: LedgerIntegrityReport | dict[str, Any]) -> str:
    data = report.to_dict() if isinstance(report, LedgerIntegrityReport) else report
    lines = [
        "# Trade ledger integrity",
        "",
        f"- **path:** `{data.get('ledger_path')}`",
        f"- **lines / entries:** {data.get('line_count')} / {data.get('entry_count')}",
        f"- **anomalies:** {data.get('anomaly_count')} ({'✅ OK' if data.get('ok') else '⚠️ review'})",
        "",
    ]
    groups = data.get("duplicate_trade_id_groups") or {}
    if groups:
        lines.append("## Duplicate trade_id summary")
        for tid, ln in sorted(groups.items()):
            lines.append(f"- `{tid}` → lines {ln}")
        lines.append("")

    if data.get("anomalies"):
        lines.append("## Anomalies")
        for a in data["anomalies"]:
            rel = f" (also {a.get('related_lines')})" if a.get("related_lines") else ""
            lines.append(
                f"- L{a.get('line_no')} **{a.get('kind')}** [{a.get('severity')}]: "
                f"{a.get('detail')}{rel}"
            )
        lines.append("")

    lines.append("_Read-only scan — source jsonl is never modified._")
    return "\n".join(lines)


def write_ledger_integrity_report(
    report: LedgerIntegrityReport,
    *,
    output_path: Path,
    as_markdown: bool = False,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if as_markdown:
        output_path.write_text(render_ledger_integrity_markdown(report), encoding="utf-8")
    else:
        output_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )