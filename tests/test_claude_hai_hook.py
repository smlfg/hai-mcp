from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone


SCRIPT = Path(__file__).parents[1] / "scripts" / "claude_hooks" / "hai_claude_hook.py"
SPEC = importlib.util.spec_from_file_location("hai_claude_hook", SCRIPT)
assert SPEC and SPEC.loader
hook = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hook)


def seed(tmp_path: Path, *, lease: bool = False, harness_id: str = "claude-1") -> None:
    mission_id = "M-test"
    mission = tmp_path / "missions" / mission_id
    (mission / "contracts").mkdir(parents=True, exist_ok=True)
    (mission / "sessions").mkdir(exist_ok=True)
    (tmp_path / "missions" / "active_mission.json").write_text(
        json.dumps({"mission_id": mission_id, "status": "active"})
    )
    (mission / "mission.json").write_text(
        json.dumps({"mission_id": mission_id, "status": "active", "current_version": 1})
    )
    (mission / "contracts" / "v1.json").write_text(json.dumps({
        "mission_id": mission_id, "contract_version": 1, "status": "active",
        "objective": "Test gate", "non_goals": ["No deploy"],
        "done_criteria": [{"id": "C1", "description": "Gate passes"}],
    }))
    if lease:
        expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        (mission / "sessions" / "S-test.json").write_text(json.dumps({
            "session_id": "S-test", "mission_id": mission_id, "contract_version": 1,
            "status": "active", "harness_id": harness_id, "expires_at": expires,
            "contribution": "Run hook tests",
        }))


def payload(tool: str, command: str | None = None) -> dict:
    value = {"hook_event_name": "PreToolUse", "session_id": "claude-1", "tool_name": tool, "tool_input": {}}
    if command is not None:
        value["tool_input"]["command"] = command
    return value


def test_without_mission_blocks_mutation_but_allows_read(tmp_path, monkeypatch):
    monkeypatch.setattr(hook, "HAI_HOME", tmp_path)
    (tmp_path / "missions").mkdir()
    (tmp_path / "missions" / "active_mission.json").write_text(json.dumps({"mission_id": None, "status": "none"}))
    assert hook.pre_tool(payload("Write")) == 2
    assert hook.pre_tool(payload("Agent")) == 2
    assert hook.pre_tool(payload("Bash", "rg -n mission src | head -20")) == 0


def test_active_mission_requires_matching_lease(tmp_path, monkeypatch):
    monkeypatch.setattr(hook, "HAI_HOME", tmp_path)
    seed(tmp_path)
    assert hook.pre_tool(payload("Edit")) == 2
    seed(tmp_path, lease=True)
    assert hook.pre_tool(payload("Edit")) == 0
    assert "Auftrag: Test gate" in hook.context_block("claude-1")
    assert "Autorisierung: aktiv" in hook.context_block("claude-1")


def test_read_only_marker_allows_reads_and_blocks_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(hook, "HAI_HOME", tmp_path)
    (tmp_path / "missions").mkdir()
    (tmp_path / "missions" / "active_mission.json").write_text(json.dumps({"mission_id": None, "status": "none"}))
    (tmp_path / "claude-sessions").mkdir()
    (tmp_path / "claude-sessions" / "claude-1.json").write_text(json.dumps({"mode": "read-only"}))
    assert hook.pre_tool(payload("Bash", "git status --short")) == 0
    assert hook.pre_tool(payload("Write")) == 2


def test_bash_allow_list_is_fail_closed():
    assert hook.is_read_only_bash("ls -la && git diff --stat")
    assert hook.is_read_only_bash("find . -name '*.py' | wc -l")
    assert not hook.is_read_only_bash("sed -i '' s/a/b/ file")
    assert not hook.is_read_only_bash("find . -delete")
    assert not hook.is_read_only_bash("pytest")
    assert not hook.is_read_only_bash("cat x > y")
