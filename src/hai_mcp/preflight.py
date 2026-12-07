"""Read-only preflight contract for the orchestrator.

The orchestrator asks HAI before a worker fan-out: may this work step run, and if
not, who has to act? The answer is one of three values:

- "ready": HAI authorizes the step and the runtime can execute it.
- "owner_decision_required": exactly one owner decision opens the gate
  (abandon, recontract, device mount).
- "environment_blocked": the step cannot run in the current runtime - worker
  permissions, sandbox, missing binary, unreadable input, or HAI
  capacity/lease contention. No owner round-trip is needed unless a finding
  says so.

Deciding order: environment first, owner second. A runtime blocker can be cleared
by the orchestrator itself, while an owner round-trip costs human time - and the
pending owner decision stays visible in the report either way, so nothing is
hidden behind the headline value.

Pure functions only: the caller supplies the snapshots. HAI stays a contract
kernel, never an agent runtime - it never starts a worker and never bypasses a
foreign security boundary.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

READY = "ready"
OWNER_DECISION_REQUIRED = "owner_decision_required"
ENVIRONMENT_BLOCKED = "environment_blocked"
READINESS_VALUES = (READY, OWNER_DECISION_REQUIRED, ENVIRONMENT_BLOCKED)

BLOCKER = "blocker"
INFO = "info"
WARNING = "warning"

# Flags that weaken the *client's* own permission boundary. HAI never removes them
# and never asks the owner to wave them through; it only names the conflict.
PERMISSION_WEAKENING_FLAGS = (
    "--auto",
    "--yolo",
    "--dangerously-skip-permissions",
    "--full-auto",
    "--no-sandbox",
)


def finding(
    code: str,
    severity: str,
    message: str,
    *,
    remedy: str | None = None,
    owner_decision_required: bool = False,
    **extra: Any,
) -> dict[str, Any]:
    """One structured finding. severity is blocker | warning | info."""
    out: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "message": message,
        "owner_decision_required": bool(owner_decision_required),
    }
    if remedy:
        out["remedy"] = remedy
    out.update(extra)
    return out


def decide_readiness(
    *,
    owner_decision: dict[str, Any] | None,
    hai_blocked: bool,
    environment_blocked: bool,
) -> str:
    """Map the findings onto exactly one of the three readiness values."""
    if environment_blocked:
        return ENVIRONMENT_BLOCKED
    if owner_decision is not None:
        return OWNER_DECISION_REQUIRED
    if hai_blocked:
        return ENVIRONMENT_BLOCKED
    return READY


def _is_under(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def check_worker_command(command: str | None) -> dict[str, Any]:
    """Is the worker binary resolvable at all? Read-only: it is never started."""
    cmd = str(command or "").strip()
    if not cmd:
        return {
            "check": "worker_command",
            "status": "skipped",
            "detail": "no worker_command given; the harness binary was not checked",
        }
    resolved = shutil.which(cmd)
    if resolved is None:
        return {
            "check": "worker_command",
            "status": "blocked",
            "command": cmd,
            "detail": f"worker command {cmd!r} is not resolvable on PATH",
            "remedy": (
                f"install {cmd!r} or pass another worker_command; "
                "HAI never starts the worker itself"
            ),
        }
    return {
        "check": "worker_command",
        "status": "ok",
        "command": cmd,
        "path": resolved,
        "detail": f"worker command {cmd!r} resolves to {resolved}",
    }


def check_worktree(worktree_path: str | None) -> dict[str, Any]:
    """Is the sandbox root of the worker usable? Read-only."""
    raw = str(worktree_path or "").strip()
    if not raw:
        return {
            "check": "worktree",
            "status": "skipped",
            "detail": "no worktree_path given; the sandbox root was not checked",
        }
    path = Path(raw).expanduser()
    if not path.exists():
        return {
            "check": "worktree",
            "status": "blocked",
            "path": str(path),
            "detail": f"worktree path does not exist: {path}",
            "remedy": "create or mount the worktree before the fan-out",
        }
    if not path.is_dir():
        return {
            "check": "worktree",
            "status": "blocked",
            "path": str(path),
            "detail": f"worktree path is not a directory: {path}",
            "remedy": "point worktree_path at the sandbox root of the worker",
        }
    if not os.access(path, os.R_OK | os.X_OK):
        return {
            "check": "worktree",
            "status": "blocked",
            "path": str(path),
            "detail": f"worktree path is not readable: {path}",
            "remedy": "make the worktree readable for the worker or pick another sandbox root",
        }
    return {
        "check": "worktree",
        "status": "ok",
        "path": str(path),
        "detail": f"worktree path is readable: {path}",
    }


def check_reference_paths(
    reference_paths: list[str] | None,
    worktree_path: str | None,
) -> list[dict[str, Any]]:
    """Can the worker read the inputs it needs?

    A reference outside the declared worktree is reported as blocked: a sandboxed
    worker usually cannot see it, and the bounded alternative (a mirrored,
    read-only input path inside the worktree) is named explicitly.
    """
    checks: list[dict[str, Any]] = []
    worktree = Path(str(worktree_path)).expanduser() if worktree_path else None
    for raw in reference_paths or []:
        item = str(raw or "").strip()
        if not item:
            continue
        path = Path(item).expanduser()
        if not path.exists():
            checks.append(
                {
                    "check": "reference_path",
                    "status": "blocked",
                    "path": item,
                    "detail": f"reference path does not exist: {item}",
                    "remedy": "pass the real reference path or mirror it into the worktree",
                }
            )
            continue
        if not os.access(path, os.R_OK):
            checks.append(
                {
                    "check": "reference_path",
                    "status": "blocked",
                    "path": item,
                    "detail": f"reference path is not readable: {item}",
                    "remedy": "make the reference readable for the worker",
                }
            )
            continue
        if worktree is not None and not _is_under(path.resolve(), worktree.resolve()):
            checks.append(
                {
                    "check": "reference_path",
                    "status": "blocked",
                    "path": item,
                    "detail": f"reference path lies outside the declared worktree: {item}",
                    "remedy": (
                        "a sandboxed worker usually cannot read outside its worktree - "
                        "choose a bounded read-only input path (a mirrored copy inside "
                        "the worktree) or declare a wider worktree"
                    ),
                }
            )
            continue
        checks.append(
            {
                "check": "reference_path",
                "status": "ok",
                "path": item,
                "detail": f"reference path is readable: {item}",
            }
        )
    return checks


def check_worker_flags(worker_flags: list[str] | None) -> dict[str, Any]:
    """Name - never remove - flags that weaken the client's own permission boundary."""
    flags = [str(f).strip() for f in (worker_flags or []) if str(f).strip()]
    if not flags:
        return {"check": "worker_flags", "status": "skipped", "detail": "no worker_flags given"}
    weakened = [f for f in flags if f in PERMISSION_WEAKENING_FLAGS]
    if weakened:
        return {
            "check": "worker_flags",
            "status": "warning",
            "flags": flags,
            "weakening_flags": weakened,
            "detail": (
                "requested flags weaken the client's own permission boundary: "
                + ", ".join(weakened)
            ),
            "remedy": (
                "HAI does not bypass a foreign security boundary - run the worker "
                "inside its sandbox and pass the needed inputs as bounded read-only paths"
            ),
        }
    return {
        "check": "worker_flags",
        "status": "ok",
        "flags": flags,
        "detail": "requested flags do not weaken the client's permission boundary",
    }


