# -*- coding: utf-8 -*-
"""Tests for Xueqiu doctor / cookie hint helpers (AR-47)."""

from agent_reach.channels.xueqiu_hints import (
    DEGRADATION_CHAIN_BLURB,
    cookie_editor_steps,
    credential_state,
    doctor_warn_message,
    has_xq_a_token,
)


def test_has_xq_a_token():
    assert has_xq_a_token("xq_a_token=abc; u=1")
    assert not has_xq_a_token("u=1; acw_tc=2")
    assert not has_xq_a_token("")


def test_doctor_warn_message_includes_degradation_and_editor():
    msg = doctor_warn_message("missing_cookie", {"configured": False, "has_xq_a_token": False})
    assert "Cookie-Editor" in msg
    assert DEGRADATION_CHAIN_BLURB.split("：")[0] in msg or "降级链" in msg
    assert "setup-xueqiu.md" in msg
    assert cookie_editor_steps(compact=True).startswith("Cookie-Editor")


def test_credential_state_from_config_data(monkeypatch, tmp_path):
    from agent_reach.config import Config

    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text('xueqiu_cookie: "xq_a_token=tok123; u=1"\n', encoding="utf-8")
    cfg = Config(config_path=cfg_path)
    state = credential_state(cfg)
    assert state["configured"] is True
    assert state["has_xq_a_token"] is True
    assert "config.yaml" in state["source"]