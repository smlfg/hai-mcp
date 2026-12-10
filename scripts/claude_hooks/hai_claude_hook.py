#!/usr/bin/env python3
"""Claude Code hooks for deterministic HAI context and mutation gating."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import sys
from datetime import datetime, timezone
from typing import Any


HAI_HOME = Path(os.environ.get("HAI_HOME", "~/.hai")).expanduser()
MUTATING_TOOLS = {"Agent", "Write", "Edit", "MultiEdit", "NotebookEdit"}
READ_COMMANDS = {
    "basename", "cat", "cd", "cut", "dirname", "du", "echo", "false", "file",
    "find", "git", "grep", "head", "jq", "ls", "md5", "md5sum", "nl", "pwd",
    "printf", "readlink", "realpath", "rg", "sed", "shasum", "sort", "stat",
    "tail", "test", "true", "uname", "uniq", "wc", "which",
}
READ_GIT = {
    "branch", "diff", "grep", "log", "ls-files", "ls-tree", "merge-base", "remote",
    "rev-list", "rev-parse", "show", "status", "tag",
}
CONTROL = {"&&", "||", ";", "|"}
SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
MISSION_ID = re.compile(r"^M-[A-Za-z0-9-]+$")


class StateError(RuntimeError):
    pass


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise StateError(f"cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise StateError(f"expected JSON object in {path}")
    return value


def active_state() -> tuple[dict[str, Any], dict[str, Any], Path] | None:
    pointer_path = HAI_HOME / "missions" / "active_mission.json"
    if not pointer_path.exists():
        return None
    pointer = read_json(pointer_path)
    mission_id = pointer.get("mission_id")
    if pointer.get("status") != "active" or not isinstance(mission_id, str):
        return None
    if not MISSION_ID.fullmatch(mission_id):
        raise StateError("active mission id is invalid")
    mission_dir = HAI_HOME / "missions" / mission_id
    meta = read_json(mission_dir / "mission.json")
    if meta.get("status") != "active" or meta.get("mission_id") != mission_id:
        raise StateError("active mission pointer and mission metadata disagree")
    version = meta.get("current_version")
    if not isinstance(version, int) or version < 1:
        raise StateError("active mission contract version is invalid")
    contract = read_json(mission_dir / "contracts" / f"v{version}.json")
    if contract.get("status") != "active" or contract.get("mission_id") != mission_id:
        raise StateError("active mission contract is invalid")
    return meta, contract, mission_dir


def session_mode(session_id: str) -> str | None:
    if not SESSION_ID.fullmatch(session_id):
        raise StateError("Claude session id is invalid")
    marker = HAI_HOME / "claude-sessions" / f"{session_id}.json"
    if not marker.exists():
        return None
    mode = read_json(marker).get("mode")
    if mode != "read-only":
        raise StateError(f"unsupported Claude session mode: {mode!r}")
    return mode


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def authorized_lease(mission_dir: Path, contract: dict[str, Any], session_id: str) -> dict[str, Any] | None:
    sessions = mission_dir / "sessions"
    if not sessions.is_dir():
        return None
    now = datetime.now(timezone.utc)
    for path in sessions.glob("*.json"):
        lease = read_json(path)
        if lease.get("harness_id") != session_id or lease.get("status") != "active":
            continue
        if lease.get("mission_id") != contract.get("mission_id"):
            continue
        if lease.get("contract_version") != contract.get("contract_version"):
            continue
        expires = parse_time(lease.get("expires_at"))
        if expires is not None and expires > now:
            return lease
    return None


def shell_commands(command: str) -> list[list[str]] | None:
    if not command.strip() or "\n" in command or "`" in command or "$(" in command:
        return None
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars="|;&<>")
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return None
    if any(token in {">", ">>", "<", "<<", "&", "&>"} for token in tokens):
        return None
    commands: list[list[str]] = [[]]
    for token in tokens:
        if token in CONTROL:
            if not commands[-1]:
                return None
            commands.append([])
        elif token in {"(", ")", "{", "}"}:
            return None
        else:
            commands[-1].append(token)
    return commands if commands and commands[-1] else None


def is_read_only_bash(command: Any) -> bool:
    if not isinstance(command, str):
        return False
    commands = shell_commands(command)
    if not commands:
        return False
    for words in commands:
        index = 0
        while index < len(words) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[index]):
            index += 1
        if index >= len(words):
            return False
        executable = Path(words[index]).name
        args = words[index + 1 :]
        if executable not in READ_COMMANDS:
            return False
        if executable == "sed" and any(arg == "-i" or arg.startswith("-i") for arg in args):
            return False
        if executable == "find" and any(arg in {"-delete", "-exec", "-execdir", "-ok", "-okdir"} for arg in args):
            return False
        if executable == "git":
            positional = [arg for arg in args if not arg.startswith("-")]
            if not positional or positional[0] not in READ_GIT:
                return False
            subcommand = positional[0]
            if subcommand in {"branch", "tag"} and len(positional) != 1:
                return False
            if subcommand == "remote" and not (len(positional) == 1 or positional[1] == "get-url"):
                return False
            if any(arg in {"--ext-diff", "--output", "-o"} for arg in args):
                return False
    return True


def compact(value: Any, limit: int = 260) -> str:
    text = " ".join(str(value or "nicht angegeben").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def context_block(session_id: str) -> str:
    state = active_state()
    if state is None:
        return "HAI: Keine Mission. Erst Mission starten oder Session explizit read-only markieren."
    _, contract, mission_dir = state
    lease = authorized_lease(mission_dir, contract, session_id)
    criteria = contract.get("done_criteria") if isinstance(contract.get("done_criteria"), list) else []
    open_points = [item.get("description") for item in criteria if isinstance(item, dict) and item.get("description")]
    decisions = contract.get("non_goals") if isinstance(contract.get("non_goals"), list) else []
    lines = [
        "HAI-MISSION (kanonischer Dateistand)",
        f"Mission: {compact(contract.get('mission_id'), 80)} / Vertrag v{contract.get('contract_version')}",
        f"Claude-Session (als harness_id autorisieren): {compact(session_id, 200)}",
        f"Auftrag: {compact(contract.get('objective'))}",
        f"Aktueller Schritt: {compact(lease.get('contribution') if lease else 'Session noch nicht autorisiert')}",
        f"Autorisierung: {'aktiv' if lease else 'fehlt für diese Claude-Session'}",
        "Entscheidungen (wörtlich):",
    ]
    lines.extend(f"- {compact(item, 200)}" for item in decisions[:3])
    lines.append("Offene Punkte:")
    lines.extend(f"- {compact(item, 200)}" for item in open_points[:3])
    lines.append("Stop-Kriterium: bei Contract-Drift stoppen; Abschluss erst mit Beleg für alle Done-Kriterien.")
    return "\n".join(lines[:15])


def emit_context(payload: dict[str, Any]) -> int:
    session_id = str(payload.get("session_id") or "")
    try:
        context = context_block(session_id)
    except StateError as exc:
        context = f"HAI-Zustand unlesbar: {exc}. Verändernde Arbeit ist fail-closed."
    event = payload.get("hook_event_name")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}))
    return 0


def deny(reason: str) -> int:
    print(f"HAI BLOCKIERT: {reason}", file=sys.stderr)
    return 2


def pre_tool(payload: dict[str, Any]) -> int:
    tool = payload.get("tool_name")
    mutating = tool in MUTATING_TOOLS
    if tool == "Bash":
        mutating = not is_read_only_bash((payload.get("tool_input") or {}).get("command"))
    if not mutating:
        return 0
    session_id = str(payload.get("session_id") or "")
    try:
        if session_mode(session_id) == "read-only":
            return deny("Diese Session ist explizit read-only; verändernde Tools sind nicht erlaubt.")
        state = active_state()
        if state is None:
            return deny("Keine aktive HAI-Mission. Starte und autorisiere zuerst eine Mission oder markiere die Session read-only.")
        _, contract, mission_dir = state
        if authorized_lease(mission_dir, contract, session_id) is None:
            return deny(f"Aktive Mission gefunden, aber keine gültige Lease. Rufe hai_authorize_session mit harness_id={session_id!r} auf.")
        return 0
    except Exception as exc:  # mutating path must fail closed on every hook failure
        return deny(f"HAI-Hookfehler (fail-closed): {type(exc).__name__}: {exc}")


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception as exc:
        print(f"HAI BLOCKIERT: ungültige Hook-Eingabe (fail-closed): {exc}", file=sys.stderr)
        return 2
    event = payload.get("hook_event_name")
    if event in {"SessionStart", "UserPromptSubmit"}:
        return emit_context(payload)
    if event == "PreToolUse":
        return pre_tool(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
