# Kronos Kaggle-base 实验回测与耗时（2026-12-06 CST）

## 范围

- **标的**：持仓 3 + 观察 5（只读 `portfolio.json`）。
- **行情**：AKShare 前复权日线（真实历史 actuals）。
- **窗口**：6 个 walk-back fold × 每 fold 5 个交易日 hold-out → 8 标的 × 6 × 5 = **240** symbol-day 样本/模型。
- **取法**：与 `kronos_holdout_backtest` 一致，从最新 bar 向回滚动；fold 边界见 `experiments/kaggle/reports/tri_model_backtest.json` 内 `per_symbol[].folds`。

## 三方指标（Kronos-small vs MC vs blend）

`inference_sample_count=5`（prod 默认）：

| 模型 | n | 方向命中率 | 日 change MAE (%) | cum_change MAE (%) |
|------|---|------------|-------------------|---------------------|
| kronos_small | 240 | **42.5%** | 3.90 | **7.38** |
| mc | 240 | 36.3% | 3.87 | 9.92 |
| blend (w=0.35) | 240 | 35.8% | **3.74** | 8.30 |
| kronos_base | 0 | — | — | — |

`inference_sample_count=10`（small 加采样对照）：

| 模型 | n | 方向命中率 | 日 change MAE (%) | cum_change MAE (%) |
|------|---|------------|-------------------|---------------------|
| kronos_small | 240 | 42.1% | 3.86 | 7.34 |
| mc | 240 | 36.3% | 3.87 | 9.92 |
| blend | 240 | 29.6% | 3.74 | 8.23 |

**解读（本窗口内）**：small 方向命中率优于 MC 约 **6pp**；cum_change MAE 优于 MC；blend 降低日 change MAE 但未提升方向命中率。`sample_count` 5→10 对本 hold-out 几乎无增益。

**Kronos-base**：缺口 — Kaggle T4 未实跑，`missing_reason` 见 JSON。

## 耗时（交付 4）

### 本地 CPU small（实测，`daily_cache=false`，5 predict days）

| 项 | 秒 |
|----|-----|
| 模型加载（含 tokenizer+small） | 6.6 |
| 8 标的串行推理合计 | **260.2** |
| 单只区间 | 20.1 – 40.5 |

来源：`experiments/kaggle/reports/small_timing.json`。

### TASK-08 对照

- 周日整包 forecast manifest **~736 s**（含 MC、MSS、调研等），**非**纯 Kronos。
- 本实测 8 只 small 约 **260 s**，约占整 job 的 35% 量级（口径不同，仅作数量级参考）。

### T4 base（设计估算，未实测）

| 项 | 估算 |
|----|------|
| 单只 base（GPU，sample=5） | 8–20 s |
| 8 只串行 | **64–160 s** |
| + 排队/上传 | 0–600 s |

假设：base 参数量更大但 GPU 摊薄单步成本；仍以 leader Kaggle 补跑为准。

## 产物路径

- `experiments/kaggle/reports/tri_model_backtest.json`
- `experiments/kaggle/reports/tri_model_backtest_sample10.json`
- `experiments/kaggle/reports/small_timing.json`
- `experiments/kaggle/sample_input/ohlcv_bundle_live.json`