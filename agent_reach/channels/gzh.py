# -*- coding: utf-8 -*-
"""WeChat official accounts (公众号) — read-only Sogou Weixin search. No login."""

from __future__ import annotations

import html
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
_SEARCH_BASE = "https://weixin.sogou.com/weixin"
_DEFAULT_TIMEOUT = 15
_CHECK_TIMEOUT = 5
_PROBE_QUERY = "财经"


def _timeout_seconds(config: Optional[dict[str, Any]], *, check: bool = False) -> int:
    if not config:
        return _CHECK_TIMEOUT if check else _DEFAULT_TIMEOUT
    raw = config.get("gzh_timeout") or config.get("gzh_http_timeout")
    try:
        val = int(raw)
        return max(1, min(val, 60))
    except (TypeError, ValueError):
        return _CHECK_TIMEOUT if check else _DEFAULT_TIMEOUT


def _fetch_text(url: str, *, timeout: int) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _build_search_url(query: str, *, page: int = 1) -> str:
    params = {"type": "2", "query": query, "ie": "utf8", "s_from": "input", "page": str(page)}
    return f"{_SEARCH_BASE}?{urllib.parse.urlencode(params)}"


def _parse_search_html(body: str, *, limit: int) -> list[dict[str, str]]:
    """Parse Sogou Weixin article search HTML into rows."""
    items: list[dict[str, str]] = []
    blocks = re.split(r'<div class="txt-box">', body)
    for block in blocks[1:]:
        title_m = re.search(
            r'<h3>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
            block,
            flags=re.S,
        )
        if not title_m:
            continue
        href = html.unescape(title_m.group(1).strip())
        title = re.sub(r"<[^>]+>", "", title_m.group(2))
        title = html.unescape(title).strip()
        snippet_m = re.search(r'<p class="txt-info[^"]*">\s*(.*?)\s*</p>', block, flags=re.S)
        snippet = ""
        if snippet_m:
            snippet = re.sub(r"<[^>]+>", "", snippet_m.group(1))
            snippet = html.unescape(snippet).strip()
        if href.startswith("/"):
            href = f"https://weixin.sogou.com{href}"
        if not title:
            continue
        items.append({"title": title, "url": href, "snippet": snippet})
        if len(items) >= limit:
            break
    return items


class GzhChannel(Channel):
    name = "gzh"
    description = "微信公众号文章搜索（搜狗公开页，无需登录）"
    backends = ["Sogou Weixin search (public HTML)"]
    tier = 0

    def can_handle(self, url: str) -> bool:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.netloc or "").lower()
        return "mp.weixin.qq.com" in host or "weixin.sogou.com" in host

    def check(self, config=None):
        timeout = _timeout_seconds(config, check=True)
        try:
            body = _fetch_text(_build_search_url(_PROBE_QUERY), timeout=timeout)
            if "txt-box" not in body and "antispider" in body.lower():
                raise RuntimeError("anti-bot page")
            self.active_backend = self.backends[0]
            return "ok", "搜狗微信搜索可达（按关键词/公众号名只读检索）"
        except Exception as exc:
            self.active_backend = None
            return "warn", f"搜狗微信搜索暂不可达：{exc}"

    def search(
        self,
        keyword: str,
        *,
        n: int = 10,
        config=None,
    ) -> dict[str, Any]:
        q = (keyword or "").strip()
        if not q:
            return channel_envelope(
                self.name,
                [],
                error=structured_error("invalid_query", "keyword is empty"),
            )
        return self._search_export(q, account=None, n=n, config=config)

    def search_account(
        self,
        account: str,
        *,
        n: int = 10,
        config=None,
    ) -> dict[str, Any]:
        acc = (account or "").strip()
        if not acc:
            return channel_envelope(
                self.name,
                [],
                error=structured_error("invalid_query", "account is empty"),
            )
        return self._search_export(acc, account=acc, n=n, config=config)

    def _search_export(
        self,
        query: str,
        *,
        account: Optional[str],
        n: int,
        config=None,
    ) -> dict[str, Any]:
        timeout = _timeout_seconds(config)
        limit = max(1, min(int(n), 20))
        try:
            body = _fetch_text(_build_search_url(query), timeout=timeout)
            rows = _parse_search_html(body, limit=limit)
            items: list[dict[str, Any]] = []
            for idx, row in enumerate(rows, start=1):
                fulltext = row.get("snippet") or row.get("title") or ""
                item: dict[str, Any] = {
                    "n": idx,
                    "title": row["title"],
                    "fulltext": fulltext,
                    "url": row["url"],
                }
                if account:
                    item["account"] = account
                else:
                    item["keyword"] = query
                items.append(item)
            if not items and "antispider" in body.lower():
                return channel_envelope(
                    self.name,
                    [],
                    error=structured_error("blocked", "sogou anti-bot page", query=query),
                )
            return channel_envelope(self.name, items)
        except Exception as exc:
            return channel_envelope(
                self.name,
                [],
                error=structured_error("fetch_failed", str(exc), query=query),
            )