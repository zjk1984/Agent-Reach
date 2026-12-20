# -*- coding: utf-8 -*-
"""Weibo — read-only public HTTP (hot topics, search, comments). No login."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from typing import Any, Optional

from .base import Channel
from ._public_envelope import channel_envelope, structured_error

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
_DEFAULT_TIMEOUT = 10
_CHECK_TIMEOUT = 5
_HOT_URL = "https://weibo.com/ajax/side/hotSearch"
_M_BASE = "https://m.weibo.cn"


def _timeout_seconds(config: Optional[dict[str, Any]], *, check: bool = False) -> int:
    if not config:
        return _CHECK_TIMEOUT if check else _DEFAULT_TIMEOUT
    raw = config.get("weibo_timeout") or config.get("weibo_http_timeout")
    try:
        val = int(raw)
        return max(1, min(val, 60))
    except (TypeError, ValueError):
        return _CHECK_TIMEOUT if check else _DEFAULT_TIMEOUT


def _get_json(url: str, *, timeout: int) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _status_id_from_url(url: str) -> Optional[str]:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.netloc or "").lower()
    if "weibo.com" not in host and "weibo.cn" not in host:
        return None
    path = parsed.path.strip("/")
    m = re.search(r"(?:detail/)?(\d{10,})$", path.split("/")[-1] if "/" in path else path)
    if m:
        return m.group(1)
    parts = [p for p in path.split("/") if p.isdigit() and len(p) >= 10]
    return parts[0] if parts else None


class WeiboChannel(Channel):
    name = "weibo"
    description = "微博热搜、搜索与评论（公开接口，无需登录）"
    backends = ["Weibo public HTTP"]
    tier = 0

    def can_handle(self, url: str) -> bool:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.netloc or "").lower()
        return (
            "weibo.com" in host
            or "weibo.cn" in host
            or host.endswith("t.cn")
        )

    def check(self, config=None):
        timeout = _timeout_seconds(config, check=True)
        try:
            data = _get_json(_HOT_URL, timeout=timeout)
            if isinstance(data, dict) and data.get("error"):
                raise RuntimeError(data.get("error"))
            self.active_backend = self.backends[0]
            return "ok", "公开热搜接口可达（trending / search / comments）"
        except Exception as exc:
            self.active_backend = None
            return "warn", f"微博公开接口暂不可达（可能需要代理）：{exc}"

    def trending(self, limit: int = 20, config=None) -> dict[str, Any]:
        timeout = _timeout_seconds(config)
        try:
            data = _get_json(_HOT_URL, timeout=timeout)
            realtime = (data.get("data") or {}).get("realtime") or []
            items: list[dict[str, Any]] = []
            for rank, row in enumerate(realtime[: max(1, limit)], start=1):
                if not isinstance(row, dict):
                    continue
                word = str(row.get("word") or row.get("note") or "").strip()
                if not word:
                    continue
                scheme = str(row.get("word_scheme") or row.get("url") or "").strip()
                url = scheme if scheme.startswith("http") else f"https://s.weibo.com/weibo?q={urllib.parse.quote(word)}"
                items.append(
                    {
                        "title": word,
                        "url": url,
                        "rank": rank,
                        "snippet": str(row.get("note") or row.get("label_name") or "")[:200],
                    }
                )
            return channel_envelope(self.name, items)
        except Exception as exc:
            return channel_envelope(
                self.name,
                [],
                error=structured_error("fetch_failed", str(exc)),
            )

    def search(self, query: str, limit: int = 10, config=None) -> dict[str, Any]:
        q = (query or "").strip()
        if not q:
            return channel_envelope(
                self.name,
                [],
                error=structured_error("invalid_query", "search query is empty"),
            )
        timeout = _timeout_seconds(config)
        containerid = f"100103type=1&q={q}"
        url = (
            f"{_M_BASE}/api/container/getIndex?"
            + urllib.parse.urlencode({"containerid": containerid})
        )
        try:
            data = _get_json(url, timeout=timeout)
            cards = (data.get("data") or {}).get("cards") or []
            items: list[dict[str, Any]] = []
            rank = 0

            def _append_mblog(mblog: dict) -> bool:
                nonlocal rank
                text = re.sub(r"<[^>]+>", "", str(mblog.get("text") or "")).strip()
                mid = str(mblog.get("id") or "")
                user = (mblog.get("user") or {}).get("screen_name") or ""
                title = (text[:80] or mid).strip()
                if not title:
                    return False
                rank += 1
                uid = (mblog.get("user") or {}).get("id") or ""
                post_url = f"https://weibo.com/{uid}/{mid}" if mid and uid else f"https://m.weibo.cn/detail/{mid}"
                items.append(
                    {
                        "title": title,
                        "url": post_url,
                        "rank": rank,
                        "snippet": f"@{user} {text[:200]}".strip(),
                    }
                )
                return rank >= limit

            for card in cards:
                if not isinstance(card, dict):
                    continue
                if isinstance(card.get("mblog"), dict) and _append_mblog(card["mblog"]):
                    break
                for group in card.get("card_group") or []:
                    if not isinstance(group, dict):
                        continue
                    mblog = group.get("mblog")
                    if isinstance(mblog, dict) and _append_mblog(mblog):
                        break
                else:
                    continue
                break
            return channel_envelope(self.name, items)
        except Exception as exc:
            return channel_envelope(
                self.name,
                [],
                error=structured_error("fetch_failed", str(exc), query=q),
            )

    def comments(self, post_url: str, limit: int = 20, config=None) -> dict[str, Any]:
        sid = _status_id_from_url(post_url)
        if not sid:
            return channel_envelope(
                self.name,
                [],
                error=structured_error("invalid_url", "could not parse weibo post id", url=post_url),
            )
        timeout = _timeout_seconds(config)
        api = f"{_M_BASE}/api/comments/show?id={sid}"
        try:
            data = _get_json(api, timeout=timeout)
            rows = (data.get("data") or {}).get("data") or []
            items: list[dict[str, Any]] = []
            for rank, row in enumerate(rows[: max(1, limit)], start=1):
                if not isinstance(row, dict):
                    continue
                text = re.sub(r"<[^>]+>", "", str(row.get("text") or "")).strip()
                user = (row.get("user") or {}).get("screen_name") or ""
                title = f"@{user}" if user else f"comment-{rank}"
                items.append(
                    {
                        "title": title,
                        "url": post_url,
                        "rank": rank,
                        "snippet": text[:300],
                    }
                )
            return channel_envelope(self.name, items)
        except Exception as exc:
            return channel_envelope(
                self.name,
                [],
                error=structured_error("fetch_failed", str(exc), post_id=sid),
            )