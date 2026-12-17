---
name: daily-run-harness-skills
description: >-
  Daily-run harness 自进化 skills 集合：verify、close_improve、data_audit、pnl_overview、
  skill_closure、experience、morning、intraday、run_guard。收盘/定时/周六/Agent 改代码后运行。
---

# Daily-run Harness Skills

与 `code_walk` 同模式：**结构化 findings → refine_after_job → effective_settings() 进化**。

| Job | 模块 | 触发 |
|-----|------|------|
| `verify` | `verify_harness.py` | 收盘 verify 偏差 |
| `close_improve` | `close_improve_harness.py` | 收盘 improvements |
| `data_audit` | `data_audit_harness.py` | 数据审计失败/警告 |
| `skill_closure` | `skill_closure_harness.py` | 周六 weekly improvements |
| `code_walk` | `code_walk_harness.py` | 代码走读 |
| `optimize` | `optimizer_harness.py` | `daily-run optimize --save` |
| `experience` | `experience_harness.py` | 收盘 `append_experience_entry` |
| `morning` | `morning_harness.py` | `run_morning()` |
| `intraday` | `intraday_harness.py` | schedule intraday / morning S2 scan |
| `run_guard` | `run_guard_harness.py` | dedupe/lock/失败 + 周六 schedule gaps |
| `rejected_strategies` | `rejected_strategies_harness.py` | 证伪策略 / filter blocked |
| `skill_gates` | `skill_gates_harness.py` | 周六 skill gate 失败 |
| `watchlist_adjust` | `watchlist_adjust_harness.py` | 收盘/早盘观察池 adjust |
| `forecast_calibrate` | `forecast_calibrate_harness.py` | 周日 forecast MSS/校准 |
| `pnl_overview` | `pnl_overview_harness.py` | 收盘 FIFO 已实现 + 浮动盈亏总览（深入见 `daily-run-pnl-overview` skill） |
| `pnl_target` | `pnl_target_harness.py` | 下一交易日总盈亏目标 + 达成奖励/未达处罚 |
| `finance_close` | `finance_close_harness.py` | 收盘 dsh-finance 对账/风控/variance bridge |
| `finance_ledger_prep` | `finance_ledger_prep_harness.py` | 收盘 journal-entry-prep（approval matrix / memo） |
| `finance_ledger` | `finance_ledger_harness.py` | 收盘 trade ledger 分录校验（journal-entry check） |
| `finance_variance` | `finance_variance_harness.py` | 周六 weekly 盈亏 waterfall（stock/cash bridge） |
| `finance_statements` | `finance_statements_harness.py` | 周六 weekly 三表骨架（损益/资产负债/现金流） |
| `finance_research` | `finance_research_harness.py` | 周六/周日 structured research workflow（sources/queries/gaps） |
| `finance_close_plan` | `finance_close_plan_harness.py` | 周六 T+1~T+5 下周 close 日历 |
| `expert_consensus` | `expert_consensus_harness.py` | 收盘/早盘/盘中 Team-First 专家共识 → policy/playbook |
| `expert_consensus_weekly` | `expert_consensus_weekly_harness.py` | 周六汇总本周 expert_consensus audit → 周度 policy |
| `midday` | `midday_harness.py` | 午盘 12:30 轻分析（`schedule run midday`，无独立顶层 CLI 子命令） |
| `watchlist_intel` | `watchlist_intel_harness.py` | 收盘观察池情报增强（`watchlist.*` 配置门控，非 `harness.jobs`） |
| `xueqiu_hit` | `xueqiu_hit_harness.py` | 收盘雪球（xueqiu）信号命中率结算 |
| `sell_rules_whatif` | `sell_rules_whatif_harness.py` | 周六 weekly 卖出规则 what-if 回测 |
| `intraday_friction` | `intraday_friction_harness.py` | 周六 weekly 汇总本周盘中摩擦惩罚阻断 |
| `intraday_sell` | `intraday_sell_harness.py` | 周六 weekly 汇总本周盘中卖出决策 |
| `harness_threshold` | `harness_evolution_optimizers.py` | 周六 weekly LLM 阈值调优（DeepSeek/Groq/OpenAI，否则规则 planner） |
| `industry_funnel` | `berkshire/industry_funnel_harness.py` | 周六 weekly 行业漏斗精选 → playbook/plan |

