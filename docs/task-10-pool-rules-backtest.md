# TASK-10 观察池二期规则 — 回测说明

## 数据来源

| 环境 | 路径 | 说明 |
|------|------|------|
| Prod（推荐） | `~/.agent-reach/daily_run/daily_run.db` → `portfolio_snapshots` | 任务审计口径：**101** 条快照、**58** 次 composition 变更（见 Project TASK-08 审计） |
| CI / 无 DB | `scripts/task10_pool_rules_backtest.py` 内置合成序列 | 结构回放，非 prod 真值 |

运行：

```bash
python3 scripts/task10_pool_rules_backtest.py \
  --sqlite ~/.agent-reach/daily_run/daily_run.db \
  -o docs/task-10-pool-rules-backtest.json
```

## 方法论

- **收益定义**：每个快照日、每只观察池成员 **5 个快照步长** 的简单价格 forward return（合成序列上用 0.1%/步随机游走；prod 上应换为日线收盘价或 manifest 内 `change_pct` 累积）。
- **再平衡时点**：`portfolio_snapshots` 各行时间戳（对应 close/morning 写库）。
- **新规则池**：对每行 watchlist 按入池顺序做 **counterfactual 过滤**（`pool_entry_rejection_reason`：流动性 + 板块/科技链硬顶）。
- **旧规则池**：快照内原始 watchlist，不做滤除。
- **缺失数据**：成交额缺失按 `liquidity_gate.missing_turnover=reject`；无历史价时用合成 walk（prod 跑数时应用东财/缓存 K 线）。
- **幸存者偏差**：仅出现在快照中的代码，不做退市补全。

## 参数依据（repo 默认）

| 开关 | 默认值 | 依据 |
|------|--------|------|
| `liquidity_gate.min_turnover_cny` | **1.2e8** | 对齐 `deploy_signal.liquidity_mid_cny`（2e8）略下修； ambush 候选池日成交额多在 **1–3 亿** band（低于 1.2e8 多为小盘/缩量，与「可埋伏但可交易」目标不符） |
| `close_refresh_lag.max_replacements_per_close` | **2** | 与 prod `close_weak_rotation_max` 同量级，避免收盘热点 **整池替换** |
| `close_refresh_lag.min_days_in_pool` | **3** | ≥ 3 个交易日再允许热点刷新踢出（无 `pool_added_at` 的 legacy 行视为已满足驻留，避免一次性洗牌） |
| `watchlist_concentration_hard_cap.tech_cluster_max_share` | **0.75** | 高于软警告 0.70，硬顶只拦更极端科技堆叠 |
| `same_sector_max_share` | **0.40** | min_size=5 时同板块最多 **2** 只，与 `sector_diversification.max_per_sector=2` 一致 |
| `unknown_sector_max_share` | **0.20** | 未分类单独计数，禁止静默忽略 |

## 本轮 CI 摘要（合成源）

见同目录 `task-10-pool-rules-backtest.json` 中 `headline`。Prod 拉数后替换该 JSON 并更新 `source` 字段为 `sqlite:...`。