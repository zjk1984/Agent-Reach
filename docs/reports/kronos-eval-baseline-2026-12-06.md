# Kronos / MC / Blend 预测评估基线（只读回算）

生成时间：2026-12-06（Asia/Shanghai）

## 数据范围

- 来源：`~/.agent-reach/daily_run/forecasts/*.json`（磁盘 1 份：`2026-12-07.json`）
- 可验证交易日：`as_of=2026-12-06` 之前无本周 trading_day 已结束 → **verifiable_rows=0**
- L2 SQLite 仅 1 条 `forecast/2026-12-07`，无历史周文件可扩展回算

## 方向命中率口径

各模型使用各自 `direction`（或由当日 `change_pct` 按阈值 ±0.3% 派生 up/down/flat），与实盘日线涨跌幅方向对比；`flat` 表示 |change|≤0.3%。

## 整体指标（三方）

| 模型 | n | direction_hit_rate | 日 change MAE (%) | cum_change MAE (%) |
|------|---|-------------------|-------------------|------------------|
| kronos | 0 | — | — | — |
| mc | 0 | — | — | — |
| blend | 0 | — | — | — |

## 逐标的 extremes

无样本（n=0）。

## 存档缺口

- 历史 forecast 未保留在 `forecasts/`，仅当前周；无法对过去数月做三方打分。
- 既有 blend 日字段含 `kronos_change_pct` + `expected_change_pct`，**未持久化 `mc_change_pct`** 时可由 `blend_weight` 反推 MC；本分支起新生成 forecast 会写入 `mc_change_pct` / `blend_weight`。

## blend 权重 0.35（只读建议，不改 prod）

- prod `kronos.week_forecast_blend_weight=0.35`；在 **零样本** 基线下不宜凭主观调权。
- 待 eval_loop 开启且累计 ≥20 个 symbol-day 后：若 Kronos 方向命中率持续高于 MC ≥8pp 且 change MAE 低于 MC，可考虑将 blend 权重 **小幅上调至 0.40**；若 Kronos MAE 系统性更大则 **下调至 0.28–0.30**。任一调整前应先看 `forecast_model_eval` 分标的 divergence 列表，避免单票拖垮全局。

## 接线说明（本 PR）

- `week_forecast.eval_loop.enabled` 默认 `false`：不改变现有 forecast 产物与交易链；启用后多写 `eval_pending.json`、`calibration.json`（含 `forecast_model_eval`）、`kronos/error_ledger.jsonl`。
- 收盘 `run_eval_loop_at_close` 补跑逾期 trading_day；forecast 落盘登记 pending。