## 收盘自动

`run_close()` → `run_close_harness_refinements()` 依次 refine verify / close_improve / data_audit / **pnl_overview** / **pnl_target** / **finance_close** / **finance_ledger_prep** / **finance_ledger** / **expert_consensus** / **watchlist_adjust** / **watchlist_intel** / **xueqiu_hit**；

**工作日子集（AR-46）**：`harness.close_subset.enabled=true` 时，周一至周五仅跑 `weekday_steps`（默认 verify/data_audit/pnl_* / close_layer_a），并跳过 `close_layer_b`；**周六** `saturday_full` 仍跑全量 harness。手动：`run_close_harness.py --subset auto|full|subset`。
`append_experience_entry()` → experience harness（harness 模式下 rules 同步进 memory/policy）；
随后 `run_close_layer_a_refinement()` 只写入组合盈亏等 residual。

## 定时任务

`run_scheduled()` 在 dedupe/lock/失败时写 run_guard harness；morning/intraday/**midday** 成功后写对应 job harness。

**forecast 去重**：`forecast_calibrate` 开启时，`forecast` layer_a 只写 Kronos 偏强/偏弱。

## 静态 JSON 迁移

```bash
python3 -m agent_reach.cli daily-run harness migrate-settings --dry-run
python3 -m agent_reach.cli daily-run harness migrate-settings
```

## P2 合并

**experience 三轨合并**（`experience.harness_consolidate: true`）：
- harness 模式：`experience.jsonl` 只存 metadata（`rules=[]`, `rules_in_harness=true`），不再写 `rules_summary.json`
- 规则读取走 `load_experience_rules()` → harness memory

**weekly 去重**：
- `skill_closure` / `run_guard` 开启时，`weekly` layer_a 只写 PnL / experience_snippets / applied_config
- 周六顺序：`apply_weekly_skill_closure` → `run_weekly_harness_refinements`（**finance_variance** / **finance_statements** / **finance_research** / **finance_close_plan** / **expert_consensus_weekly** / **sell_rules_whatif** / **intraday_friction** / **intraday_sell** / **harness_threshold** / **industry_funnel** / run_guard）→ `run_weekly_layer_a_refinement`
- 周日 forecast：`run_forecast_harness_refinements` 在 `forecast_calibrate` 后可再跑 **finance_research**（`finance_research.run_on_forecast`）

## 手动运行

```bash
# 收盘 verify smoke（默认只跑 verify；传 improvements/audit/portfolio_summary 等 kwargs 才会跑 close_improve/data_audit）
python3 .cursor/skills/daily-run-harness-skills/scripts/run_close_harness.py --json

# 盈亏总览 harness
python3 .cursor/skills/daily-run-pnl-overview/scripts/run_pnl_harness.py --json

# 代码走读
python3 .cursor/skills/daily-run-code-walk/scripts/run_walk.py
```

## Harness 模式下 weekly JSON 写回

`apply_settings_from_improvements()` 在 `threshold_evolution_mode: harness` 时**跳过 JSON 写回**，改由 `skill_closure` job 写入 harness。

## LLM 分层（稳妥方案）

| 层 | 机制 | DeepSeek | 适用 job |
|----|------|----------|----------|
| Layer A | `refine_after_job` 规则写入 | ❌ | 全部（含 morning/intraday） |
| Layer B | `refine_after_job_llm` | ✅ 可选 | close / weekly / forecast |
| Summarize | `refine_after_job_llm_summarize` | ✅ 可选 | **仅** skill_closure、code_walk |

- Layer B：`use_llm_review: true` 时审查门控也走 DeepSeek；无 key 时规则兜底。
- Summarize：Layer A 成功后追加综合 edits；**禁止** morning/intraday；无 key 时 skip（不重复写 Layer A）。
- 周六 `sync_canonical_skill_to_local()` 同步 canonical skill 至 `~/.agents/skills/` **并**从 `agent_reach/skill/cursor/daily-run-*` 复制（SKILL.md + `scripts/` + `references/`）至 `~/.cursor/skills/`（仓库内 `.cursor/skills/` 仅为指向 canonical 的符号链接）。
- 高频 job 的 Layer A **保持确定性**，不改为 LLM。

```json
"harness": {
  "llm_refine": {
    "enabled": true,
    "provider": "deepseek",
    "use_llm_review": true,
    "summarize_enabled": true,
    "summarize_jobs": ["skill_closure", "code_walk"],
    "summarize_cooldown_hours": 24,
    "jobs": { "close": true, "weekly": true, "forecast": true }
  }
}
```

## 配置

`harness.jobs` 完整开关列表（含 `midday` / finance_* / `sell_rules_whatif` 等，随 job 增多持续变化）以
`config/daily_run_settings.json` 为准，不要照抄下面这个精简示例；示例仅演示形状：

```json
"harness": { "jobs": { "verify": true, "close_improve": true, "data_audit": true, "pnl_overview": true, "skill_closure": true, "optimize": true, "experience": true, "morning": true, "midday": true, "intraday": true, "run_guard": true } },
"pnl_overview": { "harness_evolve": true },
"pnl_target": { "enabled": true, "harness_evolve": true, "base_target_pct": 0.5 },
"close_improvements": { "harness_evolve": true },
"data_audit": { "harness_evolve": true },
"optimizer": { "harness_evolve": true },
"experience": { "harness_evolve": true, "harness_consolidate": true },
"schedule": { "guard": { "harness_evolve": true } }
```

## P3/P4 运维

### Apply gate（rule-evolve / memory-gate 模式）

| 开关 | 行为 |
|------|------|
| `apply_gate.enabled` | 启用 verify-before-apply（默认 true） |
| `apply_gate.block_policy_on_audit_fail` | 审计未通过时不写入 `policy`（memory/plan/playbook 仍写） |
| `apply_gate.block_policy_on_structured_incomplete` | 结构化复核未完成时不写 `policy` |
| `injection.max_per_kind_per_job` | 单次 refine 每 kind 最多写入条数（默认 8） |
| `injection.max_overlay_claims` | runtime overlay 最多采纳 3 条 harness 声明 |
| `injection.max_overlay_chars` | overlay 扫描总字符上限（默认 1200） |

审计轨迹：`~/.agent-reach/daily_run/harness/apply_audit.jsonl`；Feishu harness 卡展示 verification_signals / 门控拦截。

`apply_audit.jsonl` / `refinements.jsonl` / `overlay_diff.jsonl` / `memory_diff.jsonl` 均经 `jsonl_log.append_jsonl_capped()` 写入：超过 2MB 后自动截断为最近 2000 行，避免像 snapshot 之外的审计日志无限增长（曾观察到 `overlay_diff.jsonl` 达两位数 MB）。

### 改前快照 + Layer B Admission（dsh-guard / self-evolving）

| 能力 | 说明 |
|------|------|
| `snapshots.enabled` | 每次 refine 前写入 `harness/snapshots/*.json`（默认保留 20 份） |
| `layer_b_admission.enabled` | Layer B / summarize 应用前过滤危险 edits（阈值漂移、超长、过多条数） |
| claim 决策 | overlay 扫描输出 `adopted` / `verify` / `ignored` 写入 `injection_gate.claims` |

```bash
python3 -m agent_reach.cli daily-run harness list-snapshots
python3 -m agent_reach.cli daily-run harness restore-snapshot --path ~/.agent-reach/daily_run/harness/snapshots/....json
```

### 分支隔离目录回收（branch_overlay GC）

`harness/branches/<slug>/` 在 `branch_overlay.enabled` 时按 git 分支隔离 harness 状态，但**分支合并/删除后从不自动清理**——放着会无限增长（曾观察到累计 MB 级残留，含已不存在分支的目录）。

```bash
python3 -m agent_reach.cli daily-run harness gc-branches --dry-run --json
python3 -m agent_reach.cli daily-run harness gc-branches   # 实际删除
```

只清理 `git branch -a` 找不到对应分支、且目录 mtime 超过 `--min-age-days`（默认 3 天）的目录；`detached` 恒不清理。建议周六 weekly 收尾或本地 cron 里定期跑一次。

```json
"harness": {
  "snapshots": { "enabled": true, "max_keep": 20 },
  "layer_b_admission": {
    "enabled": true,
    "max_edits": 8,
    "max_score_drift": 15,
    "max_ratio_drift": 0.25
  },
  "forge_gates": {
    "enabled": true,
    "pnl_target": { "max_target_pct": 3.0, "max_target_cny": 50000 },
    "forecast_calibrate": { "use_week_forecast_bounds": true }
  },
  "weekly_narrative": {
    "enabled": true,
    "append_to_weekly_card": true,
    "audit_days": 7
  }
}
```

### Forge 数值门控 + 周度叙事（dsh-forge / period-report）

| 能力 | 说明 |
|------|------|
| `forge_gates.enabled` | `pnl_target` / `forecast_calibrate` refine 前校验 domain 数值 |
| `forge_gates.pnl_target.max_target_pct` | 下一日目标盈亏占比上限（默认 3%） |
| `forge_gates.pnl_target.max_target_cny` | 下一日目标盈亏绝对值上限（默认 50000） |
| `weekly_narrative.enabled` | 周六 harness 卡追加本周 apply_audit 聚合叙事 |
| `weekly_narrative.append_to_weekly_card` | 嵌入 weekly Feishu harness 卡（默认 true） |

- Forge 失败：`apply_skill_refinement` 返回 `reason=forge_gate_failed`，不写 harness。
- 周度叙事：统计 audit 事件数、变更项、gate 拦截、Layer B 拒绝、job 分布。

### 运行时 Claim  enforcement + 统一审计（round 4）

| 开关 | 行为 |
|------|------|
| `injection.enforce_claim_decisions` | runtime overlay 仅采纳 `adopted` 声明；含「假设/待验证/TODO」的 `verify` 声明不生效 |
| `apply_audit.jsonl` | 记录 Layer A/B/summarize 的 applied / skipped（forge、admission 拒绝） |

- Forge / Layer B 拒绝也会写入 audit，周六周度叙事会统计 `forge_blocks` 与 `layer_b_skips`。

### dsh-finance + dsh-rigorquant 移植（方案 2）

| 来源 | Agent Reach 模块 | 行为 |
|------|------------------|------|
| `dsh-finance` portfolio_risk / reconcile / variance_bridge | `harness_finance.py` + `finance_close_harness.py` | 收盘组合风控、净值对账、variance bridge → harness memory/policy |
| `dsh-finance` journal-entry check | `harness_finance.py` + `finance_ledger_harness.py` | trade ledger 分录平衡（amount vs shares×price、买卖借贷、cost_basis / trade_cash_flow） |
| `dsh-finance` journal-entry-prep | `harness_finance.py` + `finance_ledger_prep_harness.py` | approval matrix、material buy memo、preparer/approver 分离 |
| `dsh-finance` reconciliation snapshot | `harness_finance.py` + `finance_close_harness.py` | 收盘未平项账龄 / stale / sign-off readiness |
| `dsh-finance` financial-statements | `harness_finance.py` + `finance_statements_harness.py` | 周六 weekly 三表 + materiality tie-out |
| `dsh-finance` finance_research_workflow | `harness_finance.py` + `finance_research_harness.py` | sources/queries/evidence_gaps → harness plan |
| `dsh-rigorquant` 四重校验电池 | `harness_rigor_check.py` | closure / invariant / boundary / evidence；默认仅 **optimize** 失败时 block refine |
| `dsh-rigorquant` study.json schema | `harness_rigor_schema.py` + `harness_study_registry.py` | optimize 试验登记到 `study_registry.json` |
| `dsh-memory-evolve` git 分支感知 | `harness_git.py` | 非 main 分支 harness 状态隔离到 `harness/branches/<slug>/` |
| `dsh-context-doctor` 去重 | `harness_context_doctor.py` | Layer A apply 前按相似度剔除重复 memory/policy/playbook/plan |
| `dsh-context-doctor` 冲突检测 | `harness_context_doctor.py` | policy 偏防御 vs playbook 激进等跨 kind 冲突拦截 |
| Team-First 8 专家 / MSS 插件 | `harness_experts.py` + `expert_consensus_harness.py` | 共识/冲突/MSS drift/identifier block → harness policy/playbook |
| forge 扩展 | `harness_forge_gates.py` | 新增 `finance_close`、`finance_ledger`、`optimize` 数值 sanity |

```json
"finance_close": {
  "enabled": true,
  "harness_evolve": true,
  "max_position_pct": 35,
  "min_cash_pct": 5
},
"harness": {
  "rigor_check": {
    "enabled": true,
    "block_on_fail": { "optimize": true },
    "jobs": { "finance_close": true, "finance_ledger": true, "optimize": true }
  },
  "jobs": { "finance_close": true, "finance_ledger": true }
}
```

- `finance_close` 对账/bridge 失败仍会写入 playbook（rigor 仅记录，不 block）。
- `optimize` rigor 或 forge 失败 → `reason=rigor_check_failed` / `forge_gate_failed`，不写 harness。

**周六 weekly 扩展（dsh-finance variance-analysis / close-management）**

| Job | 模块 | 行为 |
|-----|------|------|
| `finance_variance` | `finance_variance_harness.py` | 周盈亏 stock/cash bridge + materiality → harness |
| `finance_close_plan` | `finance_close_plan_harness.py` | T+1~T+5 下周 close 任务日历（manifest/skill gates/blockers） |

```json
"finance_variance": {
  "enabled": true,
  "variance_materiality_cny": 1000,
  "percent_materiality": 1.0
},
"finance_statements": {
  "enabled": true,
  "materiality_cny": 1000,
  "tie_tolerance_cny": 5.0
},
"finance_reconcile": {
  "stale_days": 3,
  "materiality_cny": 500
},
"harness": {
  "context_doctor": {
    "enabled": true,
    "similarity_threshold": 0.86
  },
  "rigor_schema": {
    "enabled": true,
    "jobs": ["optimize"]
  },
  "branch_overlay": {
    "enabled": true,
    "use_root_for_main": true
  },
  "study_registry": {
    "enabled": true,
    "jobs": ["optimize", "backtest"]
  }
}
```

### Feishu Harness 摘要卡

| 开关 | 行为 |
|------|------|
| `push_summary_on_close` | 收盘 harness 跑完 → 嵌入主复盘卡 |
| `push_summary_on_weekly` | 周六 Layer B 后 → 追加 harness 卡 |
| `push_summary_on_forecast` | 周日 forecast harness 后 → 追加 harness 卡 |
| `push_summary_on_morning` | 早盘 harness → 嵌入主卡（默认跟随 close） |
| `push_summary_on_intraday` | 盘中 harness → 追加卡（默认 **关**，避免高频刷屏） |
| `push_harness_errors_on_feishu` | harness 异常 → 独立红色卡或嵌入摘要 |
| `push_rollback_on_feishu` | 坏交易回滚 → 未嵌入主卡时独立红色通知 |

### 坏交易自动回滚

```json
"harness": {
  "auto_rollback_on_bad_trade": true,
  "bad_trade_pnl_pct": -1.0,
  "bad_trade_weekly_pnl_pct": -2.0
}
```

- **收盘**：`daily_pnl_pct ≤ bad_trade_pnl_pct` 时，回滚本次 session 全部 refine（含 verify/close_improve/data_audit/experience/layer_a/layer_b）
- **周报**：`weekly_pnl_pct ≤ bad_trade_weekly_pnl_pct` 时回滚 weekly session refine
- **预测**：无 PnL 阈值，不触发回滚

### Overlay 与配置同步

```bash
python3 -m agent_reach.cli daily-run harness show --overlay
python3 -m agent_reach.cli daily-run harness sync-settings --dry-run
python3 -m agent_reach.cli daily-run harness sync-settings
```

`sync-settings` 从 repo 默认补齐缺失的 harness 键（不覆盖已有用户值）。

## 测试

```bash
# p1-p14（新增 job 通常落在下一个空闲编号，跑全部分区避免漏测）
python3 -m pytest tests/test_daily_run_harness_p*.py tests/test_daily_run_harness_policy.py -q
```

### 测试隔离（统一 monkeypatch，避免读真实生产状态）

`tests/conftest.py` 里的 `isolate_daily_run_state`（**autouse**，对全部测试生效）统一把
harness 落盘路径重定向到 `tmp_path`：

- 只需要 patch `agent_reach.daily_run.harness_git.resolve_harness_paths` /
  `resolve_harness_state_path` / `_harness_root` 这三个函数即可——`harness.py` 的
  `harness_dir()` / `_state_path()` / `_refinements_path()`、`harness_apply_gate.py` 的
  `_audit_path()`、`context_layers.py` 的 `_harness_root()` 全部在函数体内 `from
  agent_reach.daily_run.harness_git import ...`（每次调用现取），patch 这三个源头即可级联生效，
  不需要逐个测试文件写 `harness_tmp` fixture。
- 同时把 `trade_ledger.jsonl`（`default_ledger_path`，在 `portfolio_manager.py` /
  `realized_pnl.py` / `weekly_report.py` 三处都有**模块级** `from ... import` 冻结引用，三处都要
  单独 patch）和 `daily_trade_state.json` 重定向到 `tmp_path`。

**这解决的真实 bug**：这台机器同时跑真实 cron（daily-run）和测试，`harness_state.json` /
`trade_ledger.jsonl` 会被 cron 并发修改。之前很多测试没做任何隔离，直接读了这些真实文件：

- `test_intraday_narrative_includes_context_trace`、`test_daily_run_pnl_target.py` 两个用例：
  读到真实 harness 已进化的 `pnl_target.base_target_pct` 等值，断言随时间漂移，偶发失败。
- `test_daily_run_portfolio_manager.py::test_buy_from_watchlist` 等：`pnl_buy_block_reason()`
  重放真实 `trade_ledger.jsonl` 的连亏/胜率，导致 buy 决策依机器当天真实交易而变。
- `test_daily_run_harness_policy.py` 里几个 `apply_harness_policy_overlay()` 用例：只在内存里
  造了 `HarnessState`，忘记 `save_harness(state)` 落盘——`apply_harness_policy_overlay` 内部会
  重新 `load_harness()`，之前全靠真实磁盘状态凑巧匹配断言，隔离后必须显式 `save_harness(state)`。
- `test_daily_run_sell_rules_whatif.py` 里 `threshold_evolution_mode: harness` 的用例：深亏
  cover 检查会读真实 ledger 里"其他仓位/历史已实现盈利"来算 `coverable`；干净环境下 `coverable=0`
  必然 block。测试真正要验的是 macro_veto 信号，应显式传
  `harness_runtime.deep_loss_policy.cover_ratio=0` 绕开 cover 检查，而不是依赖真实盈利数据。

**新写 harness-evolution 相关测试时**：如果要断言某个 harness-evolved 值（`macro_veto` /
`aggressive_entry` / `deep_loss_policy` / `position_policy` / `pnl_target` 等），优先用
`settings["harness_runtime"][xxx_policy]` 直接注入期望值（多数 `_position_policy()` /
`_deep_loss_policy()` 风格的函数都会优先读这个，不走磁盘），或显式 `harness["threshold_modes"]
= {"key": "fixed"}` + `thresholds.key = value` 强制走 fixed 模式；只有确实要测「从
`HarnessState` 到 effective 值」的转换逻辑时才应该 `save_harness(state)` 后再调
`effective_settings()` / `apply_harness_policy_overlay()`。
