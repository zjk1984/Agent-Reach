# TASK-10 观察池二期规则 — 回测（prod 真实数据）

**证据版本**：Leader / ubuntu worker 复现（2026-12-21 CST）。**无** `synthetic:task10_ci_fixture`。

## 数据来源

| 项 | 值 |
|----|-----|
| **Snapshots** | prod `portfolio_snapshots` **114** 行，`2026-08-25` … `2026-12-21`，**15** 只代码，**66** 次 composition 变更 |
| **价格** | **Sina** 日线收盘价 |
| **成交额** | **估算**：`volume_shares × close`（元）；eastmoney `push2his` 在 worker 不可用，文档与 JSON 均按估算口径 |

```bash
# prod / worker 复现
python3 scripts/task10_pool_rules_backtest.py \
  --sqlite ~/.agent-reach/daily_run/daily_run.db \
  -o docs/task-10-pool-rules-backtest.json
```

Cloud VM 无 prod 快照时请用 `--export-json` 在 worker 导出后 `--jsonl` 跑回测（见脚本 `--help`）。

## 方法论

- **收益**：每个快照日，对当时观察池成员求 **等权** 平均 **5 个交易日** forward **收盘价** 收益。
- **新规则池**：按池内顺序做 sequential counterfactual 过滤（非 live 补池）：
  - `turnover >= 1.2e8`（快照交易日或最近前一交易日成交额估算）
  - 单板块占比 ≤ **0.40**；未分类 ≤ **0.20**
  - 科技链占比 ≤ **0.75**，分母 **`max(5, kept+1)`**
- **幸存者**：仅快照中出现过的代码；无退市补全。
- **与 live 差异**：本回测**不**模拟 `min_size` 补位；拒收后不会回填候选。

## 结果（headline）

| 指标 | 旧池 | 新规则池 | Δ |
|------|------|----------|---|
| 样本条数 n | 394 | 284 | — |
| mean fwd-5 | **-0.015837** | **-0.014496** | **+0.001341** |

**拒收计数**：liquidity **0** · sector_cap **3** · tech_cap **110** · unknown_cap **0** · missing_kline **0**

完整机器可读：`docs/task-10-pool-rules-backtest.json`。

## 解读（合入门槛必选）

1. **流动性门槛** 在本样本 **0 次**拒收（观察池以大市值为主）——是 **护栏**，不是本期收益差的主要来源。
2. 相对改善（+0.001341）主要来自 **科技链硬顶**（110 次 tech_cap），而非流动性。
3. 旧池与新池 **平均 forward 收益均为负**：样本处于 **下跌窗口**；Δ 仅表示在同等环境下的相对缓解，**非**绝对正 alpha。

## 开关默认

Repo `config/daily_run_settings.json` 四类 TASK-10 开关默认 **true**；prod 启用见 `docs/task-10-prod-enable-playbook.md`。