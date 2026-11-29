# Watchlist `min_size` 防清空（AR-63）

M7b (#126/#129) 已在 `adjust_watchlist` 内用 `_can_remove_watchlist_entry` 与 `_fill_watchlist_to_min` 阻止静默清空。AR-63 补齐 **manifest / Executive / close_improvements** 可观测性。

## 行为

| 场景 | `watchlist_adjust_summary.status` | 说明 |
|------|-----------------------------------|------|
| 非持仓数 ≥ `effective_watchlist_min` | `applied` / `unchanged` | 与 AR-41 一致 |
| 低于下限且本次无变更 | `warn` | 含 `watchlist_non_held_count`、`watchlist_min_target`、`watchlist_below_min` |
| 低于下限但有过 apply（补池未满） | `partial` | 同上 |

移除防穿底仍仅允许理由含：`宏观回避`、`合计上限`、`超出上限，按评分保留`、`收盘弱票轮换`。

## 消费方

- **manifest** `watchlist_adjust_summary`：job_health / SQLite manifest 检索 `status` 为 `warn`/`partial`。
- **Feishu Executive**：收盘 `run_close` 在低于下限时 **异常** 行展示 `观察池 n/m（min_size …）`。
- **close_improvements**：低于下限时 **high**（不再与「未调整观察池」low 项重复）。

## Settings

无新增键；`watchlist.min_size`（默认 5）与 `portfolio.max_total_symbols` 仍经 `effective_watchlist_min` 折 cap。

## 验证

```bash
python3 -m pytest tests/test_ar63_watchlist_min_size_guard.py \
  tests/test_daily_run_watchlist_manager.py \
  tests/test_m7_quote_coverage_watchlist.py \
  tests/test_watchlist_adjust_manifest_schedule.py -q
```