# -*- coding: utf-8 -*-
"""Xueqiu cookie credential hints for doctor / guides (AR-47)."""

from __future__ import annotations

import os
from typing import Any, Optional

COOKIE_EDITOR_URL = (
    "https://chromewebstore.google.com/detail/cookie-editor/hlkenndednhfkekhgcdicdfddnkalmdm"
)
SETUP_GUIDE = "agent_reach/guides/setup-xueqiu.md"

# Cookie load priority (see channels/xueqiu.py `_ensure_cookies`):
#   config / env → live Chrome → homepage acw_tc only (degraded; hot APIs need xq_a_token)
DEGRADATION_CHAIN_BLURB = (
    "Cookie 降级链：① ~/.agent-reach/config.yaml 的 xueqiu_cookie"
    " 或环境变量 XUEQIU_COOKIE → ② 本机 Chrome 登录态（configure --from-browser）"
    " → ③ 仅 anti-DDoS 会话（无法拉热股/热帖，需 xq_a_token）"
)


def has_xq_a_token(cookie_str: str) -> bool:
    if not cookie_str:
        return False
    for pair in cookie_str.split(";"):
        pair = pair.strip()
        if pair.startswith("xq_a_token=") and len(pair) > len("xq_a_token="):
            return True
    return False


def credential_state(config=None) -> dict[str, Any]:
    """Summarize where Xueqiu credentials come from (for doctor messages)."""
    from agent_reach.config import Config

    cfg = config or Config()
    cookie_str = ""
    source = "none"
    raw_cfg = ""
    try:
        raw_cfg = str((cfg.data or {}).get("xueqiu_cookie") or "").strip()
    except Exception:
        raw_cfg = ""
    if raw_cfg:
        cookie_str = raw_cfg
        source = "config.yaml (xueqiu_cookie)"
    else:
        env = str(os.environ.get("XUEQIU_COOKIE") or "").strip()
        if env:
            cookie_str = env
            source = "env XUEQIU_COOKIE"
        else:
            via_get = str(cfg.get("xueqiu_cookie") or "").strip()
            if via_get:
                cookie_str = via_get
                source = "config or env"

    return {
        "configured": bool(cookie_str),
        "has_xq_a_token": has_xq_a_token(cookie_str),
        "source": source,
        "cookie_preview": (cookie_str[:48] + "…") if len(cookie_str) > 48 else cookie_str,
    }


def cookie_editor_steps(*, compact: bool = False) -> str:
    """Cookie-Editor export steps (align CLAUDE.md — no QR login)."""
    if compact:
        return (
            "Cookie-Editor：登录 xueqiu.com → 扩展 Export → Header String → "
            "写入 config.yaml 的 xueqiu_cookie 或 export XUEQIU_COOKIE=…"
        )
    return (
        "方法一（推荐，服务器 / Cloud）：Cookie-Editor 手动导出\n"
        f"  1. 安装 Cookie-Editor：{COOKIE_EDITOR_URL}\n"
        "  2. 在 Chrome 打开并登录 https://xueqiu.com\n"
        "  3. 点击扩展 → Export → Header String，复制整段 Cookie\n"
        "  4. 写入 ~/.agent-reach/config.yaml：\n"
        '     xueqiu_cookie: "xq_a_token=...; u=...; ..."\n'
        "     或：export XUEQIU_COOKIE='xq_a_token=...; ...'\n"
        "  5. 验证：python3 -m agent_reach.cli doctor\n\n"
        "方法二（本机已登录 Chrome）：\n"
        "  python3 -m agent_reach.cli configure --from-browser chrome\n\n"
        "方法三（桌面 headed 登录）：\n"
        "  python3 -m agent_reach.cli daily-run xueqiu login\n\n"
        f"降级链说明：{SETUP_GUIDE}"
    )


def doctor_warn_message(
    issue: str,
    cred: Optional[dict[str, Any]] = None,
    *,
    detail: str = "",
) -> str:
    """Build a doctor `check()` warn message with self-healing hints."""
    cred = cred or {"configured": False, "has_xq_a_token": False, "source": "none"}
    lines: list[str] = []

    if issue == "missing_cookie":
        lines.append(
            "雪球未配置登录 Cookie（xq_a_token）。行情/热股/热帖接口需要登录态，"
            "当前仅能使用有限的公开会话。"
        )
    elif issue == "missing_token":
        lines.append(
            "已配置 xueqiu_cookie 但缺少 xq_a_token 字段，Cookie 不完整或导出方式错误。"
        )
    elif issue == "empty_response":
        lines.append("雪球 API 响应为空（常见于 Cookie 失效或未登录）。")
    elif issue == "api_error":
        headline = f"雪球 API 连接失败：{detail}" if detail else "雪球 API 连接失败。"
        lines.append(headline)
    else:
        lines.append(detail or "雪球渠道需要检查 Cookie 登录态。")

    if cred.get("configured"):
        src = cred.get("source") or "unknown"
        token = "有 xq_a_token" if cred.get("has_xq_a_token") else "缺少 xq_a_token"
        lines.append(f"当前凭据：{src}（{token}）")
    else:
        lines.append(f"当前凭据：未配置（{DEGRADATION_CHAIN_BLURB}）")

    lines.append("")
    lines.append(cookie_editor_steps(compact=False))
    return "\n".join(lines)