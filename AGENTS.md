# AGENTS.md

## Cursor Cloud specific instructions

Agent Reach is a Python 3.10+ CLI + library (installer / doctor / config tool for AI-agent
internet access, plus a `daily-run` stock skill). The update script already runs
`pip install -c constraints.txt -e '.[dev]'`, so dependencies are present at session start.

Non-obvious environment notes:

- Use `python3` — there is no `python` on PATH.
- Console scripts install to `~/.local/bin`, which is NOT on PATH. Do not rely on the bare
  `agent-reach`, `ruff`, or `pytest` commands. Instead run:
  - CLI: `python3 -m agent_reach.cli <command>` (e.g. `python3 -m agent_reach.cli doctor`)
  - Tests: `python3 -m pytest -q`
  - Lint: `python3 -m ruff check .`
- CI (`.github/workflows/pytest.yml`) runs only `pytest -q` (+ a wheel-gate job). It does NOT
  run ruff. The repo currently has pre-existing ruff lint errors (mostly `I001`/`F401`); leave
  them unless a task is specifically about lint.
- `agent-reach doctor` may report `yt-dlp` as "not installed" even though it is pip-installed,
  because doctor probes PATH and `~/.local/bin` is not on PATH. This is a PATH artifact, not a
  missing dependency.
- CLAUDE.md documents older `read`/`search` subcommands that no longer exist. The real
  subcommands are shown by `python3 -m agent_reach.cli -h` (setup, install, configure, notify,
  daily-run, doctor, uninstall, skill, format, transcribe, check-update, watch, version).
- Network- and credential-free smoke test of core logic (good "hello world"):
  `python3 -m agent_reach.cli daily-run sample > snap.json` then
  `python3 -m agent_reach.cli daily-run evaluate --input snap.json`.
- Many channels (Twitter, Reddit, XHS, Exa search, transcription, Feishu) need API keys /
  cookies (see `.env.example`) and outbound network; they will show as unavailable in doctor
  without configuration and are optional for local development.
- **Daily-run scheduling** uses **local Linux cron** (not GitHub Actions schedule). One-time setup:
  `bash scripts/daily-run-local-setup.sh` then `python3 -m agent_reach.cli daily-run schedule install`.
  Logs: `~/.agent-reach/daily_run/logs/cron-YYYY-MM-DD.log`. GHA workflow is manual-only (`workflow_dispatch`).
- **Ops trading-day precheck (Phase A):** weekday ~06:50 CST run `bash scripts/ops-trading-day-precheck.sh`
 (git main、pip editable、job_health close/morning、doctor smoke、磁盘；非交易日自动跳过).
- **Ops quote probe (06:55 CST, AR-34):** after precheck run `bash scripts/ops-quote-probe.sh`
- **Ops trading-day selfcheck (08:15 CST, TASK-16):** before the 08:20 open window run
  `bash scripts/ops-trading-day-selfcheck.sh` (read-only; JSON status
  `~/.agent-reach/daily_run/ops/trading-day-selfcheck-YYYY-MM-DD.json`, schema
  `TRADING_DAY_SELFCHECK_SCHEMA_VERSION` in `ops_trading_day_selfcheck.py`). Cron:
  `CRON_TZ=Asia/Shanghai` + `15 8 * * 1-5 …/scripts/ops-trading-day-selfcheck.sh`. Logs:
  `~/.agent-reach/daily_run/logs/selfcheck-YYYY-MM-DD.log`.
- **Close daily report (11-field, TASK-05):** on successful `run_close` with passing audit,
  writes `~/.agent-reach/daily_run/reports/close-daily-YYYY-MM-DD.md` (+ sibling `.json`).
  Optional Project mirror: `ops.close_daily_report.mirror_dir` in user settings. Format:
  coordinator store `docs/daily-close-report-format-2026-12-06.md`.
 (small holdings+watchlist D1 pull; stale/missing → **WARN** + optional Feishu, **exit 0**;
 manifest `runs/YYYY-MM-DD/quote_probe_*.json`; settings `ops.quote_probe`).
- **AR-7 backlog（repo 镜像）：** `docs/project-optimization-backlog.md`（勾选与 `main` 同步；摘录见 `docs/validation-roadmap.md`）。
- **Quant PM weekly digest (09:30 CST Sat, AR-59):** after the Saturday `weekly` job (`30 8 * * 6`
  from `daily-run schedule install`, ~08:30), run `bash scripts/ops-quant-digest-cron.sh`
  (or `python3 -m agent_reach.cli daily-run ops quant-digest -o ~/.agent-reach/daily_run/reports/quant-digest-latest.md --push`)
  for a single Feishu summary card plus local markdown (distinct from the multi-card weekly close push).
  Cron: `CRON_TZ=Asia/Shanghai` + `30 9 * * 6 …/scripts/ops-quant-digest-cron.sh` (UTC equiv.
  `30 1 * * 6`). Logs: `~/.agent-reach/daily_run/logs/quant-digest-YYYY-MM-DD.log`. Output:
  `~/.agent-reach/daily_run/reports/quant-digest-latest.md` (override `QUANT_DIGEST_OUTPUT`).
