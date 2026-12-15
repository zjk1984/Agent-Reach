# Agent Reach skills (canonical tree)

All packaged and repo-tracked skill content lives under **`agent_reach/skill/`**. Edit here first; other locations are mirrors or install targets.

| Path | Purpose |
|------|---------|
| `SKILL.md` / `SKILL_en.md` | OpenClaw / `agent-reach skill` install (internet read channels) |
| `daily_run_skill.md` | Daily-run stock skill body (Saturday writeback may patch when enabled) |
| `daily_run/references/` | Daily-run phase docs linked from the skill |
| `references/` | Channel-specific reference cards for Agent Reach |
| `cursor/` | Cursor Cloud agent skills (harness, code-walk, pnl, review-loop) |

**Cursor IDE:** `.cursor/skills/*` entries symlink into `agent_reach/skill/cursor/` so discovery keeps working without duplicating files.

**Saturday sync:** `sync_cursor_agent_skills_to_local()` copies `cursor/daily-run-*` to `~/.cursor/skills/` for agents that are not opened in this repo.