# Intraday data audit (apply-only hard gate)

Prod default: `data_audit.intraday_block_on_audit_fail: false`.

| Path | Audit fail behavior |
|------|---------------------|
| **Scan / Feishu card** | Downgrade + ⚠️ 段；`verdict.blocked` 不因审计失败置真（`report_type: intraday`） |
| **Buy apply** | `intraday_audit_block_reason()` 在 `evaluate_trade` 买单支路；仅当 `intraday_block_on_audit_fail` 为真时硬挡 |
| **Sell / trim** | 审计不硬挡（`trade_side=sell`） |
| **audit_only 摘要** | 不调 `evaluate_trade`，无 apply 审计门 |

收盘 / 盘前等其它 `report_type` 仍可在 `compute_verdict` 对审计失败设置 `blocked=True`。

Settings 分轨：`block_on_audit_fail`（盘前推送等）、`close_block_on_audit_fail`（收盘）、`intraday_block_on_audit_fail`（盘中买单 apply）。