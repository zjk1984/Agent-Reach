# -*- coding: utf-8 -*-
"""Unit tests for GZH (WeChat) channel."""

from __future__ import annotations

from agent_reach.channels.gzh import GzhChannel, _parse_search_html


SAMPLE_HTML = """
<ul class="news-list">
<li><div class="txt-box">
<h3><a href="/link?url=abc" target="_blank">A股早报</a></h3>
<p class="txt-info">市场复盘与策略展望。</p>
</div></li>
<li><div class="txt-box">
<h3><a href="/link?url=def" target="_blank">央行政策解读</a></h3>
<p class="txt-info">流动性与利率。</p>
</div></li>
</ul>
"""


class TestGzhChannel:
    def test_parse_search_html(self):
        rows = _parse_search_html(SAMPLE_HTML, limit=5)
        assert len(rows) == 2
        assert rows[0]["title"] == "A股早报"

    def test_search_export_envelope(self, monkeypatch):
        monkeypatch.setattr(
            "agent_reach.channels.gzh._fetch_text",
            lambda url, timeout=15: SAMPLE_HTML,
        )
        ch = GzhChannel()
        out = ch.search("A股", n=2)
        assert out["source"] == "gzh"
        assert out["error"] is None
        assert out["items"][0]["keyword"] == "A股"
        assert out["items"][0]["n"] == 1
        assert "fulltext" in out["items"][0]

    def test_search_account(self, monkeypatch):
        monkeypatch.setattr(
            "agent_reach.channels.gzh._fetch_text",
            lambda url, timeout=15: SAMPLE_HTML,
        )
        ch = GzhChannel()
        out = ch.search_account("央视财经", n=1)
        assert out["items"][0]["account"] == "央视财经"

    def test_can_handle_wechat_urls(self):
        ch = GzhChannel()
        assert ch.can_handle("https://mp.weixin.qq.com/s/abc")
        assert not ch.can_handle("https://weibo.com/1")