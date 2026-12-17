# 项目优化 backlog（2026-10-20 · 持有人确认自治排期）

> 原则：**可靠 → 执行/trace → 观察池/数据 → 策略 → 可视化**；小 PR、pytest、milestone 通知。
>
> **Repo 镜像（AR-51 · 2026-11-29）：** 与 `main` 已交付能力同步；细项 tracker 见 Project Context `project-optimization-backlog-2026-10-20.md`。

---

## 执行中 / 近期 milestone

| ID | 内容 | Milestone |
|----|------|-----------|
| M8 | D1 空报价重试 + quote errors 落 manifest | 核心重试在 `data_router` / `quote_fetch`；**manifest 落盘** → AR-54 |
| M7 | 校验包：组合 coverage 警告、东财 fallback 标记、intraday audit 仅 apply 硬挡 | **已合 main** · [#129](https://github.com/zjk1984/Agent-Reach/pull/129) |
| M7b | **观察池 P0**：候选 batch 拉价、close 补池、min_size 防清空、adjust 摘要 | largely 已合（#126/#129 等） |
| M4 | lean profile：关 findskills、berkshire pulse 降 weekly | **已合 main** · [#147](https://github.com/zjk1984/Agent-Reach/pull/147) · `config/profiles/fund_lean.json` |
| — | 追查 10/19 18:34 观察池清空 | #126 防清空已合 |

---

## A. 运维与 cron（40%）

- [x] morning **08:05 一次补跑** — `morning_catchup` + cron `5 8` · AR-37 [#156](https://github.com/zjk1984/Agent-Reach/pull/156)
- [x] precheck **06:55 报价探针** WARN — `scripts/ops-quote-probe.sh` · AR-34 [#154](https://github.com/zjk1984/Agent-Reach/pull/154)
- [x] close **job_health 续跑** 与 manifest exit 一致性 pytest — AR-38 [#157](https://github.com/zjk1984/Agent-Reach/pull/157)
- [x] Private Worker / cron **错开整点**（08:00:30）— AR-40 [#159](https://github.com/zjk1984/Agent-Reach/pull/159) · 见 `agent_reach/skill/daily_run/references/schedule-ops.md`
- [ ] SQLite + portfolio **周备份 checksum**（P2 校验规划）— AR-44 [#163](https://github.com/zjk1984/Agent-Reach/pull/163) open
- [x] 60s native 失败 **不拖累** morning doctor 解读 — AR-42 [#161](https://github.com/zjk1984/Agent-Reach/pull/161)

---

## B. 执行与 trust（30%）

- [x] M5 decision↔closure — [#125](https://github.com/zjk1984/Agent-Reach/pull/125)
- [x] 飞书 **Executive 块** — `executive_block.py` · AR-39 [#158](https://github.com/zjk1984/Agent-Reach/pull/158)
- [x] 收盘摘要 **verdict 一行表**（close_cards）— AR-35 [#152](https://github.com/zjk1984/Agent-Reach/pull/152)
- [x] playbook **require_morning_handoff 降级**：morning FAIL 时用 **昨日 close handoff**（`morning_handoff_close_fallback`，非默认）— AR-33 [#153](https://github.com/zjk1984/Agent-Reach/pull/153)
- [x] ledger vs portfolio **PnL 双读 warning**（finance_variance 必显）— AR-36 [#155](https://github.com/zjk1984/Agent-Reach/pull/155)

---

## C. 观察池与扫描（15% · 持有人：埋伏潜力，少追热点）

- [x] P0 候选拉价 / audit 解耦 / min 保底 — M7/M7b · [#129](https://github.com/zjk1984/Agent-Reach/pull/129) · [#126](https://github.com/zjk1984/Agent-Reach/pull/126)
- [x] **M9 W1** 降热点配置 — `config/profiles/fund_ambush_watchlist.json` · AR-13 [#127](https://github.com/zjk1984/Agent-Reach/pull/127)
- [x] **M10 W2** `watchlist_potential_score` — AR-12 [#130](https://github.com/zjk1984/Agent-Reach/pull/130)
- [ ] P1 sector 分散 cap + intraday 卡 **潜力一行** — AR-45 [#166](https://github.com/zjk1984/Agent-Reach/pull/166) open
- [x] `watchlist_adjust` **失败/成功均写 manifest** — AR-41 [#160](https://github.com/zjk1984/Agent-Reach/pull/160)
- [x] **M11** 周六 T+3/T+5 观察池超额 digest — AR-5 [#150](https://github.com/zjk1984/Agent-Reach/pull/150)

---

## D. 数据链（10%）

- [x] 东财/雪球/AkShare **fallback 标记**（M7 广度等）— [#129](https://github.com/zjk1984/Agent-Reach/pull/129)
- [ ] xueqiu cookie **降级链** 文档 + doctor 自愈提示 — AR-47 [#168](https://github.com/zjk1984/Agent-Reach/pull/168) open
- [ ] akshare technicals 失败 **不拖 coverage**（与 D1 分离指标）— AR-48 [#165](https://github.com/zjk1984/Agent-Reach/pull/165) open
- [ ] hot_news **公网 60s 优先**，本地 8787 optional — AR-49 [#167](https://github.com/zjk1984/Agent-Reach/pull/167) open

---

## E. 策略 / harness（仅周六或 FAIL 触发）

- [ ] MSS spread / optimize **制度化**（Phase C 路线图）
- [ ] harness **close 子集**跑，减收盘时长 — AR-46 [#164](https://github.com/zjk1984/Agent-Reach/pull/164) open
- [ ] rejected_strategies / whatif **weekly only** — AR-52
- [ ] 10 月类 **SMART gate** pytest 固化 — AR-50

---

## F. 工程减负（背景）

- [ ] `prime-agent/` **移出主 repo**
- [ ] skill **单源** `agent_reach/skill` — AR-53
- [ ] 废弃 draft PR #96 等 **清理或合**

---

## 明确不做（除非持有人改口）

- 券商自动对账、双源 tick 验真
- 收盘 8 卡压成 1 卡（飞书 trust）
- 新策略大改 / 无 FAIL 的大屏公网
- 广泛扫 GitHub（问题触发制）

---

## 校验衔接（摘录）

与 [validation-roadmap 摘录](./validation-roadmap.md) 对齐的 **main 已交付** 项：

- [x] **收盘后 job_health 写回** 与 manifest `exit` 一致 — AR-38 · `tests/test_job_health_manifest_exit.py`
- [x] **PnL 双读**（portfolio vs ledger warning）— AR-36 · `tests/test_daily_run_ledger_pnl_dual_read.py`