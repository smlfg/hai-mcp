"""The capacity window: owner-managed project list, visible rejection reasons.

The window used to carry a hardcoded project list, so a window for any other
project was silently discarded. These tests pin the two properties that replace
it: the list is owner-managed (no source change, no restart) and a rejected
window always names its reason.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import pytest

from hai_mcp.capacity_window import canonical_path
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
    p.mkdir()
    return p


def _stamp(offset: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + offset))


def _write_window(plane: ControlPlane, project_path: Path, **overrides: Any) -> Path:
    policy: dict[str, Any] = {
        "enabled": True,
        "max_active_lanes": 3,
        "max_codex_writers": 3,
        "starts_at": _stamp(-60),
        "expires_at": _stamp(3600),
        "project_path": str(project_path),
    }
    policy.update(overrides)
    path = plane.cfg.hai_home / "CAPACITY_WINDOW.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(policy), encoding="utf-8")
    return path


def _owner_relays(plane: ControlPlane, pending: dict[str, Any]) -> str:
    """Play the human: read the code from the owner channel and hand it back."""
    path = plane.cfg.resolved_owner_home() / f"{pending['challenge_id']}.txt"
    match = CODE_RE.search(path.read_text(encoding="utf-8"))
    assert match, "owner file must carry the code"
    return match.group(1)


def _register(plane: ControlPlane, project_path: Path, **kwargs: Any) -> dict[str, Any]:
    """Register a project for capacity windows, playing the owner if needed."""
    first = plane.register_capacity_project(str(project_path), **kwargs)
    if first.get("ok"):
        return first
    assert first.get("error") == "owner_gate_required", first
    assert first.get("status") == "pending_owner_code", first
    code = _owner_relays(plane, first)
    second = plane.register_capacity_project(str(project_path), owner_code=code, **kwargs)
    assert second.get("ok") is True, second
    return second


def _open_mission(plane: ControlPlane, project_path: Path) -> dict[str, Any]:
    opened = plane.open_mission(
        objective="Run the observatory pipeline",
        artifact="tests/out.md with green check",
        done_criteria=[{"id": "dc-1", "description": "tests exist and pass"}],
        non_goals=["refactor server"],
        constraints={
            "project_path": str(project_path),
            "allowed_paths": ["src", "tests"],
            "capabilities": ["read", "write", "test"],
            "time_limit_hours": 2,
        },
        owner="samuel",
    )
    assert opened.get("ok") is True, opened
    return opened


# --- the window verdict --------------------------------------------------------


def test_health_says_when_no_window_is_set(plane: ControlPlane) -> None:
    window = plane.health()["capacity_window"]
    assert window["active"] is False
    assert window["reason"] == "no_window_file"
    assert window["registered_projects"] == []


def test_window_for_an_unregistered_project_is_rejected_with_a_reason(
    plane: ControlPlane, project: Path
) -> None:
    _write_window(plane, project)
    window = plane.health()["capacity_window"]
    assert window["active"] is False
    assert window["reason"] == "wrong_project"
    assert window["project_path"] is None
    assert "not registered" in window["detail"]
    # The expected paths are visible, not just the refusal.
    assert window["registered_projects"] == []


def test_registered_project_needs_no_source_change(plane: ControlPlane, project: Path) -> None:
    """The point of the issue: a window for any project works after owner approval."""
    registered = _register(plane, project)
    assert registered["project_path"] == canonical_path(str(project))
    assert registered["registered_projects"] == [canonical_path(str(project))]

    _write_window(plane, project)
    window = plane.health()["capacity_window"]
    assert window["active"] is True
    assert window["reason"] == ""
    assert window["project_path"] == str(project)
    assert window["max_active_lanes"] == 3


def test_registration_without_the_owner_is_refused(plane: ControlPlane, project: Path) -> None:
    first = plane.register_capacity_project(str(project))
    assert first["ok"] is False
    assert first["error"] == "owner_gate_required"
    assert first["status"] == "pending_owner_code"
    # Nothing was registered: the agent cannot approve itself.
    assert plane.health()["capacity_window"]["registered_projects"] == []


def test_window_may_not_ask_for_more_than_the_owner_granted(
    plane: ControlPlane, project: Path
) -> None:
    _register(plane, project, max_active_lanes=3)
    _write_window(plane, project, max_active_lanes=5)
    window = plane.health()["capacity_window"]
    assert window["active"] is False
    assert window["reason"] == "capacity_above_grant"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"enabled": False}, "not_enabled"),
        ({"max_active_lanes": 9}, "invalid_capacity"),
        ({"max_codex_writers": "3"}, "invalid_capacity"),
        ({"starts_at": "2026-12-05 10:00:00"}, "noncanonical_timestamp"),
        ({"expires_at": _stamp(4 * 3600)}, "outside_bounded_window"),
        ({"expires_at": _stamp(-120)}, "outside_bounded_window"),
    ],
)
def test_invalid_windows_name_their_reason(
    plane: ControlPlane, project: Path, overrides: dict[str, Any], reason: str
) -> None:
    _register(plane, project)
    _write_window(plane, project, **overrides)
    window = plane.health()["capacity_window"]
    assert window["active"] is False
    assert window["reason"] == reason


def test_broken_window_file_names_its_reason(plane: ControlPlane) -> None:
    path = plane.cfg.hai_home / "CAPACITY_WINDOW.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    window = plane.health()["capacity_window"]
    assert window["active"] is False
    assert window["reason"] == "invalid_json"


# --- the refusal names the window ---------------------------------------------


def test_open_mission_refusal_names_the_rejected_window(
    plane: ControlPlane, project: Path, tmp_path: Path
) -> None:
    _open_mission(plane, project)
    other = tmp_path / "other"
    other.mkdir()
    _write_window(plane, other)

    refused = plane.open_mission(
        objective="Parallel mission",
        artifact="tests/out.md with green check",
        done_criteria=[{"id": "dc-2", "description": "tests exist and pass"}],
        non_goals=[],
        constraints={"project_path": str(other), "capabilities": ["read"]},
        owner="samuel",
    )
    assert refused["ok"] is False
    assert refused["error"] == "active_mission_exists"
    window = refused["capacity_window"]
    assert window["active"] is False
    assert window["reason"] == "wrong_project"
    assert str(other) in window["detail"]


def test_open_mission_refusal_reports_a_missing_window_too(
    plane: ControlPlane, project: Path
) -> None:
    _open_mission(plane, project)
    refused = plane.open_mission(
        objective="Parallel mission",
        artifact="tests/out.md with green check",
        done_criteria=[{"id": "dc-2", "description": "tests exist and pass"}],
        non_goals=[],
        constraints={"project_path": str(project), "capabilities": ["read"]},
        owner="samuel",
    )
    assert refused["error"] == "active_mission_exists"
    assert refused["capacity_window"]["reason"] == "no_window_file"


# --- the window grants lanes for its project -----------------------------------


def test_window_grants_lanes_for_its_project_only(plane: ControlPlane, project: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    _register(plane, project, max_active_lanes=3)
    _write_window(plane, project)

    # Baseline: two lanes, then the third is refused.
    assert plane.set_focus("a", project_path=str(project))["ok"] is True
    assert plane.set_focus("b", project_path=str(project))["ok"] is True
    # The active window raises the limit for the project it names.
    assert plane.set_focus("c", project_path=str(project))["ok"] is True
    refused = plane.set_focus("d", project_path=str(project))
    assert refused["ok"] is False
    assert refused["error"] == "max_active_lanes"
    assert refused["capacity_window"]["active"] is True

    # Another project keeps the baseline limit.
    assert plane.set_focus("e", project_path=str(other))["ok"] is False


def test_without_a_window_the_baseline_limit_holds(plane: ControlPlane, project: Path) -> None:
    assert plane.set_focus("a", project_path=str(project))["ok"] is True
    assert plane.set_focus("b", project_path=str(project))["ok"] is True
    refused = plane.set_focus("c", project_path=str(project))
    assert refused["ok"] is False
    assert refused["error"] == "max_active_lanes"
    assert refused["capacity_window"]["reason"] == "no_window_file"