- **SQLite weekly backup (AR-44, validation P2#9):** Saturday ~10:00 CST run `bash scripts/ops-weekly-backup-cron.sh`
  (or `python3 -m agent_reach.cli daily-run ops weekly-backup`). Copies `daily_run.db` via SQLite backup API plus
  `portfolio.json` / snapshot paths; writes `~/.agent-reach/daily_run/backups/weekly/YYYY-MM-DD/manifest.json` with
  per-file `sha256`. Cron: `CRON_TZ=Asia/Shanghai` + `0 10 * * 6 …/scripts/ops-weekly-backup-cron.sh`. Settings
  `ops.weekly_backup` (`retain_weeks`, `portfolio_paths`).
- **Project progress (20:00 CST, fund owner Feishu):** daily `bash scripts/ops-project-progress-cron.sh`
  (or `python3 -m agent_reach.cli daily-run ops project-progress --push`). Enable on prod via
  `ops.project_progress_feishu.enabled: true` in `config/profiles/fund_ambush_watchlist.json`
  (merged into `~/.agent-reach/daily_run_settings.json`). Sources: `job_health.json`, portfolio
  NAV/cash, git `HEAD` short in `AGENT_REACH_REPO_ROOT`. Cron: `CRON_TZ=Asia/Shanghai` +
  `0 20 * * * …/scripts/ops-project-progress-cron.sh` (equiv. `50 19` UTC). Logs:
  `~/.agent-reach/daily_run/logs/project-progress-YYYY-MM-DD.log`.
- **Hot news (60s API)**: daily-run macro collection pulls multi-platform hot topics via
  [60s](https://github.com/vikiboss/60s). Auto-deploy (native, no Docker):
  `python3 -m agent_reach.cli daily-run hot-news install` — requires Node.js 22.6+, git, npm.
  Optional Docker: `--mode docker`. Configure `hot_news.base_urls` in settings (default
  `https://60s.viki.moe` then optional local `http://127.0.0.1:8787`).
- **Kronos (Sunday forecast blend + close-day technical)**: `kronos.enabled=true` in
  `~/.agent-reach/daily_run_settings.json` (this machine's user override, not the repo default,
  which stays `false`) with `tokenizer_model`/`predictor_model` pointing at **local ModelScope**
  snapshot dirs under `~/.agent-reach/models/modelscope/...` — `huggingface.co` and `github.com`
  are **not reachable** from this box's network (only `pypi.org`/`hf-mirror.com` are), so
  ModelScope + local paths is the only viable model source here; don't try to `git clone` from
  GitHub or download from the bare HF Hub without the `hf-mirror.com` mirror.
  `agent-reach[daily-run-kronos]` (torch CPU wheel + safetensors/huggingface_hub/einops) is
  `pip install --break-system-packages`-ed into `~/.local` on this box (not part of the repo's
  `dev` extra, since it's a large optional dependency); if a fresh session reports
  `torch`/`huggingface_hub` missing via `is_kronos_runtime_available()`, reinstall with:
  `python3 -m pip install --break-system-packages --index-url https://download.pytorch.org/whl/cpu
  torch --extra-index-url https://pypi.org/simple safetensors huggingface_hub einops tqdm`.
  `kronos_predictor.py` sets `KMP_DUPLICATE_LIB_OK=TRUE`/`OMP_NUM_THREADS=1`/`MKL_NUM_THREADS=1`
  at import time (and `scripts/daily-run-local-cron.sh` sets the same before Python starts) to
  avoid a rare torch-MKL/numpy-MKL segfault race observed when both run in one process; don't
  remove these when touching that file/script.
- **Abandoned branches (do not merge or remind):** `cursor/local-setup-scripts` — deleted
 2026-08-25; superseded by `scripts/daily-run-local-{setup,cron}.sh`. Local setup uses repo-relative
 paths; no need to resurrect `env.sh` / `tools/daily-run-wrapper.sh`.
- **SQLite prod guard:** canonical DB is `~/.agent-reach/daily_run/daily_run.db`. Storage dual-write
 hooks refuse (a) any write while `PYTEST_CURRENT_TEST` is set unless `storage.sqlite_path` points
 at an isolated file, and (b) obvious synthetic payloads on the canonical DB (`reasoning: "test"`,
 `evidence: "test"`, `portfolio source: "test"`). Tests must use `tests/test_daily_run_storage.py::storage_env`
 (tmp `sqlite_path`). One-off maintenance may set `AGENT_REACH_STORAGE_ALLOW_PROD=1`.
