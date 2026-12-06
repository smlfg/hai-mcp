"""CLI side of the PreToolUse gate: hook output, fail-closed behaviour, end to end."""

from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from hai_mcp.cli import main as cli_main
from hai_mcp.config import Config
from hai_mcp.hook_gate import harness_key
from hai_mcp.state import ControlPlane


def _plane(tmp_path: Path) -> ControlPlane:
    return ControlPlane(Config(hai_home=tmp_path / "hai_home", owner_gate="ack_legacy"))


def _open_mission(plane: ControlPlane, project: Path) -> dict:
    return plane.open_mission(
        objective="Enforce the lease before any write",
        artifact="Projek-Managment/NEXT_STEP.md",
        done_criteria=[{"id": "dc-1", "description": "gate denies without a lease"}],
        non_goals=["no policy language"],
        constraints={"project_path": str(project)},
        owner="samuel",
    )


def _authorize(plane: ControlPlane, mission_id: str, harness_id: str) -> dict:
    return plane.authorize_session(
        mission_id=mission_id,
        contract_version=1,
        agent_identity="codex-pane-1",
        role="implementer",
        contribution="implement the gate",
        expected_result="writes are blocked without a lease",
        duration_minutes=60,
        capabilities=None,
        criterion_ids=["dc-1"],
        harness_id=harness_id,
    )


# --- CLI ---


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_cli_denies_when_the_control_plane_is_unreachable(monkeypatch, capsys) -> None:
    payload = {
        "session_id": "abc123",
        "cwd": "/tmp/proj",
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": "/tmp/proj/a.txt"},
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))

    exit_code = cli_main(
        ["hook-pretooluse", "--url", f"http://127.0.0.1:{_closed_port()}/mcp", "--timeout", "5"]
    )

    out = capsys.readouterr().out
    decision = json.loads(out)["hookSpecificOutput"]
    assert exit_code == 0
    assert decision["permissionDecision"] == "deny"
    assert "not reachable" in decision["permissionDecisionReason"]


def test_cli_denies_an_unreadable_payload(monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))

    exit_code = cli_main(["hook-pretooluse", "--url", "http://127.0.0.1:1/mcp"])

    decision = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert exit_code == 0
    assert decision["permissionDecision"] == "deny"


def test_cli_stays_silent_for_read_tools(monkeypatch, capsys) -> None:
    payload = {
        "session_id": "abc123",
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "tool_input": {"file_path": "/tmp/proj/a.txt"},
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))

    exit_code = cli_main(["hook-pretooluse", "--url", "http://127.0.0.1:1/mcp"])

    assert exit_code == 0
    assert capsys.readouterr().out == ""


# --- end to end against a running control plane ---


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_port(port: int, proc: subprocess.Popen, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        with socket.socket() as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.2)
    return False


def test_hook_gate_end_to_end(tmp_path: Path, monkeypatch, capsys) -> None:
    hai_home = tmp_path / "hai_home"
    owner_home = tmp_path / "owner_home"
    project = tmp_path / "proj"
    project.mkdir()

    plane = ControlPlane(Config(hai_home=hai_home, owner_gate="ack_legacy"))
    mission = _open_mission(plane, project)
    _authorize(plane, mission["mission_id"], harness_key("abc123"))

    port = _free_port()
    env = {
        **os.environ,
        "HAI_HOME": str(hai_home),
        "HAI_OWNER_HOME": str(owner_home),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "hai_mcp", "--transport", "streamable-http", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert _wait_for_port(port, proc), "control plane did not start"
        url = f"http://127.0.0.1:{port}/mcp"

        # 1. no lease for this session -> blocked with a readable reason
        payload = {
            "session_id": "other-session",
            "cwd": str(project),
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": {"file_path": str(project / "a.txt")},
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        cli_main(["hook-pretooluse", "--url", url, "--timeout", "10"])
        decision = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"
        assert "hai_authorize_session" in decision["permissionDecisionReason"]

        # 2. same pane, valid lease -> the call goes through
        payload["session_id"] = "abc123"
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        cli_main(["hook-pretooluse", "--url", url, "--timeout", "10"])
        assert capsys.readouterr().out == ""

        # 3. control plane stopped -> blocked, fail closed
        proc.terminate()
        proc.wait(timeout=30)
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        cli_main(["hook-pretooluse", "--url", url, "--timeout", "5"])
        decision = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"
        assert "not reachable" in decision["permissionDecisionReason"]
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)
