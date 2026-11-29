# 数据与账本校验规划（摘录 · repo 镜像）

> 完整版在 Project Context `validation-roadmap-2026-10-19.md`。此处仅维护 **与 `main` 勾选同步** 的 open/done 清单（AR-51）。

## P0 — 交易日每轮

- [x] **06:50 precheck**：git、doctor、job_health、磁盘
- [x] **每标的 snapshot `run_data_audit`**（close 必 block）
- [x] **收盘 NAV reconcile**（`finance_close` / `reconcile_close_portfolio`）
- [x] **收盘后 job_health 写回** 与 manifest `exit` 一致 — AR-38 [#157](https://github.com/zjk1984/Agent-Reach/pull/157)

## P1 — 可见性（与 backlog §B 衔接）

| 校验项 | 状态 | 引用 |
|--------|------|------|
| 决策↔成交闭环（M5） | 已合 | [#125](https://github.com/zjk1984/Agent-Reach/pull/125) |
| 组合级 quote 覆盖率 | 已合（M7） | [#129](https://github.com/zjk1984/Agent-Reach/pull/129) |
| **PnL 双读** warning | 已合 | AR-36 [#155](https://github.com/zjk1984/Agent-Reach/pull/155) |
| 东财 fallback 显式 | 已合（M7） | [#129](https://github.com/zjk1984/Agent-Reach/pull/129) |
| intraday 审计策略 | 已合（M7） | [#129](https://github.com/zjk1984/Agent-Reach/pull/129) |

## P2 — 仍 open

- [ ] **SQLite 备份 checksum** — AR-44 [#163](https://github.com/zjk1984/Agent-Reach/pull/163)（与 [project-optimization-backlog.md](./project-optimization-backlog.md) §A 一致）