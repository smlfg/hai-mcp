from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

from hai_mcp import writers
from hai_mcp.config import Config
from hai_mcp.state import ControlPlane

HARNESS_ID = "h-9c1a2b3c4d5e"


@pytest.fixture
def plane(tmp_path: Path) -> ControlPlane:
    home = tmp_path / "hai_home"
    # The writer slot does not touch the owner gate; ack_legacy keeps the fixture simple.
    return ControlPlane(Config(hai_home=home, owner_gate="ack_legacy"))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    (p / "tests").mkdir(parents=True)
    return p


def _open(plane: ControlPlane, project: Path) -> dict:
    return plane.open_mission(
        objective="Implement the writer slot",
        artifact="src/hai_mcp/writers.py",
        done_criteria=[
            {"id": "dc-1", "description": "writer slot published"},
            {"id": "dc-2", "description": "writer slot released"},
        ],
        non_goals=[],
        constraints={
            "project_path": str(project),
            "allowed_paths": ["src/"],
            "capabilities": ["read", "write"],
            "max_parallel_sessions": 1,
        },
        owner="samuel",
    )


def _authorize(plane: ControlPlane, opened: dict, *, harness_id: str | None = HARNESS_ID) -> dict:
    return plane.authorize_session(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        agent_identity="opencode",
        role="builder",
        contribution="write the plugin",
        expected_result="green",
        duration_minutes=30,
        criterion_ids=["dc-1"],
        harness_id=harness_id,
    )


def test_authorize_session_publishes_the_writer_slot(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    auth = _authorize(plane, opened)
    assert auth["ok"] is True

    slot = writers.read_writer(plane.cfg.hai_home, str(project.resolve()))
    assert slot is not None
    assert slot["session_id"] == auth["session_id"]
    assert slot["harness_id"] == HARNESS_ID
    assert slot["lease_id"] == auth["session_id"]
    assert slot["expires_at"] == auth["session_lease"]["expires_at"]
    assert slot["project_root"] == str(project.resolve())
    assert slot["source"] == "hai-mcp"


def test_authorize_session_reports_the_writer_slot(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    auth = _authorize(plane, opened)
    assert auth["writer_slot"]["status"] == "granted"
    assert auth["writer_slot"]["project_root"] == str(project.resolve())
    assert auth["writer_slot"]["writer"]["harness_id"] == HARNESS_ID


def test_close_mission_releases_the_writer_slot(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    _authorize(plane, opened)
    ev1 = project / "src" / "proof1.txt"
    ev2 = project / "src" / "proof2.txt"
    ev1.write_text("proof one", encoding="utf-8")
    ev2.write_text("proof two", encoding="utf-8")
    closed = plane.close_mission(
        mission_id=opened["mission_id"],
        contract_version=opened["contract_version"],
        evidence={"dc-1": {"path": str(ev1)}, "dc-2": {"path": str(ev2)}},
        outcome_summary="writer slot released",
        closure="completed",
    )
    assert closed["ok"] is True
    assert writers.read_writer(plane.cfg.hai_home, str(project.resolve())) is None


def test_release_never_deletes_a_foreign_slot(tmp_path: Path) -> None:
    home = tmp_path / "hai_home"
    root = str(tmp_path / "proj")
    writers.write_writer(
        home,
        root,
        {"session_id": "S-other", "harness_id": "h-other", "lease_id": "S-other", "expires_at": "2099-01-01T00:00:00Z"},
    )
    assert writers.release_writer(home, root, lease_id="S-mine") is False
    assert writers.read_writer(home, root) is not None
    assert writers.release_writer(home, root, lease_id="S-other") is True
    assert writers.read_writer(home, root) is None


def test_a_live_slot_is_not_stolen_by_another_lease(tmp_path: Path) -> None:
    home = tmp_path / "hai_home"
    root = str(tmp_path / "proj")
    first = writers.publish_writer(
        home,
        root,
        lease_id="S-first",
        session_id="S-first",
        harness_id="h-first",
        expires_at="2099-01-01T00:00:00Z",
    )
    assert first["status"] == "granted"

    second = writers.publish_writer(
        home,
        root,
        lease_id="S-second",
        session_id="S-second",
        harness_id="h-second",
        expires_at="2099-01-01T00:00:00Z",
    )
    assert second["status"] == "held"
    assert writers.read_writer(home, root)["lease_id"] == "S-first"


def test_a_stale_slot_is_taken_over(tmp_path: Path) -> None:
    home = tmp_path / "hai_home"
    root = str(tmp_path / "proj")
    writers.publish_writer(
        home,
        root,
        lease_id="S-first",
        session_id="S-first",
        harness_id="h-first",
        expires_at="2000-01-01T00:00:00Z",
    )
    second = writers.publish_writer(
        home,
        root,
        lease_id="S-second",
        session_id="S-second",
        harness_id="h-second",
        expires_at="2099-01-01T00:00:00Z",
    )
    assert second["status"] == "granted"
    assert writers.read_writer(home, root)["lease_id"] == "S-second"


def test_writer_is_stale_rules(tmp_path: Path) -> None:
    now = time.time()
    live = {"expires_at": "2099-01-01T00:00:00Z", "pid": os.getpid()}
    assert writers.writer_is_stale(live, now=now) is False

    expired = {"expires_at": "2000-01-01T00:00:00Z"}
    assert writers.writer_is_stale(expired, now=now) is True

    dead_lease = {"expires_at": "2099-01-01T00:00:00Z", "lease_expires_at": "2000-01-01T00:00:00Z"}
    assert writers.writer_is_stale(dead_lease, now=now) is True

    dead_pid = {"expires_at": "2099-01-01T00:00:00Z", "pid": 4194303}
    assert writers.writer_is_stale(dead_pid, now=now) is True


def test_writer_file_path_is_stable_and_short(tmp_path: Path) -> None:
    home = tmp_path / "hai_home"
    root = str(tmp_path / "proj")
    path = writers.writer_file(home, root)
    assert path.parent == home / "writers"
    assert re.fullmatch(r"[0-9a-f]{16}\.json", path.name)
    assert writers.writer_file(home, root) == path
    assert writers.project_root_hash(root) == path.name[:16]


def test_a_broken_writer_file_reads_as_no_slot(tmp_path: Path) -> None:
    home = tmp_path / "hai_home"
    root = str(tmp_path / "proj")
    path = writers.writer_file(home, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    assert writers.read_writer(home, root) is None

