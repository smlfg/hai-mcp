"""Writer slots — one writer per project root.

A writer slot is a tiny lock file that lets a harness gate decide *before* a
tool call whether somebody else is already writing to the same project root.
The file is deliberately small (~150 bytes) so a hook can read it on every
tool call instead of asking the control plane (see docs/OPENCODE_GATE.md).

Layout::

    $HAI_HOME/writers/<sha256(project_root)[:16]>.json
    {
      "version": 1,
      "session_id": "S-20261121T003848-a1b2c3d4",  # writer identity
      "harness_id": "h-9c1a2b3c4d5e",              # harness session key (attribution)
      "lease_id": "S-20261121T003848-a1b2c3d4",    # lease that backs the slot
      "lease_expires_at": "2026-11-21T00:38:48Z",  # expiry of that lease
      "pid": 12345,                                # writer process (null = unknown)
      "expires_at": "2026-11-21T00:38:48Z",        # horizon of the slot itself
      "project_root": "/home/samuel/worktree",
      "source": "hai-mcp"                          # or "opencode-plugin"
    }

Two writers may touch the file: the control plane publishes a slot when it
grants a lease, and a harness plugin claims one for the session it runs in.
Both use this module (or its JS twin in plugins/opencode/hai-gate.js) so the
format and the hash stay identical.

The gate fails open: a missing, unreadable or corrupt file never blocks a
tool call. Only a *confirmed* foreign live writer blocks.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WRITER_VERSION = 1
WRITERS_DIRNAME = "writers"


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def project_root_hash(project_root: str) -> str:
    """Short, stable hash of the project root path.

    Must stay identical to `projectHash()` in plugins/opencode/hai-gate.js —
    both sides hash the same UTF-8 bytes and keep the first 16 hex chars.
    """
    return hashlib.sha256(str(project_root).encode("utf-8")).hexdigest()[:16]


def writers_dir(hai_home: Path) -> Path:
    return Path(hai_home) / WRITERS_DIRNAME


def writer_file(hai_home: Path, project_root: str) -> Path:
    return writers_dir(hai_home) / f"{project_root_hash(project_root)}.json"


def read_writer(hai_home: Path, project_root: str) -> dict[str, Any] | None:
    """Return the slot for *project_root*, or None when it is missing/unusable.

    A broken file is reported as "no slot" (fail open) — the gate must never
    block a tool call because of a damaged lock file.
    """
    path = writer_file(hai_home, project_root)
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def write_writer(hai_home: Path, project_root: str, entry: dict[str, Any]) -> dict[str, Any]:
    """Atomically publish the slot for *project_root*."""
    path = writer_file(hai_home, project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": WRITER_VERSION,
        "project_root": str(project_root),
        "updated_at": utc_now(),
        **entry,
    }
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return payload


def release_writer(
    hai_home: Path,
    project_root: str,
    *,
    lease_id: str | None = None,
    harness_id: str | None = None,
) -> bool:
    """Delete the slot, but only when it belongs to the given lease/harness.

    A foreign slot is never removed: the writer slot is a mutex, and only its
    owner (or the lease that backs it) may release it.
    """
    entry = read_writer(hai_home, project_root)
    if entry is None:
        return False
    if lease_id is not None and entry.get("lease_id") != lease_id:
        return False
    if harness_id is not None and entry.get("harness_id") != harness_id:
        return False
    try:
        writer_file(hai_home, project_root).unlink()
    except OSError:
        return False
    return True


def parse_timestamp(value: Any) -> float | None:
    """Parse an ISO-8601 timestamp into epoch seconds (None when unusable)."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def pid_alive(pid: Any) -> bool:
    """True when the process exists (an unusable pid is treated as dead)."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by somebody else
    except OSError:
        return False
    return True


def writer_is_stale(entry: dict[str, Any], *, now: float | None = None) -> bool:
    """A slot is stale when its horizon passed, its lease expired, or its writer died.

    A slot without any expiry information is *not* stale — an unknown horizon
    keeps the mutex closed until the holder releases it.
    """
    current = time.time() if now is None else now
    expires_at = parse_timestamp(entry.get("expires_at"))
    if expires_at is not None and expires_at <= current:
        return True
    lease_expires_at = parse_timestamp(entry.get("lease_expires_at"))
    if lease_expires_at is not None and lease_expires_at <= current:
        return True
    pid = entry.get("pid")
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and not pid_alive(pid):
        return True
    return False


def writer_is_attributed(entry: dict[str, Any]) -> bool:
    """True when the slot names the harness session that owns it.

    An unattributed slot (no harness id) cannot be told apart from "somebody
    else", so a plugin may take it over instead of blocking on it.
    """
    harness_id = entry.get("harness_id")
    return isinstance(harness_id, str) and bool(harness_id.strip())


def publish_writer(
    hai_home: Path,
    project_root: str,
    *,
    lease_id: str,
    session_id: str,
    harness_id: str | None,
    expires_at: str,
    lease_expires_at: str | None = None,
    pid: int | None = None,
    source: str = "hai-mcp",
) -> dict[str, Any]:
    """Publish the writer slot of a lease.

    A live slot that another lease already owns is never overwritten: the
    writer slot is a mutex and the first writer keeps it until it expires.
    A slot without a lease (a harness claim) may be replaced by a lease.
    """
    current = read_writer(hai_home, project_root)
    if current is not None and not writer_is_stale(current):
        current_lease = current.get("lease_id")
        if current_lease and current_lease != lease_id:
            return {
                "status": "held",
                "writer": current,
            }
    entry = write_writer(
        hai_home,
        project_root,
        {
            "session_id": session_id,
            "harness_id": harness_id,
            "lease_id": lease_id,
            "lease_expires_at": lease_expires_at or expires_at,
            "pid": pid,
            "expires_at": expires_at,
            "source": source,
        },
    )
    return {"status": "granted", "writer": entry}


def writer_summary(entry: dict[str, Any] | None) -> dict[str, Any] | None:
    """Compact holder description for tool results and audit lines."""
    if entry is None:
        return None
    return {
        "session_id": entry.get("session_id"),
        "harness_id": entry.get("harness_id"),
        "lease_id": entry.get("lease_id"),
        "expires_at": entry.get("expires_at"),
        "lease_expires_at": entry.get("lease_expires_at"),
        "project_root": entry.get("project_root"),
        "source": entry.get("source"),
    }

