# -*- coding: utf-8
"""AR-44 — weekly SQLite + portfolio file backup with sha256 manifest."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from agent_reach.daily_run.settings import load_settings
from agent_reach.daily_run.snapshot_builder import default_portfolio_path
from agent_reach.daily_run.storage.config import daily_run_data_root, sqlite_db_path
from agent_reach.daily_run.trade_calendar import today_shanghai

_SH_TZ = ZoneInfo("Asia/Shanghai")

_DEFAULT_PORTFOLIO_RELATIVE = (
    "portfolio.json",
    "last_morning.json",
    "last_snapshot.json",
    "trade_ledger.jsonl",
)


def sha256_file(path: Path, *, chunk_bytes: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        while True:
            block = fp.read(chunk_bytes)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def weekly_backup_cfg(settings: dict[str, Any]) -> dict[str, Any]:
    raw = (settings.get("ops") or {}).get("weekly_backup") or {}
    rel_paths = raw.get("portfolio_paths")
    if rel_paths is None:
        rel_paths = list(_DEFAULT_PORTFOLIO_RELATIVE)
    return {
        "enabled": raw.get("enabled", True) is not False,
        "use_sqlite_backup_api": raw.get("use_sqlite_backup_api", True) is not False,
        "portfolio_paths": [str(p).strip() for p in rel_paths if str(p).strip()],
        "retain_weeks": max(1, int(raw.get("retain_weeks") or 12)),
    }


def resolve_backup_sources(
    settings: Optional[dict[str, Any]] = None,
    *,
    root: Optional[Path] = None,
) -> list[tuple[str, Path]]:
    """Logical name + absolute path for SQLite DB and configured portfolio snapshots."""
    settings = settings or {}
    cfg = weekly_backup_cfg(settings)
    data_root = Path(root) if root is not None else daily_run_data_root()
    out: list[tuple[str, Path]] = [("daily_run.db", sqlite_db_path(settings))]

    portfolio_default = default_portfolio_path()
    seen: set[str] = set()
    for rel in cfg["portfolio_paths"]:
        rel_norm = rel.replace("\\", "/").lstrip("/")
        path = portfolio_default if rel_norm == "portfolio.json" else data_root / rel_norm
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        out.append((Path(rel_norm).name, path))
    return out


def default_weekly_backup_dir(as_of: Optional[date] = None) -> Path:
    day = as_of or today_shanghai()
    return daily_run_data_root() / "backups" / "weekly" / day.isoformat()


def _copy_sqlite(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    src_uri = f"file:{src.resolve()}?mode=ro"
    with sqlite3.connect(src_uri, uri=True) as src_conn, sqlite3.connect(dest) as dest_conn:
        src_conn.backup(dest_conn)


def _copy_file(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


@dataclass
class BackupArtifact:
    logical_name: str
    source: str
    dest: Optional[str] = None
    sha256: Optional[str] = None
    bytes: int = 0
    missing: bool = False


@dataclass
class WeeklyBackupResult:
    ok: bool
    backup_dir: Path
    manifest_path: Optional[Path]
    created_at: str
    artifacts: list[BackupArtifact] = field(default_factory=list)
    dry_run: bool = False
    skipped: bool = False
    skip_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "backup_dir": str(self.backup_dir),
            "manifest_path": str(self.manifest_path) if self.manifest_path else None,
            "created_at": self.created_at,
            "artifacts": [asdict(a) for a in self.artifacts],
            "dry_run": self.dry_run,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
        }


def verify_backup_manifest(manifest: dict[str, Any], *, base_dir: Optional[Path] = None) -> list[str]:
    """Return error strings when on-disk files disagree with manifest sha256."""
    errors: list[str] = []
    base = Path(base_dir or manifest.get("backup_dir") or ".").expanduser()
    for row in manifest.get("artifacts") or []:
        if row.get("missing"):
            continue
        dest_raw = row.get("dest")
        if not dest_raw:
            continue
        dest = Path(dest_raw)
        if not dest.is_absolute():
            dest = base / dest.name
        if not dest.exists():
            errors.append(f"missing backup file: {dest}")
            continue
        expected = str(row.get("sha256") or "")
        if not expected:
            errors.append(f"no sha256 in manifest for {dest.name}")
            continue
        actual = sha256_file(dest)
        if actual != expected:
            errors.append(f"checksum mismatch for {dest.name}")
    return errors


def prune_old_weekly_backups(
    settings: Optional[dict[str, Any]] = None,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    settings = settings or load_settings()
    cfg = weekly_backup_cfg(settings)
    base = daily_run_data_root() / "backups" / "weekly"
    if not base.is_dir():
        return {"removed": [], "dry_run": dry_run}

    cutoff = today_shanghai() - timedelta(weeks=cfg["retain_weeks"])
    removed: list[str] = []
    for child in sorted(base.iterdir()):
        if not child.is_dir():
            continue
        try:
            folder_day = date.fromisoformat(child.name)
        except ValueError:
            continue
        if folder_day >= cutoff:
            continue
        removed.append(child.name)
        if not dry_run:
            shutil.rmtree(child)
    return {"removed": removed, "dry_run": dry_run, "retain_weeks": cfg["retain_weeks"]}


def run_weekly_backup(
    *,
    settings: Optional[dict[str, Any]] = None,
    backup_dir: Optional[Path] = None,
    dry_run: bool = False,
    root: Optional[Path] = None,
    as_of: Optional[date] = None,
) -> WeeklyBackupResult:
    settings = settings or load_settings()
    cfg = weekly_backup_cfg(settings)
    target_dir = Path(backup_dir).expanduser() if backup_dir else default_weekly_backup_dir(as_of)

    created_at = datetime.now(timezone.utc).astimezone(_SH_TZ).replace(microsecond=0).isoformat()

    if not cfg["enabled"] and not dry_run:
        return WeeklyBackupResult(
            ok=True,
            backup_dir=target_dir,
            manifest_path=None,
            created_at=created_at,
            dry_run=dry_run,
            skipped=True,
            skip_reason="ops.weekly_backup.enabled is false",
        )

    artifacts: list[BackupArtifact] = []
    for logical_name, src in resolve_backup_sources(settings, root=root):
        dest = target_dir / src.name
        if not src.is_file():
            artifacts.append(
                BackupArtifact(
                    logical_name=logical_name,
                    source=str(src),
                    dest=str(dest) if not dry_run else str(dest),
                    sha256=None,
                    bytes=0,
                    missing=True,
                )
            )
            continue

        size = src.stat().st_size
        if dry_run:
            digest = sha256_file(src)
            artifacts.append(
                BackupArtifact(
                    logical_name=logical_name,
                    source=str(src),
                    dest=str(dest),
                    sha256=digest,
                    bytes=size,
                    missing=False,
                )
            )
            continue

        if logical_name == "daily_run.db" and cfg["use_sqlite_backup_api"]:
            _copy_sqlite(src, dest)
        else:
            _copy_file(src, dest)
        digest = sha256_file(dest)
        artifacts.append(
            BackupArtifact(
                logical_name=logical_name,
                source=str(src),
                dest=str(dest),
                sha256=digest,
                bytes=dest.stat().st_size,
                missing=False,
            )
        )

    db_ok = any(a.logical_name == "daily_run.db" and not a.missing for a in artifacts)
    ok = db_ok and bool(artifacts)

    manifest_path: Optional[Path] = target_dir / "manifest.json"
    manifest: dict[str, Any] = {
        "kind": "ops_weekly_backup",
        "ar": "AR-44",
        "created_at": created_at,
        "backup_dir": str(target_dir),
        "dry_run": dry_run,
        "artifacts": [asdict(a) for a in artifacts],
    }

    if dry_run:
        manifest_path = None
    else:
        target_dir.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        prune_old_weekly_backups(settings, dry_run=False)

        try:
            from agent_reach.daily_run.run_manifest import save_run_manifest

            save_run_manifest(
                "weekly_backup",
                {**manifest, "ok": ok},
                duration_ms=0,
            )
        except OSError:
            pass

    return WeeklyBackupResult(
        ok=ok,
        backup_dir=target_dir,
        manifest_path=manifest_path,
        created_at=created_at,
        artifacts=artifacts,
        dry_run=dry_run,
        skipped=False,
    )