"""Capacity window: one owner release per project and day.

A pane must not stand still silently. When the session capacity of a project
is exhausted, the server raises an owner challenge instead of denying the
request without a trace, and one owner release covers the whole crew instead
of one approval per pane.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from hai_mcp.config import Config
from hai_mcp.state import ControlPlane

CODE_RE = re.compile(r"HAI owner code: ([2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4})")


@pytest.fixture
def plane(tmp_path: Path) -> ControlPlane:
    # owner_home lives NEXT TO hai_home -- never inside it.
    return ControlPlane(Config(hai_home=tmp_path / "hai_home", owner_home=tmp_path / "owner_home"))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    (p / "tests").mkdir(parents=True)
    return p


def _open(plane: ControlPlane, project: Path, max_parallel: int = 1) -> dict[str, Any]:
    opened = plane.open_mission(
        objective="Run the crew on the project",
        artifact="tests/test_capacity_window.py with green pytest",
        done_criteria=[{"id": "dc-1", "description": "the capacity window works"}],
        non_goals=[],
        constraints={
            "project_path": str(project),
            "allowed_paths": ["src", "tests"],
            "capabilities": ["read", "write", "test"],
            "max_parallel_sessions": max_parallel,
        },
        owner="samuel",
    )
    assert opened["ok"] is True, opened
    return opened


def _authorize(plane: ControlPlane, opened: dict[str, Any], identity: str, **kwargs: Any) -> dict[str, Any]:
    return plane.authorize_session(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        agent_identity=identity,
        role="builder",
        contribution="work",
        expected_result="done",
        duration_minutes=30,
        criterion_ids=["dc-1"],
        **kwargs,
    )


def _owner_relays(plane: ControlPlane, pending: dict[str, Any]) -> str:
    path = plane.cfg.resolved_owner_home() / f"{pending['challenge_id']}.txt"
    match = CODE_RE.search(path.read_text(encoding="utf-8"))
    assert match, "owner file must carry the code"
    return match.group(1)


def _audit_events(plane: ControlPlane) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    audit_dir = plane.cfg.hai_home / "audit"
    for path in sorted(audit_dir.glob("A-*.json")):
        events.append(json.loads(path.read_text(encoding="utf-8")))
    return events


def test_exhausted_capacity_raises_a_visible_owner_challenge(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    first = _authorize(plane, opened, "pane-a")
    assert first["ok"] is True

    second = _authorize(plane, opened, "pane-b")
    assert second["ok"] is False
    assert second["error"] == "owner_gate_required"
    assert second["status"] == "pending_owner_code"
    assert second["action"] == "grant_session_capacity"
    assert second["challenge_id"]
    assert second["capacity"]["exhausted"] is True
    assert second["capacity"]["effective_max_parallel_sessions"] == 1

    # the owner sees WHAT is being approved, not just a captcha
    owner_text = (
        plane.cfg.resolved_owner_home() / f"{second['challenge_id']}.txt"
    ).read_text(encoding="utf-8")
    assert "grant_session_capacity" in owner_text
    assert "sessions" in owner_text

    # and the challenge is visible in the state, not only in the denial
    status = plane.status()
    assert status["pending_owner_challenges"] == 1
    assert status["owner_challenges"][0]["action"] == "grant_session_capacity"
    assert status["owner_challenges"][0]["status"] == "pending"
    assert status["capacity"]["exhausted"] is True


def test_one_owner_release_covers_the_whole_crew(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project, max_parallel=1)
    assert _authorize(plane, opened, "pane-a")["ok"] is True

    pending = _authorize(plane, opened, "pane-b", capacity_sessions=3)
    assert pending["status"] == "pending_owner_code"
    code = _owner_relays(plane, pending)

    granted = _authorize(plane, opened, "pane-b", capacity_sessions=3, owner_code=code)
    assert granted["ok"] is True
    assert granted["capacity"]["sessions_granted"] == 3
    assert granted["capacity"]["effective_max_parallel_sessions"] == 4

    # the other panes work without a new owner prompt
    for pane in ("pane-c", "pane-d"):
        res = _authorize(plane, opened, pane)
        assert res["ok"] is True, res
    assert plane.status()["pending_owner_challenges"] == 0

    # and when the released capacity is used up, a new challenge appears
    exhausted = _authorize(plane, opened, "pane-e")
    assert exhausted["ok"] is False
    assert exhausted["status"] == "pending_owner_code"
    assert exhausted["capacity"]["remaining_capacity"] == 0


def test_window_is_shared_between_clients(tmp_path: Path, project: Path) -> None:
    home = tmp_path / "hai_home"
    owner = tmp_path / "owner_home"
    plane = ControlPlane(Config(hai_home=home, owner_home=owner))
    opened = _open(plane, project)
    _authorize(plane, opened, "pane-a")
    pending = _authorize(plane, opened, "pane-b", capacity_sessions=2)
    code = _owner_relays(plane, pending)
    assert _authorize(plane, opened, "pane-b", capacity_sessions=2, owner_code=code)["ok"] is True

    # another client of the same HAI_HOME sees the same window
    other = ControlPlane(Config(hai_home=home, owner_home=owner))
    capacity = other.status()["capacity"]
    assert capacity["window_active"] is True
    assert capacity["sessions_granted"] == 2
    assert capacity["effective_max_parallel_sessions"] == 3


def test_window_belongs_to_one_project(tmp_path: Path) -> None:
    owner = tmp_path / "owner_home"
    plane_a = ControlPlane(Config(hai_home=tmp_path / "home_a", owner_home=owner))
    plane_b = ControlPlane(Config(hai_home=tmp_path / "home_b", owner_home=owner))
    project_a = tmp_path / "a"
    project_b = tmp_path / "b"
    project_a.mkdir()
    project_b.mkdir()

    opened_a = _open(plane_a, project_a)
    opened_b = _open(plane_b, project_b)

    _authorize(plane_a, opened_a, "pane-a")
    pending = _authorize(plane_a, opened_a, "pane-b", capacity_sessions=2)
    code = _owner_relays(plane_a, pending)
    assert _authorize(plane_a, opened_a, "pane-b", capacity_sessions=2, owner_code=code)["ok"] is True

    # the other project keeps its own baseline
    _authorize(plane_b, opened_b, "pane-a")
    other = _authorize(plane_b, opened_b, "pane-b")
    assert other["ok"] is False
    assert other["status"] == "pending_owner_code"
    assert other["capacity"]["project_key"] != pending["capacity"]["project_key"]
    assert other["capacity"]["sessions_granted"] == 0


def test_window_does_not_carry_over_to_the_next_day(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    _authorize(plane, opened, "pane-a")
    pending = _authorize(plane, opened, "pane-b", capacity_sessions=2)
    code = _owner_relays(plane, pending)
    assert _authorize(plane, opened, "pane-b", capacity_sessions=2, owner_code=code)["ok"] is True

    # yesterday's window is not capacity today
    store = plane.mission.capacity
    key = plane.status()["capacity"]["project_key"]
    path = store.window_path(key)
    record = json.loads(path.read_text(encoding="utf-8"))
    record["day"] = "2000-01-01"
    path.write_text(json.dumps(record), encoding="utf-8")
    assert store.granted(key) == 0
    assert plane.status()["capacity"]["window_active"] is False

    # so the next session needs a new owner release
    again = _authorize(plane, opened, "pane-c")
    assert again["ok"] is False
    assert again["status"] == "pending_owner_code"


def test_touchid_release_needs_the_second_call(tmp_path: Path, project: Path) -> None:
    plane = ControlPlane(
        Config(
            hai_home=tmp_path / "hai_home",
            owner_home=tmp_path / "owner_home",
            owner_channel="touchid",
        )
    )
    prompts: list[dict[str, Any]] = []

    def evaluate(payload: dict[str, Any]) -> dict[str, Any]:
        prompts.append(payload)
        return {
            "ok": True,
            "fingerprint": payload["fingerprint"],
            "reason": payload["reason"],
            "method": "touchid",
        }

    plane.mission.owner_gate.touchid_evaluate = evaluate
    opened = _open(plane, project)
    _authorize(plane, opened, "pane-a")

    first = _authorize(plane, opened, "pane-b", capacity_sessions=2)
    assert first["ok"] is False
    assert first["status"] == "owner_approved"
    assert first["challenge_id"]
    assert len(prompts) == 1
    assert "sessions" in prompts[0]["reason"]

    second = _authorize(plane, opened, "pane-b", capacity_sessions=2)
    assert second["ok"] is True
    assert second["capacity"]["sessions_granted"] == 2
    assert len(prompts) == 1  # the approval is consumed, not prompted twice


def test_legacy_gate_keeps_the_denial_and_reports_the_capacity(tmp_path: Path, project: Path) -> None:
    plane = ControlPlane(Config(hai_home=tmp_path / "hai_home", owner_gate="ack_legacy"))
    opened = _open(plane, project)
    assert _authorize(plane, opened, "pane-a")["ok"] is True
    res = _authorize(plane, opened, "pane-b")
    assert res["ok"] is False
    assert res["error"] == "parallel_session_denied"
    assert res["capacity"]["exhausted"] is True
    assert res["capacity"]["effective_max_parallel_sessions"] == 1


def test_release_is_audited(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    _authorize(plane, opened, "pane-a")
    pending = _authorize(plane, opened, "pane-b", capacity_sessions=2)
    code = _owner_relays(plane, pending)
    assert _authorize(plane, opened, "pane-b", capacity_sessions=2, owner_code=code)["ok"] is True

    released = [e for e in _audit_events(plane) if e.get("event_type") == "capacity_released"]
    assert len(released) == 1
    assert released[0]["sessions"] == 2
    assert released[0]["sessions_granted"] == 2
    assert released[0]["day"]


def test_capacity_sessions_is_validated(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    _authorize(plane, opened, "pane-a")
    for bad in (0, -1, "2", True):
        res = _authorize(plane, opened, "pane-b", capacity_sessions=bad)
        assert res["ok"] is False
        assert res["error"] == "invalid_args"
