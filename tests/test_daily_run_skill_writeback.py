# -*- coding: utf-8
"""Tests for Saturday weekly skill writeback."""

from pathlib import Path
from unittest.mock import patch

from agent_reach.daily_run.skill_improvements_apply import write_weekly_skill_experience
from agent_reach.daily_run.skill_writeback import (
    build_weekly_experience_block,
    canonical_repo_skill_path,
    patch_skill_file,
    repo_skill_writeback_enabled,
    resolve_cursor_agent_skill_sources,
    resolve_skill_patch_targets,
    resolve_skill_writeback_paths,
    sync_cursor_agent_skills_to_local,
    week_section_header,
)


SAMPLE_SKILL = """# skill

## 🧠 股票大师实战经验沉淀库 (每日收盘更新)

本库用于记录每日收盘后的实战得失，并将经验提炼为量化规则，动态更新以指导后续交易。

### 📅 2026-07-06 (周一) 经验沉淀 — old entry
* old content

---

## 🛠️ 运维与排障指南

help
"""


class TestSkillWriteback:
    def test_build_weekly_experience_block(self):
        block = build_weekly_experience_block(
            {
                "week_start": "2026-07-20",
                "week_end": "2026-07-24",
                "harness_refinement_id": "refine_0003",
                "weekly_pnl": 1200.5,
                "weekly_pnl_pct": 1.2,
                "start_total": 87000,
                "end_total": 88200.5,
                "realized_pnl": -100,
                "holdings": [{"name": "澜起科技", "code": "688008", "change_pct": 3.6}],
                "hot_sectors": [{"name": "澜起科技", "change_pct": 3.6}],
                "trades": [{"side": "buy"}],
                "mss_summary": [{"job": "morning"}, {"job": "close"}],
                "experience_snippets": ["2026-07-24 澜起 MSS=48 ✅"],
                "process_improvements": [
                    {
                        "priority": "high",
                        "title": "缺失收盘",
                        "action": "补跑 close",
                    }
                ],
                "skill_learning": [
                    {"title": "backtest", "summary": "学习回测命令"},
                ],
            }
        )
        assert "2026-07-20 ~ 2026-07-24" in block
        assert "refine_0003" in block
        assert "情况说明" in block
        assert "持仓浮盈合计" in block
        assert "缺失收盘" not in block
        assert "backtest" in block

    def test_patch_skill_file_insert_and_replace(self, tmp_path: Path):
        path = tmp_path / "SKILL.md"
        path.write_text(SAMPLE_SKILL, encoding="utf-8")
        block = build_weekly_experience_block(
            {
                "week_start": "2026-07-20",
                "week_end": "2026-07-24",
                "weekly_pnl": 0,
                "weekly_pnl_pct": 0,
                "holdings": [],
                "hot_sectors": [],
                "trades": [],
                "mss_summary": [],
            }
        )
        assert patch_skill_file(path, block, "2026-07-20", "2026-07-24") is True
        text = path.read_text(encoding="utf-8")
        assert week_section_header("2026-07-20", "2026-07-24") in text
        assert text.index("2026-07-20 ~ 2026-07-24") < text.index("2026-07-06")

        block2 = block.replace("持平", "盈利")
        assert patch_skill_file(path, block2, "2026-07-20", "2026-07-24") is True
        updated = path.read_text(encoding="utf-8")
        assert updated.count("2026-07-20 ~ 2026-07-24") == 1
        assert "盈利" in updated

    def test_write_weekly_skill_experience_disabled(self):
        result = write_weekly_skill_experience(
            {"week_start": "2026-07-20", "week_end": "2026-07-24"},
            {"weekly_report": {"skill_writeback": False}},
        )
        assert result["skipped"] is True

    def test_resolve_cursor_agent_skill_sources(self):
        sources = resolve_cursor_agent_skill_sources()
        names = {p.parent.name for p in sources}
        assert "daily-run-harness-skills" in names
        assert "daily-run-code-walk" in names

    def test_sync_cursor_agent_skills_to_local(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        synced = sync_cursor_agent_skills_to_local()
        assert synced
        assert (tmp_path / ".cursor" / "skills" / "daily-run-harness-skills" / "SKILL.md").is_file()
        assert (tmp_path / ".cursor" / "skills" / "daily-run-code-walk" / "SKILL.md").is_file()

    def test_sync_cursor_agent_skills_mirrors_scripts_and_references(self, tmp_path, monkeypatch):
        # Skill bodies tell agents to run e.g. scripts/run_close_harness.py or
        # read references/*.md relative to the skill dir; the global install
        # (what agents actually load once this repo isn't their cwd) must ship
        # those alongside SKILL.md, not just the manual text.
        monkeypatch.setenv("HOME", str(tmp_path))
        sync_cursor_agent_skills_to_local()
        for name in ("daily-run-code-walk", "daily-run-pnl-overview"):
            source_dir = (
                Path(__file__).resolve().parents[1]
                / "agent_reach"
                / "skill"
                / "cursor"
                / name
            )
            dest_dir = tmp_path / ".cursor" / "skills" / name
            for subdir_name in ("scripts", "references"):
                src_subdir = source_dir / subdir_name
                if src_subdir.is_dir():
                    dest_subdir = dest_dir / subdir_name
                    assert dest_subdir.is_dir(), f"{dest_subdir} missing"
                    src_files = {p.name for p in src_subdir.iterdir()}
                    dest_files = {p.name for p in dest_subdir.iterdir()}
                    assert src_files == dest_files

    def test_resolve_skill_writeback_paths_excludes_repo_by_default(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        local_skill = tmp_path / ".openclaw" / "skills" / "daily-run" / "SKILL.md"
        local_skill.parent.mkdir(parents=True)
        local_skill.write_text("# local\n", encoding="utf-8")

        paths = resolve_skill_writeback_paths({})
        canonical = canonical_repo_skill_path()
        assert canonical not in paths
        assert local_skill in paths
        assert repo_skill_writeback_enabled({}) is False

    def test_resolve_skill_writeback_paths_include_repo_flag(self):
        settings = {"weekly_report": {"skill_writeback_include_repo": True}}
        paths = resolve_skill_writeback_paths(settings)
        assert canonical_repo_skill_path() in paths
        assert repo_skill_writeback_enabled(settings) is True

    def test_resolve_skill_patch_targets_only_local_without_repo(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        local_skill = tmp_path / ".agents" / "skills" / "daily-run" / "SKILL.md"
        local_skill.parent.mkdir(parents=True)
        local_skill.write_text("# local\n", encoding="utf-8")

        targets = resolve_skill_patch_targets({})
        assert targets == [local_skill]
        assert canonical_repo_skill_path() not in targets

    def test_patch_canonical_skill_sections_skips_repo_checkout(self, tmp_path, monkeypatch):
        from agent_reach.daily_run.skill_improvements_apply import patch_canonical_skill_sections

        monkeypatch.setenv("HOME", str(tmp_path))
        repo_root = tmp_path / "repo"
        canonical = repo_root / "agent_reach" / "skill" / "daily_run_skill.md"
        canonical.parent.mkdir(parents=True)
        canonical.write_text(
            "\n".join(
                [
                    "## ⚡ Agent 执行入口",
                    "## 📋 下周执行清单（周六自动更新 · x）",
                    "## 🛡️ Phase-1 质量工程化",
                    "## 📊 决策模型",
                    "## 🧠 股票大师实战经验沉淀库",
                    "## 🛠️ 运维与排障指南",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        before = canonical.read_text(encoding="utf-8")
        local_skill = tmp_path / ".openclaw" / "skills" / "daily-run" / "SKILL.md"
        local_skill.parent.mkdir(parents=True)
        local_skill.write_text(before, encoding="utf-8")

        monkeypatch.setattr(
            "agent_reach.daily_run.skill_improvements_apply.canonical_skill_path",
            lambda: canonical,
        )
        monkeypatch.setattr(
            "agent_reach.daily_run.skill_writeback._repo_root",
            lambda: repo_root,
        )

        result = patch_canonical_skill_sections(
            {
                "week_start": "2026-07-20",
                "week_end": "2026-07-24",
                "weekly_pnl": 0,
                "weekly_pnl_pct": 0,
                "holdings": [],
                "hot_sectors": [],
                "trades": [],
                "mss_summary": [],
            },
            [],
            settings={"weekly_report": {"skill_external": {"enabled": False}}},
        )
        assert result["experience"] is True
        assert canonical.read_text(encoding="utf-8") == before
        assert week_section_header("2026-07-20", "2026-07-24") in local_skill.read_text(encoding="utf-8")

    @patch("agent_reach.daily_run.skill_improvements_apply.sync_cursor_agent_skills_to_local", return_value=["/tmp/cursor/SKILL.md"])
    def test_sync_canonical_includes_cursor_skills(self, mock_cursor_sync, tmp_path, monkeypatch):
        from agent_reach.daily_run.skill_improvements_apply import sync_canonical_skill_to_local

        root = tmp_path / "repo"
        canonical = root / "agent_reach" / "skill" / "daily_run_skill.md"
        canonical.parent.mkdir(parents=True)
        canonical.write_text("# skill\n", encoding="utf-8")
        dest = tmp_path / "local" / "SKILL.md"

        monkeypatch.setattr(
            "agent_reach.daily_run.skill_improvements_apply.canonical_skill_path",
            lambda: canonical,
        )
        monkeypatch.setattr(
            "agent_reach.daily_run.skill_improvements_apply.resolve_skill_writeback_paths",
            lambda settings=None: [dest],
        )
        synced = sync_canonical_skill_to_local(
            {"weekly_report": {"skill_writeback_include_repo": True}},
        )
        assert str(dest) in synced
        mock_cursor_sync.assert_called_once()
