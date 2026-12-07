"""Slot diagnosis: why is the workflow blocked, and which allowed action frees it.

The capacity of the control plane is soft (ACTIVE lanes) and hard (one mission
slot). Both must be readable, and both must name an allowed recovery.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from hai_mcp.config import Config
from hai_mcp.state import ControlPlane


@pytest.fixture
def plane(tmp_path: Path) -> ControlPlane:
    return ControlPlane(
        Config(hai_home=tmp_path / "hai_home", owner_home=tmp_path / "owner_home")
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    (p / "tests").mkdir()
    return p


def _payload(project: Path, objective: str = "Cherry picking") -> dict[str, Any]:
    return dict(
        objective=objective,
        artifact="tests/out.md with green check",
        done_criteria=[{"id": "dc-1", "description": "tests exist and pass"}],
        non_goals=["refactor server"],
        constraints={
            "project_path": str(project),
            "allowed_paths": ["src", "tests"],
            "capabilities": ["read", "write", "test"],
            "time_limit_hours": 2,
        },
        owner="samuel",
    )


def _open(plane: ControlPlane, project: Path, objective: str = "Cherry picking") -> dict[str, Any]:
    opened = plane.open_mission(**_payload(project, objective))
    assert opened["ok"] is True, opened
    return opened


def _lease(plane: ControlPlane, opened: dict[str, Any]) -> dict[str, Any]:
    granted = plane.authorize_session(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        agent_identity="opencode",
        role="writer",
        contribution="write tests",
        expected_result="green tests",
        duration_minutes=30,
        criterion_ids=["dc-1"],
    )
    assert granted["ok"] is True, granted
    return granted["session_lease"]


def _freeze(plane: ControlPlane, lease: dict[str, Any]) -> None:
    """The worker died: the lease expires, the mission stays in the slot."""
    plane.mission.save_session(dict(lease, expires_at="2000-01-01T00:00:00Z"))


def test_status_names_the_capacity_cause_and_an_allowed_recovery(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)
    _freeze(plane, _lease(plane, opened))
    plane.set_focus("foco")
    plane.set_focus("cherrypicking")

    status = plane.status()
    slots = status["slots"]

    assert slots["mission"]["state"] == "frozen"
    assert slots["mission"]["capacity_effect"] == "blocked"
    assert "frozen" in slots["mission"]["capacity_reason"]
    assert slots["mission"]["owner_gate_required"] is True
    allowed = slots["mission"]["allowed_actions"]
    supersede = next(a for a in allowed if a["tool"] == "hai_open_mission")
    assert supersede["owner_gate_required"] is True
    assert supersede["arguments"]["supersede_orphan"] is True
    assert supersede["arguments"]["supersede_reason"]

    assert slots["lanes"]["used"] == 2
    assert slots["lanes"]["max"] == 2
    assert slots["lanes"]["capacity_effect"] == "blocked"
    lane_actions = slots["lanes"]["allowed_actions"]
    assert any(a["tool"] == "hai_set_focus" for a in lane_actions)

    assert slots["capacity"]["state"] == "degraded"
    assert len(slots["capacity"]["reasons"]) == 2


def test_lane_release_frees_the_soft_capacity(plane: ControlPlane) -> None:
    plane.set_focus("foco")
    plane.set_focus("cherrypicking")

    refused = plane.set_focus("third")
    assert refused["ok"] is False
    assert refused["error"] == "max_active_lanes"

    released = plane.set_focus("foco", release=True)
    assert released["ok"] is True
    assert released["released"] == "foco"
    assert released["active_count"] == 1

    again = plane.set_focus("third")
    assert again["ok"] is True
    assert again["active_count"] == 2


def test_releasing_an_unknown_lane_is_refused(plane: ControlPlane) -> None:
    plane.set_focus("foco")

    refused = plane.set_focus("nope", release=True)

    assert refused["ok"] is False
    assert refused["error"] == "invalid_args"

