#!/usr/bin/env bash
# Daily 06:30 (Asia/Shanghai) git fetch + ff-only pull with retries until success.
#
# Manual:
#   ./scripts/ops-morning-git-pull.sh
#   GIT_PULL_MAX_ATTEMPTS=5 ./scripts/ops-morning-git-pull.sh
#
# Cron (installed by ops-morning-git-pull-install.sh):
#   30 6 * * * …/scripts/ops-morning-git-pull.sh
#
set -uo pipefail

export TZ="${TZ:-Asia/Shanghai}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
export AGENT_REACH_REPO_ROOT="${REPO_ROOT}"

LOG_DIR="${HOME}/.agent-reach/daily_run/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="${LOG_DIR}/git-pull-$(date +%Y-%m-%d).log"

MAX_ATTEMPTS="${GIT_PULL_MAX_ATTEMPTS:-12}"
RETRY_SLEEP="${GIT_PULL_RETRY_SLEEP:-30}"

PROXY_ENV="${HOME}/.config/mihomo/proxy.env"
if [ -f "$PROXY_ENV" ]; then
  # shellcheck disable=SC1090
  source "$PROXY_ENV"
fi

ENV_FILE="${HOME}/.agent-reach/config.env"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

log() {
  echo "$(date '+%Y-%m-%d %H:%M:%S %Z') $*" | tee -a "$LOG_FILE"
}

run_git() {
  git -C "$REPO_ROOT" "$@"
}

has_tracked_changes() {
  [ -n "$(run_git status --porcelain -uno 2>/dev/null)" ]
}

try_sync() {
  if ! run_git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    log "ERROR: not a git repo: $REPO_ROOT"
    return 1
  fi

  branch="$(run_git rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
  target_branch="${GIT_PULL_BRANCH:-main}"

  fetch_out="$(run_git fetch origin "$target_branch" 2>&1)" || {
    log "fetch failed: ${fetch_out}"
    return 1
  }
  log "fetch origin/${target_branch} OK"

  ensure_main="${GIT_PULL_ENSURE_MAIN:-1}"
  if [ "$branch" != "$target_branch" ]; then
    if [ "$ensure_main" = "1" ] && ! has_tracked_changes; then
      co_out="$(run_git checkout "$target_branch" 2>&1)" || {
        log "checkout ${target_branch} failed: ${co_out}"
        return 1
      }
      log "checkout ${target_branch}: ${co_out}"
      branch="$target_branch"
    else
      log "OK: fetch done (checkout is '$branch', pull skipped — not on ${target_branch})"
      return 0
    fi
  fi

  if has_tracked_changes; then
    log "ERROR: tracked changes on ${target_branch} — manual cleanup required"
    return 2
  fi

  behind="$(run_git rev-list --count HEAD..origin/"$target_branch" 2>/dev/null || echo "")"
  ahead="$(run_git rev-list --count "origin/${target_branch}"..HEAD 2>/dev/null || echo "")"
  if [ -z "$behind" ] || [ -z "$ahead" ]; then
    log "ERROR: cannot compare HEAD vs origin/${target_branch}"
    return 1
  fi

  if [ "$ahead" != "0" ]; then
    log "ERROR: diverged (ahead=$ahead behind=$behind) — need manual reconcile"
    return 2
  fi

  if [ "$behind" = "0" ]; then
    short="$(run_git rev-parse --short HEAD)"
    log "OK: ${target_branch} already synced @ $short"
    return 0
  fi

  pull_out="$(run_git pull --ff-only origin "$target_branch" 2>&1)" || {
    log "pull failed (behind=$behind): ${pull_out}"
    return 1
  }
  short="$(run_git rev-parse --short HEAD)"
  log "OK: pull --ff-only @ $short (was behind $behind): ${pull_out}"
  return 0
}

main() {
  log "=== morning git pull start repo=$REPO_ROOT max_attempts=$MAX_ATTEMPTS ==="
  attempt=1
  while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
    log "attempt $attempt/$MAX_ATTEMPTS"
    rc=0
    try_sync || rc=$?
    if [ "$rc" -eq 0 ]; then
      log "=== done (success) ==="
      exit 0
    fi
    if [ "$rc" -eq 2 ]; then
      log "=== done (fatal, no retry) ==="
      exit 1
    fi
    if [ "$attempt" -lt "$MAX_ATTEMPTS" ]; then
      log "retry in ${RETRY_SLEEP}s"
      sleep "$RETRY_SLEEP"
    fi
    attempt=$((attempt + 1))
  done
  log "=== FAILED after $MAX_ATTEMPTS attempts ==="
  exit 1
}

main "$@"