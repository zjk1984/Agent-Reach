# TASK-10 Prod 启用（ubuntu `~/cursor`）

**前置**：PR 已合入 `main`，gate 与 **真实** 回测 JSON 已验收。

## 1. 备份

```bash
cp -a ~/.agent-reach/daily_run_settings.json \
  ~/.agent-reach/daily_run_settings.json.bak-task10-$(date +%Y%m%d)
```

## 2. 代码

```bash
cd ~/cursor/Agent-Reach
git pull origin main
python3 -m pip install -e '.[dev]'
```

## 3. 四个开关（显式 `enabled: true`）

Deep-merge into `~/.agent-reach/daily_run_settings.json`:

```json
{
  "watchlist": {
    "liquidity_gate": { "enabled": true },
    "close_refresh_lag": { "enabled": true },
    "sold_recycle_entry_gates": { "enabled": true }
  },
  "systemic_risk": {
    "watchlist_concentration_hard_cap": { "enabled": true }
  }
}
```

阈值默认以 `config/daily_run_settings.json` 为准。

## 4. 读回

```bash
python3 -c "
from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.watchlist_pool_rules import (
    liquidity_gate_enabled,
    close_refresh_lag_enabled,
    sold_recycle_entry_gates_enabled,
    concentration_hard_cap_enabled,
)
s = load_settings()
assert liquidity_gate_enabled(s)
assert close_refresh_lag_enabled(s)
assert sold_recycle_entry_gates_enabled(s)
assert concentration_hard_cap_enabled(s)
print('TASK-10 switches OK')
"
```

## 5. Prod 回测（可选复核）

```bash
python3 scripts/task10_pool_rules_backtest.py \
  --sqlite ~/.agent-reach/daily_run/daily_run.db \
  -o ~/.agent-reach/daily_run/reports/task-10-pool-rules-backtest.json
```

确认 JSON 内 `source` 为 `sqlite:...` 且 `snapshot_count` ≥ 100。