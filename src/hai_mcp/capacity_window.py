"""Capacity window: owner-managed project list, bounded, never silently discarded.

A capacity window lets the owner lift a capacity limit for one project for a
bounded time. Two things make a window work:

1. The project must be registered in the owner-managed registry
   (HAI_HOME/capacity/projects.json). The registry is written through the
   owner gate (Touch ID or a one-time code), so a new project needs neither a
   source change nor an MCP restart. No project path is hardcoded here.
2. The window file (HAI_HOME/CAPACITY_WINDOW.json) must be valid: enabled,
   capacities in range, canonical UTC stamps, a bounded duration, and a project
   the owner registered.

Every rejection carries a machine-readable reason. A window that was rejected
must never look like "no window was set" -- that silence is exactly what made
the old hardcoded project list invisible.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from hai_mcp.paths import real_path
from hai_mcp.storage import read_json, write_json

# The owner's policy file: one window, one project, one bounded period.
WINDOW_FILE_NAME = "CAPACITY_WINDOW.json"

# The owner-managed registry: which projects may use a capacity window at all.
REGISTRY_DIR_NAME = "capacity"
REGISTRY_FILE_NAME = "projects.json"

# A window is a working session, not a fleet.
MIN_CAPACITY = 3
MAX_CAPACITY = 5

# The window may not live longer than three hours.
MAX_WINDOW_SECONDS = 3 * 60 * 60

# How many lanes the owner grants a registered project by default.
DEFAULT_MAX_ACTIVE_LANES = 3

STAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

REASON_NO_WINDOW_FILE = "no_window_file"
REASON_POLICY_SYMLINK = "policy_symlink"
REASON_INVALID_JSON = "invalid_json"
REASON_NOT_ENABLED = "not_enabled"
REASON_INVALID_CAPACITY = "invalid_capacity"
REASON_WRONG_PROJECT = "wrong_project"
REASON_CAPACITY_ABOVE_GRANT = "capacity_above_grant"
REASON_NONCANONICAL_TIMESTAMP = "noncanonical_timestamp"
REASON_OUTSIDE_BOUNDED_WINDOW = "outside_bounded_window"


def _utc_now() -> str:
    return time.strftime(STAMP_FORMAT, time.gmtime())


def canonical_path(value: str) -> str:
    """The canonical form of a project path (symlink-free, absolute)."""
    return str(real_path(Path(str(value)).expanduser()))


def _canonical_stamp(value: Any) -> datetime | None:
    """Parse a canonical UTC stamp; None when it is not canonical."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, STAMP_FORMAT)
    except ValueError:
        return None
    if parsed.strftime(STAMP_FORMAT) != value:
        return None
    return parsed.replace(tzinfo=timezone.utc)


