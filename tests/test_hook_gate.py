"""PreToolUse gate: harness normalisation and the control-plane decision."""

from __future__ import annotations

import re
from pathlib import Path

from hai_mcp.config import Config
from hai_mcp.hook_gate import (
    classify_tool,
    extract_write_targets,
    harness_key,
    parse_hook_payload,
)
from hai_mcp.state import ControlPlane

IDENT_RE = re.compile(r"^[a-z][a-z0-9-]{1,63}$")


def _plane(tmp_path: Path) -> ControlPlane:
    # The owner gate is irrelevant for the gate itself; keep it cheap.
    return ControlPlane(Config(hai_home=tmp_path / "hai_home", owner_gate="ack_legacy"))


def _open_mission(
    plane: ControlPlane,
    project: Path,
    allowed_paths: list[str] | None = None,
    max_parallel: int = 1,
) -> dict:
    return plane.open_mission(
        objective="Enforce the lease before any write",
        artifact="Projek-Managment/NEXT_STEP.md",
        done_criteria=[{"id": "dc-1", "description": "gate denies without a lease"}],
        non_goals=["no policy language"],
        constraints={
            "project_path": str(project),
            "allowed_paths": allowed_paths or [],
            "max_parallel_sessions": max_parallel,
        },
        owner="samuel",
    )


def _authorize(plane: ControlPlane, mission_id: str, harness_id: str, minutes: int = 60) -> dict:
    return plane.authorize_session(
        mission_id=mission_id,
        contract_version=1,
        agent_identity="codex-pane-1",
        role="implementer",
        contribution="implement the gate",
        expected_result="writes are blocked without a lease",
        duration_minutes=minutes,
        capabilities=None,
        criterion_ids=["dc-1"],
        harness_id=harness_id,
    )


# --- harness normalisation ---


def test_harness_key_is_stable_and_identifier_safe() -> None:
    key = harness_key("abc123")
    assert key == harness_key("abc123")
    assert key != harness_key("abc124")
    assert IDENT_RE.match(key), key


def test_parse_claude_code_payload() -> None:
    call = parse_hook_payload(
        {
            "session_id": "abc123",
            "cwd": "/tmp/proj",
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": {"file_path": "/tmp/proj/a.txt", "content": "x"},
        }
    )
    assert call.harness_session_id == "abc123"
    assert call.tool_name == "Write"
    assert call.cwd == "/tmp/proj"
    assert extract_write_targets(call) == ["/tmp/proj/a.txt"]


def test_parse_codex_payload_with_apply_patch() -> None:
    call = parse_hook_payload(
        {
            "session_id": "thr_123",
            "cwd": "/tmp/proj",
            "hook_event_name": "PreToolUse",
            "tool_name": "apply_patch",
            "tool_input": {
                "command": "*** Begin Patch\n*** Update File: src/a.py\n@@\n-old\n+new\n*** End Patch"
            },
        }
    )
    assert call.tool_name == "apply_patch"
    assert extract_write_targets(call) == ["/tmp/proj/src/a.py"]


def test_classify_tool_fails_closed_for_unknown_tools() -> None:
    assert classify_tool("Read") == "read"
    assert classify_tool("mcp__fs__read_file") == "read"
    assert classify_tool("mcp__fs__write_file") == "write"
    assert classify_tool("Write") == "write"
    assert classify_tool("Bash") == "write"
    assert classify_tool("") == "write"
    assert classify_tool("totally_unknown") == "write"
    assert classify_tool("hai_authorize_session") == "control_plane"
    assert classify_tool("mcp__hai__hai_health") == "control_plane"


def test_read_only_shell_command_has_no_write_targets() -> None:
    call = parse_hook_payload(
        {"session_id": "s", "tool_name": "Bash", "tool_input": {"command": "ls /etc"}}
    )
    assert extract_write_targets(call) == []


def test_write_shell_command_collects_targets() -> None:
    call = parse_hook_payload(
        {
            "session_id": "s",
            "cwd": "/tmp/proj",
            "tool_name": "Bash",
            "tool_input": {"command": "rm -rf /etc/passwd"},
        }
    )
    assert "/etc/passwd" in extract_write_targets(call)


# --- control-plane decision ---


