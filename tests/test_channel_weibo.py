# -*- coding: utf-8 -*-
"""Unit tests for Weibo channel (mocked HTTP)."""

from __future__ import annotations

import json

import pytest

from agent_reach.channels.weibo import WeiboChannel


class TestWeiboChannel:
    def test_can_handle(self):
        ch = WeiboChannel()
        assert ch.can_handle("https://weibo.com/u/123")
        assert ch.can_handle("https://m.weibo.cn/detail/5023123456789012")
        assert not ch.can_handle("https://github.com/foo")

    def test_envelope_trending(self, monkeypatch):
        payload = {
            "data": {
                "realtime": [
                    {"word": "测试热搜", "word_scheme": "https://s.weibo.com/weibo?q=测试", "note": "热"},
                ]
            }
        }

        def fake_get(url, timeout=10):
            return payload

        monkeypatch.setattr("agent_reach.channels.weibo._get_json", fake_get)
        ch = WeiboChannel()
        out = ch.trending(5)
        assert out["source"] == "weibo"
        assert out["error"] is None
        assert len(out["items"]) == 1
        assert out["items"][0]["rank"] == 1
        assert out["items"][0]["title"] == "测试热搜"
        assert "+08:00" in out["fetched_at"] or out["fetched_at"].endswith("+0800")

    def test_search_and_comments(self, monkeypatch):
        search_payload = {
            "data": {
                "cards": [
                    {
                        "mblog": {
                            "id": "5023123456789012",
                            "text": "hello <a>weibo</a>",
                            "user": {"id": "100", "screen_name": "tester"},
                        }
                    }
                ]
            }
        }
        comments_payload = {
            "data": {
                "data": [
                    {"text": "nice post", "user": {"screen_name": "fan1"}},
                ]
            }
        }

        def fake_get(url, timeout=10):
            if "container/getIndex" in url:
                return search_payload
            if "comments/show" in url:
                return comments_payload
            raise AssertionError(url)

        monkeypatch.setattr("agent_reach.channels.weibo._get_json", fake_get)
        ch = WeiboChannel()
        s = ch.search("半导体", limit=3)
        assert s["error"] is None
        assert s["items"][0]["snippet"].startswith("@tester")

        c = ch.comments("https://m.weibo.cn/detail/5023123456789012", limit=5)
        assert c["error"] is None
        assert c["items"][0]["title"] == "@fan1"

    def test_check_ok_when_hot_reachable(self, monkeypatch):
        monkeypatch.setattr(
            "agent_reach.channels.weibo._get_json",
            lambda url, timeout=5: {"data": {"realtime": []}},
        )
        ch = WeiboChannel()
        status, msg = ch.check()
        assert status == "ok"
        assert ch.active_backend == "Weibo public HTTP"

    def test_check_warn_when_unreachable(self, monkeypatch):
        def boom(*_a, **_k):
            raise OSError("network down")

        monkeypatch.setattr("agent_reach.channels.weibo._get_json", boom)
        ch = WeiboChannel()
        status, msg = ch.check()
        assert status == "warn"
        assert ch.active_backend is None