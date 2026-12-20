# -*- coding: utf-8 -*-
"""Tests for Douyin share-link parser."""

from __future__ import annotations

import json
import urllib.parse

from agent_reach.channels.douyin import DouyinChannel, parse_share_link


def _sample_page() -> str:
    payload = {
        "app": {
            "videoDetail": {
                "desc": "测试视频标题",
                "author": {"nickname": "作者甲"},
                "video": {
                    "duration": 15000,
                    "play_addr": {"url_list": ["https://v.douyin.com/video/play/1"]},
                },
            }
        }
    }
    enc = urllib.parse.quote(json.dumps(payload, ensure_ascii=False))
    return f'<script id="RENDER_DATA" type="application/json">{enc}</script>'


class TestDouyinChannel:
    def test_can_handle(self):
        ch = DouyinChannel()
        assert ch.can_handle("https://v.douyin.com/abc/")
        assert ch.can_handle("https://www.douyin.com/video/1")
        assert not ch.can_handle("https://bilibili.com/video/BV1")

    def test_parse_share_link_success(self, monkeypatch):
        html = _sample_page()

        def fake_fetch(url, timeout=15):
            return "https://www.douyin.com/video/7123", html

        monkeypatch.setattr("agent_reach.channels.douyin._fetch_follow", fake_fetch)
        out = parse_share_link("https://v.douyin.com/xx/")
        assert out["error"] is None
        assert out["title"] == "测试视频标题"
        assert out["author"] == "作者甲"
        assert out["duration"] == 15.0
        assert "douyin" in out["direct_url"]

    def test_parse_share_link_failure(self, monkeypatch):
        def fake_fetch(url, timeout=15):
            return "https://www.douyin.com/", "<html></html>"

        monkeypatch.setattr("agent_reach.channels.douyin._fetch_follow", fake_fetch)
        out = parse_share_link("https://v.douyin.com/bad/")
        assert out["error"] is not None
        assert out["error"]["code"] == "parse_failed"

    def test_check_warn_offline(self, monkeypatch):
        def boom(*_a, **_k):
            raise OSError("offline")

        monkeypatch.setattr("urllib.request.urlopen", boom)
        ch = DouyinChannel()
        status, _ = ch.check()
        assert status == "warn"