def test_gate_denies_without_a_lease(tmp_path: Path) -> None:
    plane = _plane(tmp_path)
    project = tmp_path / "proj"
    project.mkdir()
    mission = _open_mission(plane, project)

    result = plane.pretooluse_gate(
        harness_session_id="abc123",
        target_paths=[str(project / "a.txt")],
        tool_name="Write",
    )

    assert result["decision"] == "deny"
    assert result["error"] == "no_active_lease"
    assert "hai_authorize_session" in result["reason"]
    assert result["harness_id"] == harness_key("abc123")
    assert result["mission_id"] == mission["mission_id"]


def test_gate_allows_a_valid_lease_inside_the_scope(tmp_path: Path) -> None:
    plane = _plane(tmp_path)
    project = tmp_path / "proj"
    (project / "src").mkdir(parents=True)
    mission = _open_mission(plane, project, allowed_paths=["src"])
    _authorize(plane, mission["mission_id"], harness_key("abc123"))

    result = plane.pretooluse_gate(
        harness_session_id="abc123",
        target_paths=[str(project / "src" / "a.py")],
        tool_name="Write",
    )

    assert result["decision"] == "allow"
    assert result["error"] is None
    assert result["session_id"].startswith("S-")
    assert result["project_root"] == str(project.resolve())


def test_gate_denies_a_target_outside_the_project(tmp_path: Path) -> None:
    plane = _plane(tmp_path)
    project = tmp_path / "proj"
    project.mkdir()
    mission = _open_mission(plane, project)
    _authorize(plane, mission["mission_id"], harness_key("abc123"))

    result = plane.pretooluse_gate(
        harness_session_id="abc123",
        target_paths=["/etc/passwd"],
        tool_name="Write",
    )

    assert result["decision"] == "deny"
    assert result["error"] == "path_outside_allowed"
    assert "/etc/passwd" in result["reason"]


def test_gate_denies_a_target_outside_the_allowed_prefixes(tmp_path: Path) -> None:
    plane = _plane(tmp_path)
    project = tmp_path / "proj"
    (project / "src").mkdir(parents=True)
    (project / "docs").mkdir()
    mission = _open_mission(plane, project, allowed_paths=["src"])
    _authorize(plane, mission["mission_id"], harness_key("abc123"))

    result = plane.pretooluse_gate(
        harness_session_id="abc123",
        target_paths=[str(project / "docs" / "a.md")],
        tool_name="Write",
    )

    assert result["decision"] == "deny"
    assert result["error"] == "path_outside_allowed"


def test_gate_denies_an_expired_lease(tmp_path: Path) -> None:
    plane = _plane(tmp_path)
    project = tmp_path / "proj"
    project.mkdir()
    mission = _open_mission(plane, project)
    granted = _authorize(plane, mission["mission_id"], harness_key("abc123"))

    session = next(
        s
        for s in plane.mission.list_sessions(mission["mission_id"])
        if s["session_id"] == granted["session_id"]
    )
    session["expires_at"] = "2000-01-01T00:00:00Z"
    plane.mission.save_session(session)

    result = plane.pretooluse_gate(
        harness_session_id="abc123",
        target_paths=[str(project / "a.txt")],
        tool_name="Write",
    )

    assert result["decision"] == "deny"
    assert result["error"] == "lease_expired"


def test_gate_denies_a_revoked_lease(tmp_path: Path) -> None:
    plane = _plane(tmp_path)
    project = tmp_path / "proj"
    project.mkdir()
    mission = _open_mission(plane, project)
    _authorize(plane, mission["mission_id"], harness_key("abc123"))
    plane.mission.revoke_all_sessions(mission["mission_id"], reason="test")

    result = plane.pretooluse_gate(
        harness_session_id="abc123",
        target_paths=[str(project / "a.txt")],
        tool_name="Write",
    )

    assert result["decision"] == "deny"
    assert result["error"] == "lease_revoked"


def test_gate_denies_two_leases_for_the_same_session(tmp_path: Path) -> None:
    plane = _plane(tmp_path)
    project = tmp_path / "proj"
    project.mkdir()
    mission = _open_mission(plane, project, max_parallel=2)
    _authorize(plane, mission["mission_id"], harness_key("abc123"))
    _authorize(plane, mission["mission_id"], harness_key("abc123"))

    result = plane.pretooluse_gate(
        harness_session_id="abc123",
        target_paths=[str(project / "a.txt")],
        tool_name="Write",
    )

    assert result["decision"] == "deny"
    assert result["error"] == "ambiguous_lease"
