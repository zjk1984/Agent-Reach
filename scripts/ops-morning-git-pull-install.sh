#!/usr/bin/env bash
# Install 06:30 daily git pull crontab (Asia/Shanghai).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="${REPO_ROOT}/scripts/ops-morning-git-pull.sh"
MARKER_BEGIN="# agent-reach morning-git-pull BEGIN"
MARKER_END="# agent-reach morning-git-pull END"

chmod +x "$SCRIPT"

BLOCK=$(cat <<EOF
${MARKER_BEGIN}
SHELL=/bin/bash
CRON_TZ=Asia/Shanghai
# log: ~/.agent-reach/daily_run/logs/git-pull-YYYY-MM-DD.log
# wrapper: ${SCRIPT}
30 6 * * * GIT_PULL_ENSURE_MAIN=1 ${SCRIPT}  # 06:30 fetch + pull --ff-only (retries until success)
${MARKER_END}
EOF
)

if ! command -v crontab >/dev/null 2>&1; then
  OUT="${HOME}/.agent-reach/daily_run/crontab-morning-git-pull.txt"
  mkdir -p "$(dirname "$OUT")"
  printf '%s\n' "$BLOCK" >"$OUT"
  echo "❌ crontab not found; wrote ${OUT} — install manually"
  exit 1
fi

existing="$(crontab -l 2>/dev/null || true)"
before=""
if echo "$existing" | grep -qF "$MARKER_BEGIN"; then
  before="$(echo "$existing" | sed "/${MARKER_BEGIN}/,/${MARKER_END}/d" | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}')"
else
  before="$(echo "$existing" | sed -e :a -e '/^\n*$/{$d;N;ba' -e '}')"
fi

new_crontab="$before"
[ -n "$new_crontab" ] && new_crontab="${new_crontab}"$'\n'
new_crontab="${new_crontab}${BLOCK}"

printf '%s\n' "$new_crontab" | crontab -

echo "✅ Morning git pull crontab installed (Asia/Shanghai)"
echo "   Every day 06:30 → ${SCRIPT}"
echo "   Logs: ~/.agent-reach/daily_run/logs/git-pull-YYYY-MM-DD.log"