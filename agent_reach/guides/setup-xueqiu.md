# 雪球（Xueqiu）Cookie 配置与降级链

雪球行情、热股榜、热帖等接口需要浏览器登录态（`xq_a_token` 等 Cookie）。
与 Twitter / 小红书相同：**只用 Cookie-Editor 浏览器导出或本机浏览器提取，不支持 QR 扫码登录。**

## Cookie 加载降级链

Agent Reach 在 `agent_reach/channels/xueqiu.py` 中按以下顺序尝试建立会话（逐级降级）：

| 优先级 | 来源 | 能力 |
|--------|------|------|
| 1 | `~/.agent-reach/config.yaml` 的 `xueqiu_cookie` | 完整 API（行情、热股、热帖） |
| 1b | 环境变量 `XUEQIU_COOKIE`（与 config 同级，适合 Cloud / cron） | 同上 |
| 2 | 本机 Chrome 已登录雪球 + `configure --from-browser chrome` | 同上（需 rookiepy 或 browser_cookie3） |
| 3 | 访问 xueqiu.com 首页（仅 `acw_tc` 等防 DDoS Cookie） | **降级**：部分公开接口可用，热股/热帖通常失败 |

`agent-reach doctor` 在雪球渠道为 `[!]` 时会打印 **Cookie-Editor 导出步骤** 与上述降级链说明。

## 快速配置

### 方法一：Cookie-Editor（推荐，尤其是服务器）

1. 安装 [Cookie-Editor](https://chromewebstore.google.com/detail/cookie-editor/hlkenndednhfkekhgcdicdfddnkalmdm)
2. 在 Chrome 打开并登录 [xueqiu.com](https://xueqiu.com)
3. 扩展图标 → **Export** → **Header String**
4. 写入配置：

```yaml
# ~/.agent-reach/config.yaml
xueqiu_cookie: "xq_a_token=...; u=...; ..."
```

或（Cloud Agent）：

```bash
export XUEQIU_COOKIE='xq_a_token=...; u=...; ...'
```

5. 验证：

```bash
python3 -m agent_reach.cli doctor
```

### 方法二：本机浏览器一键提取

```bash
# 先在 Chrome 登录 xueqiu.com
python3 -m agent_reach.cli configure --from-browser chrome
python3 -m agent_reach.cli doctor
```

### 方法三：Playwright 网页登录（桌面）

```bash
python3 -m playwright install chromium   # 首次
python3 -m agent_reach.cli daily-run xueqiu login
python3 -m agent_reach.cli doctor
```

## 与 daily-run 的关系

- 周日 **下周预测** 会在 Cookie 异常时推送 🍪 预警卡（步骤与上文一致）
- `week_forecast` 下可配置 `xueqiu_cookie_max_age_days`（默认 6 天）等，见 `agent_reach/skill/references/finance.md`

## 常见问题

**Q: doctor 显示雪球可用但热股为空？**  
A: 公开行情探针可能通过，但缺少 `xq_a_token` 时热股/热帖仍会失败；按方法一重新导出完整 Header String。

**Q: Cloud Agent 没有浏览器？**  
A: 在本机用 Cookie-Editor 导出后设置 `XUEQIU_COOKIE` 或写入 config，勿使用 QR 登录。