# Kronos-base Kaggle 实验原型

**TASK-12R**：Kronos-base 回测在 **Cursor 云端 CPU** 执行（非 ubuntu、非 Kaggle）；见 `tri_model_backtest.py` 与 `reports/tri_model_backtest_base_cloud.json`。Kaggle kernel 仍保留作历史设计，**禁止伪造 base 推理结果**。

## 目录

| 路径 | 说明 |
|------|------|
| `kernel/kronos_base_inference.py` | Notebook 脚本：读 bundle → 加载 `NeoQuasar/Kronos-base` → 写 `predictions.json` |
| `sample_input/symbols_portfolio8.json` | 8 标的名单（与 prod portfolio 只读一致） |
| `sample_input/ohlcv_bundle.schema.json` | 导出包 JSON Schema（文档用） |
| `scripts/export_ohlcv_bundle.py` | 本地导出 90 日 OHLCV |
| `scripts/run_portfolio_tri_model_backtest.py` | small + MC + blend 历史窗口回测 |
| `scripts/benchmark_small_timing.py` | 本地 CPU small 耗时 |
| `scripts/run_small_high_sample_backtest.py` | `inference_sample_count=10` 对照 |

## Leader：Kaggle 补跑步骤

1. 本机（实验分支）：
   ```bash
   cd /path/to/cursor-kronos-kaggle-base-exp
   export AGENT_REACH_SETTINGS=~/.agent-reach/daily_run_settings.json
   python3 experiments/kaggle/scripts/export_ohlcv_bundle.py \
     -o experiments/kaggle/sample_input/ohlcv_bundle_live.json
   ```
2. Kaggle：新建 **GPU T4** Notebook，上传 `ohlcv_bundle_live.json` 为 Dataset 或放在 `/kaggle/input/...`。
3. 复制 `kernel/kronos_base_inference.py` 为 Notebook cell；设置环境变量字段（Secrets）：
   - `BUNDLE_PATH`（默认 `/kaggle/input/ohlcv/bundle.json`）
   - `FACECAT_KRONOS_PATH`（需在 Kaggle 安装/挂载 FaceCat-Kronos 仓库）
   - 模型 ID：`NeoQuasar/Kronos-Tokenizer-base`、`NeoQuasar/Kronos-base`（公开名，无需 token 写入代码）
4. 运行后下载 `predictions.json` 到 `experiments/kaggle/sample_output/predictions_base.json`。
5. （可选）本地合并评分：将 base 路径填入回测脚本的 `--base-predictions`（待实现 merge 子命令）。

## 云端 Kronos-base 回测（TASK-12R）

```bash
export KMP_DUPLICATE_LIB_OK=TRUE OMP_NUM_THREADS=1 HF_ENDPOINT=https://hf-mirror.com
# 依赖：FaceCat-Kronos @ ~/.agent-reach/vendor，hf-mirror 拉取 NeoQuasar/Kronos-base
python3 experiments/kaggle/tri_model_backtest.py \
  --folds 6 --holdout-days 5 \
  -o experiments/kaggle/reports/tri_model_backtest_base_cloud.json
```

## 本地 small / MC / blend（TASK-11）

```bash
python3 experiments/kaggle/scripts/run_portfolio_tri_model_backtest.py \
  --folds 6 --holdout-days 5 \
  -o experiments/kaggle/reports/tri_model_backtest.json
python3 experiments/kaggle/scripts/benchmark_small_timing.py \
  -o experiments/kaggle/reports/small_timing.json
```

Settings：只读 `~/.agent-reach/daily_run_settings.json`（不改写）。

## 与 prod 关系

- 不修改 `agent_reach/daily_run/kronos_predictor.py` 生产兜底。
- 设计文档：`docs/kronos-kaggle-base-integration.md`。