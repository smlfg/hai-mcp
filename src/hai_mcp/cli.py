"""Command line entry point for HAI-MCP.

`hai hook-pretooluse` is the harness gate: it reads a PreToolUse hook payload
from stdin, asks the control plane whether the calling session may write, and
prints the decision for Claude Code and Codex.

Silence means "no objection" — the harness permission flow continues exactly as
before. A denial is printed as a PreToolUse decision, which blocks the tool
call in every permission mode, including bypassPermissions.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from hai_mcp.control_plane_client import ControlPlaneError, call_tool
from hai_mcp.hook_gate import (
    HookPayloadError,
    classify_tool,
    deny_output,
    extract_write_targets,
    parse_hook_payload,
)

DEFAULT_CONTROL_PLANE_URL = "http://127.0.0.1:8765/mcp"
DEFAULT_TIMEOUT_SECONDS = 10.0
GATE_TOOL = "hai_pretooluse_gate"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hai", description="HAI-MCP command line")
    sub = parser.add_subparsers(dest="command", required=True)

    hook = sub.add_parser(
        "hook-pretooluse",
        help="PreToolUse gate for Claude Code and Codex (reads the hook JSON on stdin)",
    )
    hook.add_argument(
        "--url",
        default=os.environ.get("HAI_CONTROL_PLANE_URL", DEFAULT_CONTROL_PLANE_URL),
        help="Control plane endpoint (env HAI_CONTROL_PLANE_URL)",
    )
    hook.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("HAI_HOOK_TIMEOUT", DEFAULT_TIMEOUT_SECONDS)),
        help="Seconds to wait for the control plane (env HAI_HOOK_TIMEOUT)",
    )
    hook.add_argument(
        "--harness-session-id",
        default=None,
        help="Override the harness session id from the hook payload",
    )
    hook.add_argument(
        "--tool-name",
        default=None,
        help="Override the tool name from the hook payload",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "hook-pretooluse":
        return hook_pretooluse(args)
    parser.error(f"unknown command: {args.command}")
    return 2


def hook_pretooluse(args: argparse.Namespace) -> int:
    """Run the gate. Prints a decision only when the call must be blocked."""
    raw = sys.stdin.read()
    try:
        payload: Any = json.loads(raw) if raw.strip() else None
    except ValueError as exc:
        _deny(
            "HAI-MCP blocked this write: the hook payload was not valid JSON "
            f"({exc}). Blocked fail closed."
        )
        return 0

    try:
        call = parse_hook_payload(payload)
    except HookPayloadError as exc:
        _deny(f"HAI-MCP blocked this write: {exc}. Blocked fail closed.")
        return 0

    session_id = str(args.harness_session_id or call.harness_session_id or "")
    tool_name = str(args.tool_name or call.tool_name or "")

    # Reads and calls into hai-mcp itself are not gated here: reads do not
    # write, and hai-mcp's own tools carry their own gates (owner gate, lease).
    if classify_tool(tool_name) in ("read", "control_plane"):
        _debug(f"hai hook-pretooluse: no gate for {tool_name!r}")
        return 0

    targets = extract_write_targets(call)
    try:
        decision = call_tool(
            str(args.url),
            GATE_TOOL,
            {
                "harness_session_id": session_id,
                "target_paths": targets,
                "tool_name": tool_name,
                "cwd": call.cwd,
            },
            token=os.environ.get("HAI_HTTP_TOKEN"),
            timeout=float(args.timeout),
        )
    except ControlPlaneError as exc:
        _deny(
            f"HAI-MCP blocked this write: the control plane at {args.url} is not "
            f"reachable ({exc}). Failing closed — start it with "
            "'hai-mcp --transport streamable-http' and retry."
        )
        return 0

    verdict = str(decision.get("decision") or "deny")
    if verdict != "allow":
        _deny(str(decision.get("reason") or "HAI-MCP blocked this write (fail closed)."))
        return 0

    _debug(f"hai hook-pretooluse: allow {tool_name!r} targets={targets}")
    return 0


def _deny(reason: str) -> None:
    sys.stdout.write(deny_output(reason) + "\n")
    sys.stdout.flush()


def _debug(message: str) -> None:
    if os.environ.get("HAI_HOOK_DEBUG", "").strip() in ("1", "true", "yes"):
        sys.stderr.write(message + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
