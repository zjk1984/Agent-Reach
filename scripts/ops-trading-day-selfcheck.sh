#!/usr/bin/env bash
# Trading-day 08:15 CST read-only selfcheck (before open deadline 08:20).
#
# Checks: key cron fragments, trade_session_date, quote chain (quote_fetch.sources order),
# job_health consecutive failures. Writes JSON status under ~/.agent-reach/daily_run/ops/.
# Does not repair anything.
#
# Manual:
#   ./scripts/ops-trading-day-selfcheck.sh
#   ./scripts/ops-trading-day-selfcheck.sh --json
#
# Cron example (weekday 08:15 CST):
#   CRON_TZ=Asia/Shanghai
#   15 8 * * 1-5 cd /path/to/Agent-Reach && ./scripts/ops-trading-day-selfcheck.sh >> ~/.agent-reach/daily_run/logs/selfcheck-$(date +\%F).log 2>&1
#
set -uo pipefail

export TZ="${TZ:-Asia/Shanghai}"
export PYTHONUNBUFFERED=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
export AGENT_REACH_REPO_ROOT="${REPO_ROOT}"

PYTHON="${DAILY_RUN_PYTHON:-}"
if [ -z "$PYTHON" ] && [ -x "${REPO_ROOT}/venv/bin/python3" ]; then
  PYTHON="${REPO_ROOT}/venv/bin/python3"
else
  PYTHON="${PYTHON:-python3}"
fi
export PATH="${HOME}/.local/bin:${HOME}/.local/node/bin:${PATH}"

ENV_FILE="${HOME}/.agent-reach/config.env"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

cd "$REPO_ROOT"
exec "$PYTHON" -m agent_reach.daily_run.ops_trading_day_selfcheck "$@"