def environment_report(
    *,
    worker_command: str | None = None,
    worktree_path: str | None = None,
    reference_paths: list[str] | None = None,
    worker_flags: list[str] | None = None,
) -> dict[str, Any]:
    """External executability of the worker - checked separately from HAI authorization."""
    checks: list[dict[str, Any]] = [
        check_worker_command(worker_command),
        check_worktree(worktree_path),
    ]
    checks.extend(check_reference_paths(reference_paths, worktree_path))
    checks.append(check_worker_flags(worker_flags))

    findings: list[dict[str, Any]] = []
    for check in checks:
        status = check.get("status")
        if status == "blocked":
            findings.append(
                finding(
                    "worker_environment_blocked",
                    BLOCKER,
                    str(check.get("detail", "")),
                    remedy=check.get("remedy"),
                    check=check.get("check"),
                    path=check.get("path"),
                )
            )
        elif status == "warning":
            findings.append(
                finding(
                    "worker_permission_boundary",
                    WARNING,
                    str(check.get("detail", "")),
                    remedy=check.get("remedy"),
                    flags=check.get("weakening_flags"),
                )
            )
    blocked = any(check.get("status") == "blocked" for check in checks)
    return {
        "status": "blocked" if blocked else "ready",
        "checks": checks,
        "findings": findings,
    }

