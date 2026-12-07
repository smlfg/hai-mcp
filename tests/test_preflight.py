"""Preflight and slot diagnosis: an executable path, or exactly one owner decision.

The orchestrator must get a clear path for an owner-prioritized job. HAI stays
fail-closed: a mission is never abandoned without the owner gate, and a granted
lease is never mistaken for an executable worker.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from hai_mcp.config import Config
from hai_mcp.state import ControlPlane

CODE_RE = re.compile(r"HAI owner code: ([2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4})")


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


def _owner_code(plane: ControlPlane, pending: dict[str, Any]) -> str:
    path = plane.cfg.resolved_owner_home() / f"{pending['challenge_id']}.txt"
    match = CODE_RE.search(path.read_text(encoding="utf-8"))
    assert match, "owner file must carry the code"
    return match.group(1)


def _lease_intent(mission_id: str, version: int) -> dict[str, Any]:
    return {
        "mission_id": mission_id,
        "contract_version": version,
        "agent_identity": "opencode",
        "role": "writer",
        "contribution": "write tests",
        "expected_result": "green tests",
        "duration_minutes": 30,
        "criterion_ids": ["dc-1"],
    }


# --- 1. frozen mission + occupied lanes: readable cause, allowed recovery ---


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


def test_frozen_slot_gives_exactly_one_owner_decision(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    _freeze(plane, _lease(plane, opened))

    report = plane.preflight()

    assert report["ok"] is True
    assert report["readiness"] == "owner_decision_required"
    decision = report["owner_decision"]
    assert decision is not None
    assert decision["action"] == "abandon_mission"
    assert decision["call"]["tool"] == "hai_open_mission"
    assert decision["call"]["arguments"]["supersede_orphan"] is True
    assert report["next_action"].startswith("ask the owner once")
    codes = {f["code"] for f in report["blockers"]}
    assert "mission_slot_frozen" in codes


def test_missing_evidence_is_reported_as_unknown_not_as_a_bug(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)
    _freeze(plane, _lease(plane, opened))

    audit = plane.preflight()["audit"]

    assert audit["closure"] is None
    assert audit["owner_gate_evidence"] == "unknown"
    assert audit["scope"] == "last_switch"


# --- 2. no abandoned without a valid owner gate ---


def test_abandon_without_owner_code_is_refused_and_leaves_no_audit_evidence(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)
    _freeze(plane, _lease(plane, opened))

    refused = plane.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence=None,
        outcome_summary="dropped for capacity reasons",
        closure="abandoned",
    )

    assert refused["ok"] is False
    assert refused["error"] == "owner_gate_required"
    meta = plane.mission.load_mission_meta(opened["mission_id"])
    assert meta["status"] == "active"
    closures = [
        e
        for e in plane.mission.read_audit_events()
        if e["event_type"] == "mission_abandoned"
    ]
    assert closures == []


def test_abandon_with_an_invalid_owner_code_is_refused(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)
    _freeze(plane, _lease(plane, opened))

    refused = plane.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence=None,
        outcome_summary="dropped for capacity reasons",
        closure="abandoned",
        owner_code="ZZZZ-ZZZZ",
    )

    assert refused["ok"] is False
    assert refused["error"] == "owner_gate_required"
    meta = plane.mission.load_mission_meta(opened["mission_id"])
    assert meta["status"] == "active"


def test_owner_approved_abandon_is_audited_with_evidence(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)
    _freeze(plane, _lease(plane, opened))

    pending = plane.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence=None,
        outcome_summary="dropped for capacity reasons",
        closure="abandoned",
    )
    assert pending["ok"] is False
    challenge_id = pending["challenge_id"]
    code = _owner_code(plane, pending)

    approved = plane.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence=None,
        outcome_summary="dropped for capacity reasons",
        closure="abandoned",
        owner_code=code,
    )

    assert approved["ok"] is True
    assert approved["status"] == "abandoned"
    audit = plane.mission.audit_mission_closure(opened["mission_id"])
    assert audit["closure"] == "abandoned"
    assert audit["owner_gate_evidence"] == "verified"
    assert audit["reason_recorded"] is True
    assert audit["gate"]["challenge_id"] == challenge_id


# --- 3. blocked worker permissions are reported before the fan-out ---


def test_missing_worker_binary_is_environment_blocked_before_the_fan_out(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)

    report = plane.preflight(
        **_lease_intent(opened["mission_id"], opened["contract_version"]),
        worker_command="hai-mcp-worker-that-does-not-exist",
    )

    assert report["readiness"] == "environment_blocked"
    assert report["hai_authorization"]["status"] == "ready"
    assert report["worker_environment"]["status"] == "blocked"
    assert "do not fan out yet" in report["next_action"]
    codes = {f["code"] for f in report["blockers"]}
    assert "worker_environment_blocked" in codes


def test_a_granted_lease_does_not_make_the_worker_executable(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)
    _lease(plane, opened)

    report = plane.preflight(
        **_lease_intent(opened["mission_id"], opened["contract_version"]),
        worker_command="hai-mcp-worker-that-does-not-exist",
    )

    assert report["readiness"] == "environment_blocked"
    assert report["hai_authorization"]["lease"]["state"] == "live"
    assert report["worker_environment"]["status"] == "blocked"


def test_reference_outside_the_worktree_is_detected(
    plane: ControlPlane, project: Path, tmp_path: Path
) -> None:
    opened = _open(plane, project)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    inside = worktree / "reference.md"
    inside.write_text("inside\n", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("outside\n", encoding="utf-8")

    blocked = plane.preflight(
        **_lease_intent(opened["mission_id"], opened["contract_version"]),
        worker_command="sh",
        worktree_path=str(worktree),
        reference_paths=[str(outside)],
    )

    assert blocked["readiness"] == "environment_blocked"
    finding = next(
        f for f in blocked["worker_environment"]["findings"] if f.get("path") == str(outside)
    )
    assert "outside the declared worktree" in finding["message"]
    assert "bounded read-only input path" in finding["remedy"]

    allowed = plane.preflight(
        **_lease_intent(opened["mission_id"], opened["contract_version"]),
        worker_command="sh",
        worktree_path=str(worktree),
        reference_paths=[str(inside)],
    )

    assert allowed["readiness"] == "ready"
    assert allowed["worker_environment"]["status"] == "ready"


def test_permission_weakening_flags_are_named_not_removed(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)

    report = plane.preflight(
        **_lease_intent(opened["mission_id"], opened["contract_version"]),
        worker_flags=["--auto"],
    )

    assert report["readiness"] == "ready"
    warnings = [
        f
        for f in report["worker_environment"]["findings"]
        if f["code"] == "worker_permission_boundary"
    ]
    assert warnings, "the weakening flag must be named"
    assert "--auto" in warnings[0]["message"]
    assert "does not bypass" in warnings[0]["remedy"]


# --- 4. happy path: no owner round-trip ---


def test_happy_path_needs_no_owner_decision(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)

    report = plane.preflight(**_lease_intent(opened["mission_id"], opened["contract_version"]))

    assert report["readiness"] == "ready"
    assert report["owner_decision"] is None
    assert report["blockers"] == []
    assert "hai_authorize_session" in report["next_action"]
    assert "no owner decision required" in report["next_action"]


def test_preflight_does_not_write_anything(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    _lease(plane, opened)
    before = len(plane.mission.read_audit_events())
    status_before = plane.status()["slots"]

    plane.preflight(**_lease_intent(opened["mission_id"], opened["contract_version"]))

    assert len(plane.mission.read_audit_events()) == before
    assert plane.status()["slots"] == status_before


def test_incomplete_lease_intent_is_refused(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)

    report = plane.preflight(mission_id=opened["mission_id"], agent_identity="opencode")

    assert report["ok"] is False
    assert report["error"] == "invalid_args"


def test_capabilities_beyond_the_contract_ask_the_owner_once(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)

    report = plane.preflight(
        **_lease_intent(opened["mission_id"], opened["contract_version"]),
        capabilities=["read", "write", "test", "deploy"],
    )

    assert report["readiness"] == "owner_decision_required"
    decision = report["owner_decision"]
    assert decision["action"] == "recontract"
    assert decision["call"]["tool"] == "hai_recontract"


# --- 5. end to end: the handoff produces a verified work step ---


def test_handoff_end_to_end_produces_a_verified_work_step(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)

    report = plane.preflight(**_lease_intent(opened["mission_id"], opened["contract_version"]))
    assert report["readiness"] == "ready"

    lease = _lease(plane, opened)
    assert lease["session_id"]

    activity = plane.check_activity(
        session_id=lease["session_id"],
        activity_step="write the regression test",
        affected_paths=["tests/out.md"],
        criterion_id="dc-1",
    )
    assert activity["ok"] is True
    assert activity["classification"] == "in_scope"
    assert activity["required_action"] == "continue"

    evidence = project / "tests" / "out.md"
    evidence.write_text("green\n", encoding="utf-8")

    closed = plane.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence={"dc-1": {"path": str(evidence)}},
        outcome_summary="regression test written and green",
        closure="completed",
    )
    assert closed["ok"] is True
    assert closed["status"] == "completed"
    assert "dc-1" in closed["verified_criteria"]

    audit = plane.mission.audit_mission_closure(opened["mission_id"])
    assert audit["closure"] == "completed"
    assert audit["owner_gate_evidence"] == "not_required"

    after = plane.preflight()
    assert after["readiness"] == "ready"
    assert after["audit"]["closure"] == "completed"


# --- 6. the soft lane capacity has an allowed recovery ---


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



def test_owner_approved_switch_is_visible_in_the_next_preflight(
    plane: ControlPlane, project: Path
) -> None:
    opened = _open(plane, project)
    _freeze(plane, _lease(plane, opened))

    pending = plane.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence=None,
        outcome_summary="dropped for capacity reasons",
        closure="abandoned",
    )
    code = _owner_code(plane, pending)
    approved = plane.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence=None,
        outcome_summary="dropped for capacity reasons",
        closure="abandoned",
        owner_code=code,
    )
    assert approved["ok"] is True

    report = plane.preflight()

    assert report["readiness"] == "ready"
    assert report["audit"]["scope"] == "last_switch"
    assert report["audit"]["closure"] == "abandoned"
    assert report["audit"]["owner_gate_evidence"] == "verified"
    assert report["audit"]["reason_recorded"] is True


def test_honor_system_closure_is_reported_as_self_asserted(tmp_path: Path) -> None:
    legacy = ControlPlane(
        Config(hai_home=tmp_path / "hai_legacy", owner_gate="ack_legacy")
    )
    project = tmp_path / "legacy_proj"
    (project / "src").mkdir(parents=True)
    opened = legacy.open_mission(**_payload(project, "Legacy mission"))
    _freeze(legacy, _lease(legacy, opened))

    closed = legacy.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence=None,
        outcome_summary="dropped for capacity reasons",
        closure="abandoned",
        owner_ack=True,
    )

    assert closed["ok"] is True
    audit = legacy.mission.audit_mission_closure(opened["mission_id"])
    assert audit["closure"] == "abandoned"
    assert audit["owner_gate_evidence"] == "self_asserted"

