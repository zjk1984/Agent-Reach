# Kronos Kaggle-base 实验回测与耗时（2026-12-06 CST）

## 范围

- **标的**：持仓 3 + 观察 5（只读 `portfolio.json` / `symbols_portfolio8.json`）。
- **行情**：AKShare 前复权日线（真实历史 actuals）；**TASK-12R** 在 **Cursor 云端**直连拉取，无 ubuntu 算力。
- **窗口**：6 个 walk-back fold × 每 fold 5 个交易日 hold-out → 8 标的 × 6 × 5 = **240** symbol-day 样本/模型。
- **取法**：与 `kronos_holdout_backtest` 一致；fold 边界见 `experiments/kaggle/reports/tri_model_backtest_base_cloud.json` 内 `per_symbol[].folds`。

## 硬件（TASK-12R 云端实测）

| 项 | 值 |
|----|-----|
| 主机 | `cursor` |
| CPU | Intel Xeon，**4 vCPU** |
| 内存 | **15.6 GiB**（峰值 RSS 回测约 **1.1 GiB**） |
| 磁盘 `/` 可用 | **244 GiB** |
| GPU | **无**（无 `nvidia-smi`） |
| 推理设备 | **CPU** |

## 四方指标（small 对照为 TASK-11 ubuntu；base 为 TASK-12R 云端）

`inference_sample_count=5`，`T=0.6`，`top_p=0.9`：

| 模型 | n | 方向命中率 | 日 change MAE (%) | cum_change MAE (%) |
|------|---|------------|-------------------|---------------------|
| kronos_small | 240 | **42.5%** | **3.90** | **7.38** |
| kronos_base | 240 | **44.2%** | 4.04 | 9.36 |
| mc | 240 | 36.3% | 3.87 | 9.92 |
| blend (w=0.35) | 240 | 35.8% | **3.74** | 8.30 |

**TASK-11 / ≥5pp 门槛（方向与 cum MAE 分开）**

| 对比 | 方向 Δ (base − small) | cum MAE Δ (base − small，越低越好) |
|------|------------------------|-------------------------------------|
| 实测 | **+1.7 pp** | **+1.98 pp**（变差） |
| 是否过线 | 未过（需 ≥+5 pp） | 未过（需优于 small ≥5 pp，即 MAE 至少降 5） |

**解读**：本 hold-out 窗口内 base 方向略高于 small（约 1.7pp），但 **cum 路径误差明显劣于 small**；日 change MAE 亦略差。不满足 TASK-11 换模门槛。

`inference_sample_count=10`（small 加采样对照，ubuntu TASK-11）：

| 模型 | n | 方向命中率 | 日 change MAE (%) | cum_change MAE (%) |
|------|---|------------|-------------------|---------------------|
| kronos_small | 240 | 42.1% | 3.86 | 7.34 |
| mc | 240 | 36.3% | 3.87 | 9.92 |
| blend | 240 | 29.6% | 3.74 | 8.23 |

## 耗时

### 本地 CPU small（ubuntu TASK-11）

| 项 | 秒 |
|----|-----|
| 模型加载 | 6.6 |
| 8 标的串行 | **260.2** |
| 单只区间 | 20.1 – 40.5 |

### Cursor 云端 CPU base（TASK-12R 实测，`HF_ENDPOINT=hf-mirror`）

| 项 | 秒 |
|----|-----|
| 模型加载（tokenizer + base） | 2.7 |
| 8 标的串行（6 fold×5 日/只） | **217.9** |
| 单只区间 | 23.1 – 32.4 |
| vs small 260.2s | **约 0.84×**（略快） |

### TASK-08 对照

- 周日整包 forecast manifest **~736 s**（含 MC、MSS 等），非纯 Kronos。
- 8 只 Kronos 约 **218–260 s**，量级约占整 job 三分之一。

## Kaggle / 生产路径（#184）

- **Kaggle T4**：本任务作废，改 **云端 CPU base** 完成回测；无伪造 base 结果。
- **若周日 forecast 改云端跑 base**：AKShare 出口与 hf-mirror 模型拉取在本环境可行；8 只串行 ~4 min、内存 ~1.1 GiB，**耗时与数据进出口可行**，但 **精度未优于 small**，不建议仅为 base 改 prod。
- **建议**：继续 **small** prod 路径；base 仅作实验分支记录。

## 产物路径

- `experiments/kaggle/tri_model_backtest.py` — 云端 base harness
- `experiments/kaggle/reports/tri_model_backtest_base_cloud.json` — TASK-12R 完整报告
- `experiments/kaggle/reports/tri_model_backtest.json` — TASK-11 small/MC/blend
- `experiments/kaggle/reports/tri_model_backtest_sample10.json`
- `experiments/kaggle/reports/small_timing.json`