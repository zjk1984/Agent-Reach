# TASK-07 — Trade ledger integrity

## Why `trade_id=T1` can appear many times

| Mechanism | File | Behavior |
|-----------|------|----------|
| **Per-symbol ID** | `intraday.py` ~1772, ~921 | `trade_id = f"T{trade_index}"` where `trade_index = len(st.trades)+1` is **per symbol session**, not global. Many symbols → many `T1` rows. |
| **Append has no ID gate (before TASK-07)** | `portfolio_manager.py` `append_trade_ledger` | Always `open(..., "a")`; no `trade_id` check. |
| **Dedup is not by ID** | `portfolio_manager.py` `dedupe_trade_ledger_entries` | Fingerprint = calendar day + action payload; same `trade_id` on different days or payloads kept. |
| **Apply dedup is action fingerprint** | `register_applied_trade` | Blocks duplicate **fills** for today, not duplicate `trade_id` reuse across days/symbols. |
| **SQLite hook** | `storage/hooks.py` `on_trade_ledger` | `dedupe_key = trade:{at}:{trade_id}` — distinct `at` → duplicate IDs in DB. |
| **Backfill** | `storage/backfill.py` | `dedupe_key` includes **line_no** → replays every physical jsonl line. |
| **Finance harness** | `harness_finance.py` `check_ledger_entry_prep` | Flags duplicate `trade_id` on read, but did not prevent writes. |

**13× `T1` on one symbol** implies repeated appends (retries, backfill, or migration) with the same id, not only multi-symbol `T1` collision.

## Anomalies to scan

- `duplicate_trade_id` / `duplicate_trade_id_same_fill`
- `duplicate_fill_fingerprint` (same economics, different `at`/`trade_id`)
- `duplicate_ledger_fingerprint` (same day + payload)
- `missing_trade_id`, `invalid_json`, `orphan_sell` (FIFO replay)

Fixture: `tests/fixtures/ledger_integrity_t1_duplicates.jsonl` (5 lines, 3× `T1`).

## Fixes (this PR)

- `ledger_integrity.prepare_trade_ledger_append` — idempotent same-day fingerprint, suffix `T1@{code}` on id conflict, optional global `T{n}`.
- `append_trade_ledger` — honors plan; never silently duplicates fills.
- `daily-run ops ledger-integrity` — read-only JSON/MD report.
- `daily-run ops ledger-reconcile` — PnL dual-read + weekly realized + integrity summary; optional `--push` Feishu on mismatch.

## Commands

```bash
python3 -m agent_reach.cli daily-run ops ledger-integrity \
  --ledger tests/fixtures/ledger_integrity_t1_duplicates.jsonl --json

python3 -m agent_reach.cli daily-run ops ledger-reconcile --as-of 2026-10-23 \
  --ledger … --portfolio … --json
```

Run after close (manual); no cron in this task.