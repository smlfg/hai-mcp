"""Owner-released session capacity: one window per project and UTC day.

The mission contract carries max_parallel_sessions -- the baseline number of
concurrent leases a mission may hold. When that baseline was exhausted the
request failed with parallel_session_denied and nothing else: the pane stood
still and nobody could tell that a human decision was missing.

A capacity window is the owner's answer to that. The owner releases N
additional session slots for one logical project on one UTC day -- once, with
Touch ID or a one-time code. Every client of that project reads the same
window from HAI_HOME, so the panes do not each have to ask. When the released
capacity is used up, the next request raises an owner challenge again instead
of waiting silently.

This module stores what the owner gate already approved. It never grants
capacity on its own, and a missing, foreign or stale window always means
baseline.
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from pathlib import Path
from typing import Any

from hai_mcp.storage import read_json, write_json

# The owner gate action that releases capacity. Bound to one exact release:
# project, day and number of slots.
CAPACITY_ACTION = "grant_session_capacity"

# How many slots a release asks for when the client does not say.
DEFAULT_GRANT_SESSIONS = 1

# Upper bound for one release. A window is a working day, not a fleet.
MAX_GRANT_SESSIONS = 50

_SLUG_UNSAFE = re.compile(r"[^a-z0-9]+")


def utc_day(now: float | None = None) -> str:
    """The UTC day a window belongs to (YYYY-MM-DD)."""
    return time.strftime("%Y-%m-%d", time.gmtime(now if now is not None else time.time()))


def _utc_now(now: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time()))


def project_key(project_id: str | None = None, project_path: str | None = None) -> str:
    """Identity of the project a window belongs to.

    The logical project_id wins over a device-local path: the window is a
    property of the project, not of the machine that happens to run it.
    """
    pid = str(project_id or "").strip()
    if pid:
        return f"project:{pid}"
    path = str(project_path or "").strip()
    if path:
        return f"path:{path}"
    return "project:unknown"


def _slug(key: str) -> str:
    raw = _SLUG_UNSAFE.sub("-", key.lower()).strip("-")
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    return f"{raw[:48]}-{digest}" if raw else f"key-{digest}"


class CapacityStore:
    """Per-project, per-day capacity windows. Owner-approved state only."""

    def __init__(self, hai_home: Path) -> None:
        self.hai_home = hai_home

    @property
    def dir(self) -> Path:
        return self.hai_home / "capacity"

    def window_path(self, key: str) -> Path:
        return self.dir / f"{_slug(key)}.json"

    def load_window(self, key: str) -> dict[str, Any]:
        record = read_json(self.window_path(key), None)
        return record if isinstance(record, dict) else {}

    def window(self, key: str, day: str | None = None) -> dict[str, Any] | None:
        """The window of day (today, UTC, by default) for key -- or None."""
        day = day or utc_day()
        record = self.load_window(key)
        if record.get("project_key") != key or record.get("day") != day:
            return None
        return record

    def granted(self, key: str, day: str | None = None) -> int:
        """Slots the owner released for key on day (0 without a window)."""
        window = self.window(key, day)
        if not window:
            return 0
        value = window.get("sessions_granted")
        return int(value) if isinstance(value, int) and value > 0 else 0

    def grant(
        self,
        key: str,
        sessions: int,
        *,
        day: str | None = None,
        approval: str = "",
        challenge_id: str | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        """Record an owner-approved release of sessions for key on day."""
        day = day or utc_day()
        now = time.time()
        record = self.load_window(key)
        if record.get("project_key") != key or record.get("day") != day:
            record = {
                "project_key": key,
                "day": day,
                "sessions_granted": 0,
                "grants": [],
                "created_at": _utc_now(now),
            }
        record["sessions_granted"] = int(record.get("sessions_granted", 0)) + int(sessions)
        grants = record.setdefault("grants", [])
        grants.append(
            {
                "grant_id": (
                    f"CAP-{time.strftime('%Y%m%dT%H%M%S', time.gmtime(now))}-{uuid.uuid4().hex[:8]}"
                ),
                "sessions": int(sessions),
                "granted_at": _utc_now(now),
                "approval": approval,
                "challenge_id": challenge_id,
                "reason": reason,
            }
        )
        record["updated_at"] = _utc_now(now)
        write_json(self.window_path(key), record)
        return record

    def describe(
        self,
        key: str,
        *,
        baseline: int = 1,
        in_use: int = 0,
        day: str | None = None,
    ) -> dict[str, Any]:
        """The window state as the tools report it."""
        day = day or utc_day()
        window = self.window(key, day)
        granted = 0
        if window:
            value = window.get("sessions_granted")
            granted = int(value) if isinstance(value, int) and value > 0 else 0
        effective = max(int(baseline), 0) + granted
        return {
            "project_key": key,
            "day": day,
            "window_active": window is not None,
            "sessions_granted": granted,
            "baseline_max_parallel_sessions": int(baseline),
            "effective_max_parallel_sessions": effective,
            "valid_sessions": int(in_use),
            "remaining_capacity": max(effective - int(in_use), 0),
            "exhausted": int(in_use) >= effective,
            "expires_at": f"{day}T23:59:59Z",
        }