class CapacityRegistry:
    """The owner-managed list of projects that may use a capacity window.

    The registry lives in HAI_HOME and is written only through the owner gate
    (see hai_register_capacity_project). It replaces a hardcoded allowlist:
    a new project needs an owner approval, not a source change.
    """

    def __init__(self, hai_home: Path) -> None:
        self.hai_home = hai_home

    @property
    def dir(self) -> Path:
        return self.hai_home / REGISTRY_DIR_NAME

    @property
    def path(self) -> Path:
        return self.dir / REGISTRY_FILE_NAME

    @property
    def window_path(self) -> Path:
        return self.hai_home / WINDOW_FILE_NAME

    def load(self) -> dict[str, Any]:
        data = read_json(self.path, {"version": 1, "projects": []})
        if not isinstance(data, dict):
            return {"version": 1, "projects": []}
        projects = data.get("projects")
        if not isinstance(projects, list):
            data["projects"] = []
        return data

    def save(self, data: dict[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        write_json(self.path, data)

    def projects(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for record in self.load().get("projects", []):
            if isinstance(record, dict) and isinstance(record.get("path"), str):
                out.append(record)
        return out

    def paths(self) -> list[str]:
        return sorted({str(record["path"]) for record in self.projects()})

    def grant_for(self, project_path: str) -> dict[str, Any] | None:
        target = canonical_path(project_path)
        for record in self.projects():
            if str(record.get("path")) == target:
                return record
        return None

    def register(
        self,
        project_path: str,
        *,
        max_active_lanes: int = DEFAULT_MAX_ACTIVE_LANES,
        reason: str = "",
        approval: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record an owner-approved project for capacity windows."""
        target = canonical_path(project_path)
        data = self.load()
        projects = [
            p
            for p in data.get("projects", [])
            if not (isinstance(p, dict) and p.get("path") == target)
        ]
        record: dict[str, Any] = {
            "path": target,
            "max_active_lanes": int(max_active_lanes),
            "registered_at": _utc_now(),
            "reason": reason,
        }
        if approval:
            record["approval"] = approval
        projects.append(record)
        data["version"] = 1
        data["projects"] = sorted(projects, key=lambda item: str(item.get("path", "")))
        self.save(data)
        return record


def _reject(verdict: dict[str, Any], reason: str, detail: str) -> dict[str, Any]:
    out = dict(verdict)
    out["active"] = False
    out["reason"] = reason
    out["detail"] = detail
    return out


def capacity_window(hai_home: Path) -> dict[str, Any]:
    """The verdict on the capacity window: active, and if not, why not.

    The verdict always names a reason, so "no window was set" and "the window
    was rejected" never look the same.
    """
    registry = CapacityRegistry(hai_home)
    path = registry.window_path
    verdict: dict[str, Any] = {
        "active": False,
        "reason": REASON_NO_WINDOW_FILE,
        "detail": f"no capacity window file at {path}",
        "path": str(path),
        "project_path": None,
        "starts_at": None,
        "expires_at": None,
        "max_active_lanes": None,
        "max_codex_writers": None,
        "registered_projects": registry.paths(),
    }

    try:
        if path.is_symlink():
            return _reject(verdict, REASON_POLICY_SYMLINK, "the capacity window file must not be a symlink")
        if not path.is_file():
            return verdict
        policy = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _reject(verdict, REASON_INVALID_JSON, f"capacity window file cannot be read: {exc}")

    if not isinstance(policy, dict):
        return _reject(verdict, REASON_INVALID_JSON, "capacity window file must contain a JSON object")
    if policy.get("enabled") is not True:
        return _reject(verdict, REASON_NOT_ENABLED, "capacity window is not enabled")

    for key in ("max_active_lanes", "max_codex_writers"):
        value = policy.get(key)
        if type(value) is not int or not MIN_CAPACITY <= value <= MAX_CAPACITY:
            return _reject(
                verdict,
                REASON_INVALID_CAPACITY,
                f"{key} must be an integer between {MIN_CAPACITY} and {MAX_CAPACITY}",
            )

    raw_project = policy.get("project_path")
    if not isinstance(raw_project, str) or not raw_project.strip():
        return _reject(verdict, REASON_WRONG_PROJECT, "capacity window has no project_path")
    registered = registry.paths()
    if canonical_path(raw_project) not in registered:
        return _reject(
            verdict,
            REASON_WRONG_PROJECT,
            (
                f"project {raw_project} is not registered for capacity windows; "
                f"registered projects: {registered or 'none'}"
            ),
        )

    grant = registry.grant_for(raw_project)
    granted_lanes = DEFAULT_MAX_ACTIVE_LANES
    if grant is not None:
        granted_lanes = int(grant.get("max_active_lanes", DEFAULT_MAX_ACTIVE_LANES))
    if int(policy["max_active_lanes"]) > granted_lanes:
        return _reject(
            verdict,
            REASON_CAPACITY_ABOVE_GRANT,
            (
                f"max_active_lanes {policy['max_active_lanes']} exceeds the owner grant "
                f"of {granted_lanes} for {raw_project}"
            ),
        )

    stamps: list[datetime] = []
    for key in ("starts_at", "expires_at"):
        parsed = _canonical_stamp(policy.get(key))
        if parsed is None:
            return _reject(
                verdict,
                REASON_NONCANONICAL_TIMESTAMP,
                f"{key} must be a canonical UTC timestamp ({STAMP_FORMAT})",
            )
        stamps.append(parsed)
    start, end = stamps
    if not 0 < (end - start).total_seconds() <= MAX_WINDOW_SECONDS:
        return _reject(
            verdict,
            REASON_OUTSIDE_BOUNDED_WINDOW,
            "capacity window must last longer than zero and at most three hours",
        )
    now = datetime.now(timezone.utc)
    if not start <= now < end:
        return _reject(
            verdict,
            REASON_OUTSIDE_BOUNDED_WINDOW,
            f"capacity window is not active now ({start.isoformat()} .. {end.isoformat()})",
        )

    fingerprint = hashlib.sha256(
        json.dumps(policy, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    verdict.update(
        {
            "active": True,
            "reason": "",
            "detail": "",
            "project_path": raw_project,
            "starts_at": policy["starts_at"],
            "expires_at": policy["expires_at"],
            "max_active_lanes": int(policy["max_active_lanes"]),
            "max_codex_writers": int(policy["max_codex_writers"]),
            "fingerprint": fingerprint,
        }
    )
    return verdict


def window_lane_limit(verdict: dict[str, Any], project_path: str | None) -> int | None:
    """The extra lanes the window grants for its project, if it is active.

    Returns None when no window applies, so the caller keeps the baseline.
    """
    if not verdict.get("active") or not project_path:
        return None
    window_project = verdict.get("project_path")
    if not isinstance(window_project, str):
        return None
    if canonical_path(window_project) != canonical_path(project_path):
        return None
    limit = verdict.get("max_active_lanes")
    return int(limit) if isinstance(limit, int) else None
