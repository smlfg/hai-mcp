"""Harness-independent PreToolUse gate helpers.

Claude Code and Codex send different hook payloads on stdin but expect the same
decision contract. This module normalises both into one call description
(session, tool, write targets); the decision itself belongs to the control
plane (hai_pretooluse_gate), never to the harness.

Fail-closed rules that live here:

* an unknown tool name counts as a write-capable tool,
* an unknown MCP tool counts as a write-capable tool,
* a write-capable tool without a resolvable target still needs a lease;
  only the path-scope check is skipped when no target can be derived.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
from dataclasses import dataclass, field
from typing import Any

# The harness session id is not a valid hai-mcp identifier (uuids, "thr_..."),
# so the lease binding uses a stable, ident-safe digest instead.
HARNESS_KEY_PREFIX = "h-"
HARNESS_KEY_HEX_LEN = 12

# Every tool this server exposes. A call to one of them is governed by
# hai-mcp's own gates (owner gate, lease checks), so the hook stays silent.
CONTROL_PLANE_TOOL_NAMES = frozenset(
    {
        "hai_accept_next_step",
        "hai_authorize_session",
        "hai_bind_project",
        "hai_check_activity",
        "hai_checkpoint",
        "hai_close_mission",
        "hai_distill",
        "hai_drift_check",
        "hai_get_contract",
        "hai_get_next_step",
        "hai_health",
        "hai_intake",
        "hai_mission_start",
        "hai_open_mission",
        "hai_park",
        "hai_park_item",
        "hai_pretooluse_gate",
        "hai_proof",
        "hai_propose_next_step",
        "hai_read_artifacts",
        "hai_recontract",
        "hai_recover",
        "hai_set_focus",
        "hai_status",
        "hai_stop",
    }
)

# Built-in harness tools that only read.
READ_ONLY_TOOL_NAMES = frozenset(
    {
        "cat",
        "exitplanmode",
        "fetch",
        "glob",
        "grep",
        "listdir",
        "listfiles",
        "ls",
        "notebookread",
        "read",
        "search",
        "task",
        "todoread",
        "webfetch",
        "websearch",
    }
)

# Tool names that write (Claude Code, Codex and common MCP spellings).
WRITE_TOOL_NAMES = frozenset(
    {
        "apply_patch",
        "bash",
        "edit",
        "exec_command",
        "multiedit",
        "notebookedit",
        "powershell",
        "write",
    }
)

# MCP tool names whose last segment starts with one of these verbs are reads.
READ_VERB_PREFIXES = (
    "cat",
    "count",
    "describe",
    "exists",
    "fetch",
    "find",
    "get",
    "glob",
    "grep",
    "info",
    "inspect",
    "list",
    "ls",
    "preview",
    "query",
    "read",
    "search",
    "show",
    "stat",
    "view",
)

# Direct arguments that name a file the call would touch.
DIRECT_PATH_KEYS = (
    "file_path",
    "notebook_path",
    "path",
    "filepath",
    "absolute_path",
    "target_file",
    "target_path",
    "destination_path",
    "dest_path",
    "source_path",
)

# Arguments that carry a list of files.
LIST_PATH_KEYS = ("paths", "files", "file_paths")

# Shell commands that write. Only these (plus redirections) contribute path
# targets; a read-only shell command is still lease-gated, but its arguments
# are not scope-checked.
WRITE_COMMANDS = frozenset(
    {
        "awk",
        "chgrp",
        "chmod",
        "chown",
        "cp",
        "dd",
        "install",
        "ln",
        "mkdir",
        "mv",
        "patch",
        "perl",
        "rm",
        "rmdir",
        "rsync",
        "sed",
        "shred",
        "tee",
        "touch",
        "truncate",
        "unzip",
    }
)

# git subcommands that change the working tree or the object store.
GIT_WRITE_SUBCOMMANDS = frozenset(
    {
        "add",
        "am",
        "apply",
        "bisect",
        "checkout",
        "cherry-pick",
        "clean",
        "clone",
        "commit",
        "config",
        "fetch",
        "filter-branch",
        "gc",
        "init",
        "merge",
        "mv",
        "notes",
        "pull",
        "push",
        "rebase",
        "repack",
        "reset",
        "restore",
        "revert",
        "rm",
        "stash",
        "switch",
        "tag",
        "update-index",
        "worktree",
    }
)

# Commands whose output flag decides whether they write.
OUTPUT_FLAG_COMMANDS = frozenset({"curl", "wget"})
OUTPUT_FLAGS = ("-o", "-O", "--output", "--output-document", "-P", "--directory-prefix")

_PATCH_FILE_RE = re.compile(
    r"^\*\*\*\s+(?:Add|Update|Delete|Move)\s+File:\s*(.+?)\s*$",
    re.MULTILINE,
)
_REDIRECT_RE = re.compile(r"(?:^|[^0-9<>])>>?\s*([^\s;|&]+)")


class HookPayloadError(ValueError):
    """The harness payload could not be read as a tool call."""


@dataclass(frozen=True)
class HookCall:
    """One normalised tool call from a harness hook."""

    harness_session_id: str
    tool_name: str
    tool_input: dict[str, Any] = field(default_factory=dict)
    cwd: str | None = None
    event: str = "PreToolUse"


def harness_key(harness_session_id: str) -> str:
    """Stable, ident-safe binding key for a harness session id.

    The digest keeps the lease binding (harness_id) inside the identifier
    space that hai-mcp accepts, while the harness and the control plane can
    compute it independently.
    """
    raw = str(harness_session_id or "").strip()
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"{HARNESS_KEY_PREFIX}{digest[:HARNESS_KEY_HEX_LEN]}"


def parse_hook_payload(payload: Any) -> HookCall:
    """Normalise a Claude Code / Codex hook payload into a HookCall."""
    if not isinstance(payload, dict):
        raise HookPayloadError("hook payload must be a JSON object")

    session_id = _first_str(payload, "session_id", "sessionId", "conversation_id")
    tool_name = _first_str(payload, "tool_name", "toolName", "name")
    raw_input = payload.get("tool_input", payload.get("toolInput", payload.get("arguments")))
    tool_input: dict[str, Any] = raw_input if isinstance(raw_input, dict) else {}
    cwd = _first_str(payload, "cwd", "working_directory")
    event = _first_str(payload, "hook_event_name", "hookEventName") or "PreToolUse"
    return HookCall(
        harness_session_id=session_id,
        tool_name=tool_name,
        tool_input=tool_input,
        cwd=cwd,
        event=event,
    )


def classify_tool(tool_name: str) -> str:
    """Classify a tool call as read, write or control_plane.

    Unknown names are treated as writes: the gate fails closed.
    """
    name = str(tool_name or "").strip()
    if not name:
        return "write"
    lower = name.lower()
    tail = lower.rsplit("__", 1)[-1]
    if tail in CONTROL_PLANE_TOOL_NAMES or tail.startswith("hai_"):
        return "control_plane"
    if lower in READ_ONLY_TOOL_NAMES or tail in READ_ONLY_TOOL_NAMES:
        return "read"
    if lower.startswith("mcp__"):
        return "read" if tail.startswith(READ_VERB_PREFIXES) else "write"
    if lower in WRITE_TOOL_NAMES:
        return "write"
    return "write"


def extract_write_targets(call: HookCall) -> list[str]:
    """Paths the call would write, resolved against the session cwd.

    Best effort by design: a shell command that mentions no path yields no
    target, and the lease check still applies. Paths are returned in the
    order they were found, without duplicates.
    """
    raw: list[str] = []
    tool_input = call.tool_input

    for key in DIRECT_PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            raw.append(value.strip())

    for key in LIST_PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, list):
            raw.extend(_paths_from_items(value))

    for key in ("edits", "operations", "changes"):
        value = tool_input.get(key)
        if isinstance(value, list):
            raw.extend(_paths_from_items(value))

    command = tool_input.get("command")
    if isinstance(command, str) and command.strip():
        raw.extend(_command_write_targets(command))

    resolved: list[str] = []
    for item in raw:
        path = _resolve_against_cwd(item, call.cwd)
        if path and path not in resolved:
            resolved.append(path)
    return resolved


def deny_output(reason: str) -> str:
    """Hook output that blocks the tool call in Claude Code and Codex."""
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
    return json.dumps(payload, ensure_ascii=False)


def _first_str(payload: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _paths_from_items(items: list[Any]) -> list[str]:
    found: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            found.append(item.strip())
        elif isinstance(item, dict):
            for key in DIRECT_PATH_KEYS:
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    found.append(value.strip())
    return found


def _resolve_against_cwd(raw: str, cwd: str | None) -> str:
    text = str(raw).strip()
    if not text:
        return ""
    if text.startswith("~"):
        text = os.path.expanduser(text)
    if not os.path.isabs(text) and cwd:
        text = os.path.join(str(cwd), text)
    return os.path.normpath(text)


def _command_write_targets(command: str) -> list[str]:
    text = command.strip()
    if not text:
        return []

    patch_paths = [p.strip() for p in _PATCH_FILE_RE.findall(text) if p.strip()]
    if patch_paths:
        return patch_paths

    if not _command_is_write(text):
        return []

    tokens = _shell_tokens(text)
    if not tokens:
        return []

    redirects = [m.strip().strip("'\"") for m in _REDIRECT_RE.findall(text)]
    targets = list(redirects)

    name = os.path.basename(tokens[0]).lower()
    args = [t for t in tokens[1:] if not t.startswith("-")]
    if name in ("cp", "mv", "install", "ln") and args:
        targets.append(args[-1])
    elif name in ("rm", "rmdir", "mkdir", "touch", "chmod", "chown", "truncate", "tee", "shred"):
        targets.extend(args)
    elif name in ("sed", "awk", "perl", "rsync", "patch") and args:
        targets.append(args[-1])

    for token in tokens:
        if _looks_like_path(token):
            targets.append(token)

    return [t for t in targets if t]


def _command_is_write(text: str) -> bool:
    if _REDIRECT_RE.search(text):
        return True
    tokens = _shell_tokens(text)
    if not tokens:
        return False
    name = os.path.basename(tokens[0]).lower()
    if name in WRITE_COMMANDS:
        return True
    if name in OUTPUT_FLAG_COMMANDS:
        return any(token in OUTPUT_FLAGS for token in tokens[1:])
    if name == "git":
        for token in tokens[1:]:
            if token.startswith("-"):
                continue
            return token.lower() in GIT_WRITE_SUBCOMMANDS
        return False
    if name in ("sed", "awk", "perl"):
        return any(token.startswith("-i") for token in tokens[1:])
    return False


def _shell_tokens(text: str) -> list[str]:
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return [t for t in re.split(r"[\s;|&]+", text) if t]


def _looks_like_path(token: str) -> bool:
    if not token or token.startswith("-"):
        return False
    if "://" in token:
        return False
    if token.startswith("/"):
        return True
    if token.startswith("~"):
        return True
    return "/" in token
