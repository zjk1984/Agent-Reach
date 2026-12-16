# Kronos-base on Kaggle — 接入设计（实验分支）

> 分支：`cursor/kronos-kaggle-base-exp` · 不修改 prod 钉住分支与 `~/.agent-reach` 运行时配置。  
> 标的：持仓 3 + 观察 5（只读 `portfolio.json`）。

## 1. 目标与边界

- **目标**：周日 `week_forecast` 可选走 **Kaggle GPU（T4）** 跑 `NeoQuasar/Kronos-base`，回传与现行 `predict_from_ohlcv_frames` 同 schema 的 JSON，再经 `blend_symbol_days_with_kronos` 与 MC 混合。
- **不动**：prod 代码默认路径、本地 small 的 ModelScope 字段（`kronos.tokenizer_model` / `kronos.predictor_model` / `kronos.repo_path`）、现有「Kronos 失败 → 仅 MC」行为。
- **凭据**：Kaggle 仅环境变量字段名 `KAGGLE_USERNAME`、`KAGGLE_KEY`（或 Notebook Secrets UI）；不进仓库、不进 kernel 源码硬编码。

## 2. 数据流（端到端）

```mermaid
sequenceDiagram
    participant Cron as Sunday cron / daily-run
    participant Ex as ohlcv_exporter (new)
    participant KG as Kaggle Kernel API
    participant Kern as kronos_base_inference.py
    participant FS as ~/.agent-reach/daily_run/cache/kronos_remote
    participant WF as week_forecast.py
    participant KP as kronos_predictor.py

    Cron->>WF: build_week_forecast (Sunday)
    WF->>Ex: export 8 symbols × 90d OHLCV + trading_days
    Ex-->>FS: upload bundle (ohlcv_bundle.json)
    WF->>KG: kernel_push + wait (GPU)
    KG->>Kern: T4 load base + infer
    Kern-->>KG: predictions.json (per-code schema)
    KG-->>WF: download output
    WF->>KP: merge as kronos_paths[code] (backend=Kronos-base)
    WF->>KP: blend_symbol_days_with_kronos (weight from policy)
```

### 2.1 本地导出包（`ohlcv_bundle.json`）

| 字段 | 说明 |
|------|------|
| `version` | `1` |
| `exported_at` | ISO 时间（Asia/Shanghai） |
| `lookback` | 90（与 `kronos.lookback_window` 对齐） |
| `trading_days` | 下周交易日 `YYYY-MM-DD[]`（`resolve_kronos_trading_days`） |
| `symbols` | map: code → `{name, role, base_price, ohlcv: [{ts, open, high, low, close, volume, amount}]}` |

导出实现落点（**拟增**，本实验仅在 `experiments/kaggle/scripts/export_ohlcv_bundle.py` 原型）：

- 复用 `kronos_predictor.fetch_ohlcv_history`、`resolve_kronos_trading_days`
- 标的列表：与 `week_forecast` 相同（`portfolio.holdings` + `watchlist`，去重）

### 2.2 Kaggle kernel 输出（`predictions.json`）

每个 code 一条，结构与 `predict_from_ohlcv_frames` 返回值一致：

```json
{
  "000725": {
    "available": true,
    "backend": "NeoQuasar/Kronos-base",
    "code": "000725",
    "lookback_used": 90,
    "predict_window": 5,
    "direction_nd": "up",
    "cum_change_pct": 1.23,
    "confidence_band": [-0.5, 2.1],
    "band_kind": "ohlc_cumulative",
    "sample_count": 5,
    "days": { "2026-12-08": { "close": 5.91, "change_pct": 0.42, "direction": "up", ... } }
  }
}
```

Kernel 原型路径：`experiments/kaggle/kernel/kronos_base_inference.py`。

### 2.3 对齐与 blend

- **对齐**：`week_forecast.py` 今日在 L601–632 将 `predict_symbol_paths` 结果写入 `kronos_paths` 并 blend。
- **拟增接线**（设计级，未合入 prod）：
  1. `kronos_predictor.py`：`predict_symbol_paths_remote()` 读缓存 / 调 Kaggle 客户端。
  2. `kronos_kaggle_client.py`（新模块）：push dataset、start kernel、poll、download `predictions.json`。
  3. `week_forecast.py`：`kronos_cfg().get("remote_backend") == "kaggle_base"` 时优先 remote，成功则跳过本地 `get_kronos_predictor`。
  4. Schema 校验：`experiments/kaggle/lib/schema_check.py`（对照 `available`/`days`/`cum_change_pct` 键）。

## 3. 失败回落（周日 forecast → 本地 small）

