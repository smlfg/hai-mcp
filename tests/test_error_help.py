"""Validation errors must be actionable: a valid example call plus the valid lists.

Issue #26: agents guessed parameters for minutes because a failure only said
"unknown field" or "must be one of". Every failed tool call now answers with
*how* to call it and *which* fields/values are allowed.
"""

from __future__ import annotations

import json
from pathlib import Path

import anyio
import pytest

import hai_mcp.server as server
from hai_mcp.config import Config
from hai_mcp.errhelp import TOOL_SPECS, decorate
from hai_mcp.state import ControlPlane


@pytest.fixture
def plane(tmp_path: Path) -> ControlPlane:
    # Legacy gate only to keep these tests independent of the owner channel.
    return ControlPlane(Config(hai_home=tmp_path / "hai_home", owner_gate="ack_legacy"))


def _criteria() -> list[dict]:
    return [{"id": "dc-1", "description": "first"}, {"id": "dc-2", "description": "second"}]


def _open(plane: ControlPlane) -> dict:
    return plane.open_mission(
        objective="Ship actionable validation errors",
        artifact="tests green",
        done_criteria=_criteria(),
        non_goals=None,
        constraints=None,
        owner="samuel",
    )


def test_unknown_recontract_field_error_lists_the_valid_change_fields(plane: ControlPlane) -> None:
    opened = _open(plane)
    result = plane.recontract(
        mission_id=opened["mission_id"],
        contract_version=1,
        reason="scope changed",
        changes={"max_parallel_sessions": 4},
        mode="normal",
    )
    assert result["ok"] is False
    assert "unknown recontract field: max_parallel_sessions" in result["message"]

    helped = decorate(
        "hai_recontract",
        result,
        {"mission_id": opened["mission_id"], "contract_version": 1},
    )
    assert helped["valid_fields"]["changes"] == [
        "artifact",
        "constraints",
        "done_criteria",
        "non_goals",
        "objective",
    ]
    assert "valid fields (changes)" in helped["message"]
    assert "example: hai_recontract(" in helped["message"]
    assert helped["example_call"].startswith("hai_recontract(mission_id=\"M-")
    assert f'mission_id="{opened["mission_id"]}"' in helped["example_call"]


def test_invalid_recontract_mode_error_lists_the_valid_modes(plane: ControlPlane) -> None:
    opened = _open(plane)
    result = plane.recontract(
        mission_id=opened["mission_id"],
        contract_version=1,
        reason="scope changed",
        changes={"objective": "new objective"},
        mode="turbo",
    )
    assert result["ok"] is False

    helped = decorate(
        "hai_recontract",
        result,
        {"mission_id": opened["mission_id"], "contract_version": 1},
    )
    assert helped["valid_values"]["mode"] == ["blocker", "break_glass", "normal"]
    assert "valid values (mode): blocker, break_glass, normal" in helped["message"]
    assert "mode=\"normal\"" in helped["example_call"]


def test_unknown_criterion_error_lists_the_criteria_of_the_current_mission(
    plane: ControlPlane,
) -> None:
    opened = _open(plane)
    result = plane.authorize_session(
        mission_id=opened["mission_id"],
        contract_version=1,
        agent_identity="codex-1",
        role="worker",
        contribution="implement the slice",
        expected_result="slice implemented",
        duration_minutes=30,
        capabilities=None,
        criterion_ids=["dc-9"],
    )
    assert result["ok"] is False
    assert result["valid_criterion_ids"] == ["dc-1", "dc-2"]

    helped = decorate(
        "hai_authorize_session",
        result,
        {"mission_id": opened["mission_id"], "contract_version": 1, "criterion_ids": ["dc-9"]},
    )
    assert helped["valid_values"]["criterion_ids"] == ["dc-1", "dc-2"]
    assert "valid values (criterion_ids): dc-1, dc-2" in helped["message"]
    # The example must show a criterion that exists, never the guessed one.
    assert 'criterion_ids=["dc-1"]' in helped["example_call"]
    assert "dc-9" not in helped["example_call"]


def test_example_call_never_echoes_an_invalid_identifier() -> None:
    helped = decorate(
        "hai_get_contract",
        {"ok": False, "error": "invalid_args", "message": "invalid mission_id format"},
        {"session_id": "not-a-session-id"},
    )
    assert helped["example_call"] == 'hai_get_contract(session_id="<session_id>")'


def test_successful_results_are_left_untouched() -> None:
    ok = {"ok": True, "mission_id": "M-20260101T000000-abcdef12"}
    assert decorate("hai_open_mission", ok) is ok


def test_tool_result_json_carries_the_example_call(tmp_path: Path, monkeypatch) -> None:
    plane = ControlPlane(Config(hai_home=tmp_path / "hai_home", owner_gate="ack_legacy"))
    monkeypatch.setattr(server, "_cp", plane)

    payload = json.loads(
        server.hai_recontract(
            mission_id="M-not-a-valid-id",
            contract_version=1,
            reason="scope changed",
            changes={"objective": "new objective"},
            mode="turbo",
        )
    )
    assert payload["ok"] is False
    assert payload["example_call"].startswith("hai_recontract(")
    assert payload["valid_values"]["mode"] == ["blocker", "break_glass", "normal"]
    assert "example: hai_recontract(" in payload["message"]


def test_every_tool_has_an_error_example() -> None:
    async def _run() -> None:
        tools = await server.mcp.list_tools()
        assert tools
        for tool in tools:
            assert tool.name in TOOL_SPECS, f"{tool.name} has no error example"

    anyio.run(_run)
