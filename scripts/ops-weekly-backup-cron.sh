#!/usr/bin/env bash
# Weekly SQLite + portfolio snapshot backup with sha256 manifest (AR-44).
#
# Manual:
#   ./scripts/ops-weekly-backup-cron.sh
#   ./scripts/ops-weekly-backup-cron.sh --dry-run
#
# Cron example (Saturday 10:00 Asia/Shanghai, after weekly close / quant-digest):
#   CRON_TZ=Asia/Shanghai
#   0 10 * * 6 /path/to/Agent-Reach/scripts/ops-weekly-backup-cron.sh
#
set -euo pipefail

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

LOG_DIR="${HOME}/.agent-reach/daily_run/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="${LOG_DIR}/weekly-backup-$(date +%Y-%m-%d).log"

{
  echo "=== $(date -Iseconds) weekly-backup pid=$$ ==="
} >>"$LOG_FILE"

cd "$REPO_ROOT"
set +e
"$PYTHON" -m agent_reach.cli daily-run ops weekly-backup "$@" >>"$LOG_FILE" 2>&1
ec=$?
set -e
{
  echo "=== exit=${ec} ==="
} >>"$LOG_FILE"

exit "$ec"