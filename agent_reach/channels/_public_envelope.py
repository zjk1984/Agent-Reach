# -*- coding: utf-8 -*-
"""Shared response envelope for zero-cookie public HTTP channels."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

_SHANGHAI = ZoneInfo("Asia/Shanghai")


def fetched_at_shanghai_iso() -> str:
    return datetime.now(_SHANGHAI).isoformat(timespec="seconds")


def structured_error(
    code: str,
    message: str,
    **extra: Any,
) -> dict[str, Any]:
    out: dict[str, Any] = {"code": code, "message": message}
    out.update(extra)
    return out


def channel_envelope(
    source: str,
    items: list[dict[str, Any]],
    *,
    error: Optional[dict[str, Any]] = None,
    fetched_at: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "source": source,
        "fetched_at": fetched_at or fetched_at_shanghai_iso(),
        "items": items,
        "error": error,
<<<<<<< HEAD
    }
=======
    }
>>>>>>> origin/cursor/add-gzh-channel-ab0c
