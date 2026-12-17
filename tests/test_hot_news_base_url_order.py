# -*- coding: utf-8
"""AR-49: hot_news base URL order — public 60s before local 8787 (no network)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from agent_reach.daily_run.hot_news_collector import DEFAULT_BASE_URLS, _resolve_base_url
from agent_reach.daily_run.hot_news_deploy import default_hot_news_base_urls, merge_user_hot_news_settings


def test_default_base_urls_public_first():
    assert DEFAULT_BASE_URLS[0] == "https://60s.viki.moe"
    assert DEFAULT_BASE_URLS[1] == "http://127.0.0.1:8787"
    assert default_hot_news_base_urls() == list(DEFAULT_BASE_URLS)


def test_resolve_base_url_prefers_first_reachable():
    public = "https://60s.viki.moe"
    local = "http://127.0.0.1:8787"
    calls: list[str] = []

    def fake_get(url, *args, **kwargs):
        calls.append(url)
        resp = MagicMock()
        resp.status_code = 200 if url.startswith(public) else 500
        return resp

    with patch("agent_reach.daily_run.hot_news_collector.requests.get", side_effect=fake_get):
        chosen = _resolve_base_url([public, local], timeout=5)
    assert chosen == public
    assert any(c.startswith(public) for c in calls)
    assert not any(c.startswith(local) for c in calls)


def test_resolve_base_url_falls_back_to_local_when_public_down():
    public = "https://60s.viki.moe"
    local = "http://127.0.0.1:8787"

    def fake_get(url, *args, **kwargs):
        if url.startswith(public):
            raise ConnectionError("public down")
        resp = MagicMock()
        resp.status_code = 200
        return resp

    with patch("agent_reach.daily_run.hot_news_collector.requests.get", side_effect=fake_get):
        chosen = _resolve_base_url([public, local], timeout=5, local_probe_timeout=1)
    assert chosen == local


def test_resolve_base_url_respects_custom_order():
    """Configured list order is preserved (e.g. local-first override)."""
    public = "https://60s.viki.moe"
    local = "http://127.0.0.1:8787"
    calls: list[str] = []

    def fake_get(url, *args, **kwargs):
        calls.append(url)
        resp = MagicMock()
        resp.status_code = 200
        return resp

    with patch("agent_reach.daily_run.hot_news_collector.requests.get", side_effect=fake_get):
        chosen = _resolve_base_url([local, public], timeout=5, local_probe_timeout=1)
    assert chosen == local
    assert calls[0].startswith(local)


def test_merge_settings_writes_public_first(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "agent_reach.daily_run.hot_news_deploy.Path.home",
        lambda: tmp_path,
    )
    out = merge_user_hot_news_settings(mode="native")
    import json

    data = json.loads(out.read_text(encoding="utf-8"))
    urls = data["hot_news"]["base_urls"]
    assert urls == default_hot_news_base_urls()