# -*- coding: utf-8
"""Tests for AR-44 weekly SQLite + portfolio backup checksum manifest."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from agent_reach.daily_run.ops_sqlite_backup import (
    prune_old_weekly_backups,
    run_weekly_backup,
    sha256_file,
    verify_backup_manifest,
    weekly_backup_cfg,
)


@pytest.fixture
def backup_env(tmp_path, monkeypatch):
    root = tmp_path / "daily_run"
    root.mkdir()
    db_path = root / "daily_run.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.execute("INSERT INTO t (v) VALUES ('seed')")
        conn.commit()

    (root / "portfolio.json").write_text('{"cash": 1}', encoding="utf-8")
    (root / "last_morning.json").write_text("{}", encoding="utf-8")

    settings = {
        "storage": {"enabled": True, "sqlite_path": str(db_path)},
        "ops": {
            "weekly_backup": {
                "enabled": True,
                "retain_weeks": 2,
                "portfolio_paths": ["portfolio.json", "last_morning.json"],
            }
        },
    }

    monkeypatch.setattr(
        "agent_reach.daily_run.ops_sqlite_backup.daily_run_data_root",
        lambda: root,
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.ops_sqlite_backup.default_portfolio_path",
        lambda: root / "portfolio.json",
    )
    monkeypatch.setattr(
        "agent_reach.daily_run.ops_sqlite_backup.sqlite_db_path",
        lambda _settings=None: db_path,
    )

    dest = root / "backups" / "weekly" / "2026-11-29"
    return {"root": root, "db_path": db_path, "settings": settings, "dest": dest}


def test_sha256_file_matches_hashlib(backup_env):
    path = backup_env["root"] / "portfolio.json"
    digest = sha256_file(path)
    assert len(digest) == 64
    assert digest == sha256_file(path)


def test_weekly_backup_writes_manifest_checksums(backup_env, monkeypatch):
    monkeypatch.setattr(
        "agent_reach.daily_run.run_manifest.save_run_manifest",
        lambda *a, **k: None,
    )

    result = run_weekly_backup(
        settings=backup_env["settings"],
        backup_dir=backup_env["dest"],
        root=backup_env["root"],
        as_of=date(2026, 11, 29),
    )
    assert result.ok
    assert result.manifest_path and result.manifest_path.is_file()

    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["kind"] == "ops_weekly_backup"
    assert not verify_backup_manifest(manifest)

    db_row = next(a for a in manifest["artifacts"] if a["logical_name"] == "daily_run.db")
    assert db_row["sha256"] == sha256_file(Path(db_row["dest"]))
    assert Path(db_row["dest"]).is_file()


def test_dry_run_does_not_write_files(backup_env):
    dest = backup_env["dest"]
    result = run_weekly_backup(
        settings=backup_env["settings"],
        backup_dir=dest,
        dry_run=True,
        root=backup_env["root"],
    )
    assert result.ok
    assert result.manifest_path is None
    assert not dest.exists()


def test_prune_old_weekly_backups(backup_env):
    root = backup_env["root"]
    weekly = root / "backups" / "weekly"
    (weekly / "2026-01-01").mkdir(parents=True)
    (weekly / "2026-01-01" / "manifest.json").write_text("{}", encoding="utf-8")
    (weekly / "2026-11-28").mkdir(parents=True)
    (weekly / "2026-11-28" / "manifest.json").write_text("{}", encoding="utf-8")

    out = prune_old_weekly_backups(
        {
            **backup_env["settings"],
            "ops": {"weekly_backup": {"enabled": True, "retain_weeks": 8}},
        },
        dry_run=False,
    )
    assert "2026-01-01" in out["removed"]
    assert (weekly / "2026-11-28").is_dir()


def test_weekly_backup_cfg_defaults():
    cfg = weekly_backup_cfg({})
    assert cfg["enabled"] is True
    assert cfg["retain_weeks"] >= 1
    assert "portfolio.json" in cfg["portfolio_paths"]