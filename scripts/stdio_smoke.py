#!/usr/bin/env python3
"""Slice-3 stdio smoke: real MCP client against isolated HAI_HOME.

Writes a project-local artifact under evals/stdio_smoke/.
Never touches ~/.hai or global Cursor MCP config.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO = Path(__file__).resolve().parents[1]
ARTIFACT_DIR = REPO / "evals" / "stdio_smoke"

EXPECTED_TOOLS = frozenset(
    {
        "hai_health",
        "hai_status",
        "hai_preflight",
        "hai_get_next_step",
        "hai_read_artifacts",
        "hai_park",
        "hai_set_focus",
        "hai_propose_next_step",
        "hai_accept_next_step",
        "hai_checkpoint",
        "hai_recover",
        "hai_open_mission",
        "hai_bind_project",
        "hai_authorize_session",
        "hai_get_contract",
        "hai_check_activity",
        "hai_park_item",
        "hai_recontract",
        "hai_close_mission",
        "hai_intake",
        "hai_distill",
        "hai_mission_start",
        "hai_drift_check",
        "hai_proof",
        "hai_stop",
    }
)


async def _call(session: ClientSession, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = await session.call_tool(name, arguments)
    text = result.content[0].text if result.content else "{}"
    return json.loads(text)


def _same_resolved_path(left: str | Path | None, right: str | Path | None) -> bool:
    if left is None or right is None:
        return False
    return Path(left).expanduser().resolve() == Path(right).expanduser().resolve()


async def run_smoke(*, hai_home: Path, project: Path, owner_home: Path) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    # The owner channel must be isolated too: under the default nonce gate the smoke's
    # accept call issues a challenge, and that code must never land in the live ~/.hai-owner.
    env = {**os.environ, "HAI_HOME": str(hai_home), "HAI_OWNER_HOME": str(owner_home)}
    command = "uv"
    args = ["run", "--directory", str(REPO), "hai-mcp"]
    params = StdioServerParameters(command=command, args=args, env=env)

    started = time.time()
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            steps.append(
                {
                    "step": "initialize",
                    "ok": True,
                    "server": getattr(getattr(init, "serverInfo", None), "name", None),
                }
            )

            listed = await session.list_tools()
            names = sorted(t.name for t in listed.tools)
            missing = sorted(EXPECTED_TOOLS - set(names))
            extra = sorted(set(names) - EXPECTED_TOOLS)
            steps.append(
                {
                    "step": "list_tools",
                    "ok": not missing,
                    "tool_count": len(names),
                    "tools": names,
                    "missing": missing,
                    "extra": extra,
                }
            )

            health = await _call(session, "hai_health", {})
            steps.append(
                {
                    "step": "hai_health",
                    "ok": health.get("ok") is True
                    and _same_resolved_path(health.get("hai_home"), hai_home),
                    "response": health,
                }
            )

            # Gated fail-closed: integer owner_ack must not promote
            (project / "Projek-Managment").mkdir(parents=True, exist_ok=True)
            await _call(
                session,
                "hai_propose_next_step",
                {"project_path": str(project), "content": "# smoke gate\n"},
            )
            denied = await _call(
                session,
                "hai_accept_next_step",
                {"project_path": str(project), "owner_ack": 1, "reason": "smoke truthy int"},
            )
            steps.append(
                {
                    "step": "hai_accept_next_step_owner_ack_int",
                    "ok": denied.get("ok") is False and denied.get("error") == "owner_gate_required",
                    "response": denied,
                }
            )

            # Lifecycle: mission_start -> authorize -> drift (outside path)
            opened = await _call(
                session,
                "hai_mission_start",
                {
                    "problem": "write a single smoke note into out.md",
                    "artifact": "out.md",
                    "done_criteria": [
                        {"id": "c1", "description": "out.md exists", "evidence": "file"}
                    ],
                    "owner": "smoke",
                    "time_limit_hours": 1,
                    "constraints": {
                        "project_path": str(project),
                        "allowed_paths": ["."],
                        "capabilities": ["read", "write"],
                    },
                },
            )
            mid = opened.get("mission_id")
            ver = opened.get("contract_version")
            steps.append(
                {
                    "step": "hai_mission_start",
                    "ok": opened.get("ok") is True and opened.get("status") == "active" and bool(mid),
                    "response": {
                        k: opened.get(k)
                        for k in ("ok", "status", "mission_id", "contract_version", "error", "issues")
                    },
                }
            )

            auth: dict[str, Any] = {"ok": False}
            drift: dict[str, Any] = {"ok": False}
            close: dict[str, Any] = {"ok": False}
            preflight: dict[str, Any] = {"ok": False}
            if mid and ver is not None:
                # Preflight before the fan-out: it must predict the lease that the next
                # call really grants (readiness ready, no owner decision).
                preflight = await _call(
                    session,
                    "hai_preflight",
                    {
                        "mission_id": mid,
                        "contract_version": ver,
                        "agent_identity": "smoke-agent",
                        "role": "coder",
                        "contribution": "smoke write",
                        "expected_result": "out.md",
                        "duration_minutes": 30,
                        "criterion_ids": ["c1"],
                        "capabilities": ["read", "write"],
                    },
                )
                steps.append(
                    {
                        "step": "hai_preflight_ready",
                        "ok": (
                            preflight.get("ok") is True
                            and preflight.get("readiness") == "ready"
                            and preflight.get("owner_decision") is None
                        ),
                        "response": {
                            k: preflight.get(k)
                            for k in ("ok", "readiness", "owner_decision", "next_action", "error")
                        },
                    }
                )
                auth = await _call(
                    session,
                    "hai_authorize_session",
                    {
                        "mission_id": mid,
                        "contract_version": ver,
                        "agent_identity": "smoke-agent",
                        "role": "coder",
                        "contribution": "smoke write",
                        "expected_result": "out.md",
                        "duration_minutes": 30,
                        "criterion_ids": ["c1"],
                        "capabilities": ["read", "write"],
                    },
                )
                steps.append(
                    {
                        "step": "hai_authorize_session",
                        "ok": auth.get("ok") is True and bool(auth.get("session_id")),
                        "response": {
                            k: auth.get(k) for k in ("ok", "session_id", "error", "message")
                        },
                    }
                )
                sid = auth.get("session_id")
                if sid:
                    drift = await _call(
                        session,
                        "hai_drift_check",
                        {
                            "session_id": sid,
                            "activity_step": "touching secrets",
                            "criterion_id": "c1",
                            "affected_paths": ["/etc/passwd"],
                            "declares_blocker": True,
                        },
                    )
                    steps.append(
                        {
                            "step": "hai_drift_check_outside_path",
                            "ok": (
                                drift.get("classification") == "drift"
                                and drift.get("required_action") == "stop"
                            ),
                            "response": {
                                k: drift.get(k)
                                for k in (
                                    "ok",
                                    "classification",
                                    "required_action",
                                    "reason",
                                    "error",
                                )
                            },
                        }
                    )
                    evidence = project / "out.md"
                    evidence.write_text("stdio smoke evidence\n", encoding="utf-8")
                    close = await _call(
                        session,
                        "hai_close_mission",
                        {
                            "mission_id": mid,
                            "contract_version": ver,
                            "closure": "completed",
                            "outcome_summary": "stdio smoke completed with local evidence",
                            "evidence": {"c1": {"path": str(evidence)}},
                        },
                    )
                    steps.append(
                        {
                            "step": "hai_close_mission_completed",
                            "ok": (
                                close.get("ok") is True
                                and close.get("status") == "completed"
                                and "c1" in close.get("verified_criteria", {})
                            ),
                            "response": {
                                k: close.get(k)
                                for k in (
                                    "ok",
                                    "status",
                                    "mission_id",
                                    "verified_criteria",
                                    "error",
                                )
                            },
                        }
                    )

    elapsed_ms = int((time.time() - started) * 1000)
    all_ok = all(s.get("ok") for s in steps)
    return {
        "ok": all_ok,
        "exit_code": 0 if all_ok else 1,
        "elapsed_ms": elapsed_ms,
        "command": [command, *args],
        "env_boundary": {
            "HAI_HOME": str(hai_home),
            "HAI_OWNER_HOME": str(owner_home),
            "project_path": str(project),
            "cwd": str(REPO),
            "touches_live_dot_hai": False,
            "touches_live_dot_hai_owner": False,
        },
        "steps": steps,
    }


def write_artifact(payload: dict[str, Any], *, artifact_dir: Path = ARTIFACT_DIR) -> Path:
    artifact_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    stamped = artifact_dir / f"smoke-{stamp}.json"
    latest = artifact_dir / "latest.json"
    text = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    stamped.write_text(text, encoding="utf-8")
    latest.write_text(text, encoding="utf-8")
    return latest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hai-home",
        type=Path,
        default=None,
        help="Isolated HAI_HOME (default: fresh /tmp dir)",
    )
    parser.add_argument(
        "--owner-home",
        type=Path,
        default=None,
        help="Isolated HAI_OWNER_HOME (default: <hai-home>-owner, i.e. next to it, never inside)",
    )
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=ARTIFACT_DIR,
        help="Directory for smoke results (default: project evals/stdio_smoke)",
    )
    args = parser.parse_args(argv)

    hai_home = args.hai_home or Path(tempfile.mkdtemp(prefix="hai-mcp-stdio-smoke-"))
    hai_home.mkdir(parents=True, exist_ok=True)
    owner_home = args.owner_home or hai_home.parent / f"{hai_home.name}-owner"
    project = hai_home / "project"
    project.mkdir(parents=True, exist_ok=True)
    (project / "out.md").write_text("smoke\n", encoding="utf-8")

    try:
        payload = asyncio.run(run_smoke(hai_home=hai_home, project=project, owner_home=owner_home))
    except Exception as exc:  # noqa: BLE001 — smoke must record failure
        payload = {
            "ok": False,
            "exit_code": 2,
            "error": f"{type(exc).__name__}: {exc}",
            "env_boundary": {"HAI_HOME": str(hai_home), "project_path": str(project)},
            "steps": [],
        }

    path = write_artifact(payload, artifact_dir=args.artifact_dir)
    print(json.dumps({"artifact": str(path), "ok": payload.get("ok"), "exit_code": payload.get("exit_code")}, indent=2))
    return int(payload.get("exit_code", 1))


if __name__ == "__main__":
    sys.exit(main())
