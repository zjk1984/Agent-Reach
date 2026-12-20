# -*- coding: utf-8 -*-
"""Douyin (抖音) — parse public share links only. No login, download, or crawl."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from typing import Any, Optional

from .base import Channel
from ._public_envelope import structured_error

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
_DEFAULT_TIMEOUT = 15
_CHECK_TIMEOUT = 5
_PROBE_URL = "https://www.douyin.com/"


def _timeout_seconds(config: Optional[dict[str, Any]], *, check: bool = False) -> int:
    if not config:
        return _CHECK_TIMEOUT if check else _DEFAULT_TIMEOUT
    raw = config.get("douyin_timeout") or config.get("douyin_http_timeout")
    try:
        val = int(raw)
        return max(1, min(val, 60))
    except (TypeError, ValueError):
        return _CHECK_TIMEOUT if check else _DEFAULT_TIMEOUT


def _fetch_follow(url: str, *, timeout: int) -> tuple[str, str]:
    """Return (final_url, html_body) following redirects."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": _UA, "Accept": "text/html,application/xhtml+xml"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        body = resp.read().decode("utf-8", errors="replace")
    return final_url, body


def _extract_render_json(html: str) -> Optional[dict[str, Any]]:
    m = re.search(
        r'<script[^>]*id="RENDER_DATA"[^>]*>(.*?)</script>',
        html,
        flags=re.S,
    )
    if not m:
        m = re.search(
            r'window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>',
            html,
            flags=re.S,
        )
        if not m:
            return None
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            return None
    raw = urllib.parse.unquote(m.group(1).strip())
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _walk_video_nodes(obj: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        if "desc" in obj and ("author" in obj or "nickname" in obj or "video" in obj):
            found.append(obj)
        for v in obj.values():
            found.extend(_walk_video_nodes(v))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_walk_video_nodes(item))
    return found


def _pick_video(data: dict[str, Any]) -> Optional[dict[str, Any]]:
    candidates = _walk_video_nodes(data)
    for node in candidates:
        desc = node.get("desc") or node.get("title")
        if desc:
            return node
    return candidates[0] if candidates else None


def _author_name(node: dict[str, Any]) -> str:
    author = node.get("author")
    if isinstance(author, dict):
        for key in ("nickname", "nick_name", "unique_id"):
            if author.get(key):
                return str(author[key])
    if node.get("nickname"):
        return str(node["nickname"])
    return ""


def _duration_seconds(node: dict[str, Any]) -> Optional[float]:
    video = node.get("video") if isinstance(node.get("video"), dict) else node
    if not isinstance(video, dict):
        return None
    for key in ("duration", "video_duration"):
        val = video.get(key)
        if val is None:
            continue
        try:
            secs = float(val)
        except (TypeError, ValueError):
            continue
        if secs > 1000:
            return secs / 1000.0
        return secs
    return None


def _play_url(node: dict[str, Any]) -> str:
    video = node.get("video") if isinstance(node.get("video"), dict) else node
    if not isinstance(video, dict):
        return ""
    addr = video.get("play_addr") or video.get("download_addr")
    if isinstance(addr, dict):
        url_list = addr.get("url_list") or []
        if url_list:
            return str(url_list[0])
    for key in ("playApi", "src", "play_url"):
        if video.get(key):
            return str(video[key])
    return ""


def parse_share_link(url: str, config=None) -> dict[str, Any]:
    """Resolve a Douyin share URL to basic metadata (no media download)."""
    link = (url or "").strip()
    empty = {"title": "", "author": "", "direct_url": "", "duration": None}
    if not link:
        return {**empty, "error": structured_error("invalid_url", "url is empty")}

    timeout = _timeout_seconds(config)
    try:
        final_url, html = _fetch_follow(link, timeout=timeout)
        data = _extract_render_json(html)
        if not data:
            return {
                **empty,
                "error": structured_error(
                    "parse_failed",
                    "could not extract embedded JSON from share page",
                    final_url=final_url,
                ),
            }
        node = _pick_video(data)
        if not node:
            return {
                **empty,
                "error": structured_error("not_found", "video metadata not found", final_url=final_url),
            }
        title = str(node.get("desc") or node.get("title") or "").strip()
        return {
            "title": title,
            "author": _author_name(node),
            "direct_url": _play_url(node) or final_url,
            "duration": _duration_seconds(node),
            "error": None,
        }
    except Exception as exc:
        return {**empty, "error": structured_error("fetch_failed", str(exc), url=link)}


class DouyinChannel(Channel):
    name = "douyin"
    description = "抖音分享链接解析（只读元数据，不下载）"
    backends = ["Douyin share page (public HTML)"]
    tier = 0

    def can_handle(self, url: str) -> bool:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.netloc or "").lower()
        return any(
            token in host
            for token in ("douyin.com", "iesdouyin.com", "amemv.com")
        )

    def check(self, config=None):
        timeout = _timeout_seconds(config, check=True)
        try:
            req = urllib.request.Request(_PROBE_URL, headers={"User-Agent": _UA}, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status >= 400:
                    raise RuntimeError(f"HTTP {resp.status}")
            self.active_backend = self.backends[0]
            return "ok", "douyin.com 可达（parse_share_link 解析分享链接）"
        except Exception as exc:
            self.active_backend = None
            return "warn", f"抖音站点暂不可达：{exc}"