| 触发条件 | 行为 | 代码落点（现有 / 拟增） |
|----------|------|-------------------------|
| `remote_backend` 未启用或 `kronos.enabled=false` | 仅 MC 或本地 small（现状） | `is_kronos_enabled` · `week_forecast` |
| Kaggle API 认证失败 | 记录 note，回落本地 small | 拟增 `kronos_kaggle_client.py` → `week_forecast` notes |
| Kernel 排队 > `kronos.kaggle.queue_timeout_sec`（建议 900） | 取消 wait，回落 small | 同上 + settings |
| Kernel 运行失败 / OOM / 退出码非 0 | 回落 small | kernel stdout → error 字段 |
| 下载 `predictions.json` 失败或 schema 校验失败 | 回落 small | `schema_check` |
| 单码 `available:false` | 该码不 blend（MC-only），其余码用 base | `blend_symbol_days_with_kronos` 已支持 |
| 本地 small 也失败 | 该 symbol 保持纯 MC（现状） | `predict_symbol_paths` 返回 unavailable |

**不改为 prod**：上述开关默认 `kronos.kaggle.enabled: false`（仅实验 settings overlay）。

## 4. 调度与耗时预算

### 4.1 周日触发形态

- 与现有 cron 一致：`scripts/daily-run-local-cron.sh` → `daily-run … week` / forecast job（约 **08:00–09:00 CST**）。
- 拟增阶段：`export`（~30s 网络拉 OHLCV）→ `kaggle kernel run`（异步）→ 最长等待 `queue_timeout_sec` → 入库 cache → 继续 `build_week_forecast` 写 `forecasts/YYYY-MM-DD.json`。

### 4.2 端到端耗时预算（8 标的）

| 阶段 | 预算 | 依据 |
|------|------|------|
| OHLCV 导出 8×90 | 30–90 s | AKShare 串行 |
| Kaggle 排队 | 0–600 s | 免费 tier 波动大 |
| T4 base 推理 8 只 | **120–240 s（设计估算）** | 见 §5；未实跑 T4 |
| 下载 + blend + 落盘 | 10–30 s | 本地 |
| **合计（含 remote）** | **15–20 min 上沿** | 超时则回落 small |
| **现状本地 small 整 job** | **~736 s** | TASK-08 manifest `duration_ms`（含 MC/调研等，非纯 Kronos） |

纯 Kronos small CPU 8 只实测见 `docs/reports/kronos-kaggle-backtest-2026-12-06.md`（本分支跑数后填入）。

### 4.3 Kaggle 免费 GPU 配额（估算）

- 公开信息：免费 tier 约 **30 h GPU/周**（以 Kaggle 当期政策为准）。
- 单次周日：8 标的 × ~30–60 s/GPU ≈ **4–8 GPU·min**。
- 月均 4 次周日 ≈ **16–32 GPU·min/月**，远低于周配额；风险在 **排队** 与 **并发限制**，非绝对算力耗尽。

## 5. 与 PR #183（eval_loop）关系

| 维度 | eval_loop（#183） | Kaggle base（本设计） |
|------|-------------------|------------------------|
| 目的 | 在线滚动评估 MC/Kronos/blend，调参依据 | 换更大模型、不改本机算力 |
| 产物 | `eval_pending`、`calibration.json`、`error_ledger` | 远程 `predictions.json` + cache |
| 权重 | 数据驱动调 `blend_weight` | 不改权重逻辑，只换 `kronos_paths` 来源 |
| 关系 | **互补**：eval_loop 可给 base vs small 打分；base 替换 small 作为 blend 输入需 eval_loop 满样本后决策 |

**替代？** 有条件替代「本地 small 推理」；**不替代** eval_loop 与 calibration 管线。

## 6. 配置草案（字段名 only，实验 overlay）

```yaml
kronos:
  enabled: true
  predictor_model: # 本地 small 路径（回落用，prod 不变）
  kaggle:
    enabled: false
    dataset_slug: # 上传 bundle 的数据集
    kernel_slug: # 推理 kernel
    accelerator: gpu-t4
    queue_timeout_sec: 900
    poll_interval_sec: 30
    cache_dir: # 默认 daily_run/cache/kronos_remote
```

## 7. 实验交付索引

- Kernel + 样例：`experiments/kaggle/`
- 回测报告：`docs/reports/kronos-kaggle-backtest-2026-12-06.md`
- 缺口：Kaggle T4 实跑未执行，base 指标为缺失态；需 leader 在 Kaggle 补跑后回填 `predictions.json` 再跑 `merge_base_backtest.py`（手册见 `experiments/kaggle/README.md`）。