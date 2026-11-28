"""Governance model: the thresholds, the enforcement gap, and the evidence status.

The governance model is a public claim about what HAI-MCP does and does not do.
These tests keep the claim, the code, and the documentation in sync:

- the model is published through `hai_health`
- every documented threshold is really enforced by the server
- `docs/GOVERNANCE_MODEL.md` lists exactly the thresholds the code has
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from hai_mcp.config import Config
from hai_mcp.governance import (
    ENFORCED_WITHOUT_SERVER_CALLS,
    GOVERNANCE_MODE,
    NO_EMPIRICAL_BASIS,
    governance_model,
)
from hai_mcp.state import ControlPlane

REPO_ROOT = Path(__file__).resolve().parents[1]
GOVERNANCE_DOC = REPO_ROOT / "docs" / "GOVERNANCE_MODEL.md"
README = REPO_ROOT / "README.md"


@pytest.fixture
def plane(tmp_path: Path) -> ControlPlane:
    home = tmp_path / "hai_home"
    return ControlPlane(Config(hai_home=home, owner_gate="ack_legacy"))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    p = tmp_path / "proj"
    (p / "src").mkdir(parents=True)
    return p


def _open(plane: ControlPlane, project: Path, **overrides) -> dict:
    payload = {
        "objective": "Implement drift classifier tests",
        "artifact": "tests/test_governance_model.py with green pytest",
        "done_criteria": [{"id": "gm-1", "description": "governance thresholds are enforced"}],
        "non_goals": ["rewrite the governance model"],
        "constraints": {"project_path": str(project), "max_parallel_sessions": 1},
        "owner": "samuel",
    }
    payload.update(overrides)
    return plane.open_mission(**payload)


def _authorize(plane: ControlPlane, opened: dict, **overrides) -> dict:
    payload = {
        "mission_id": opened["mission_id"],
        "contract_version": opened["contract_version"],
        "agent_identity": "gov-test",
        "role": "coder",
        "contribution": "governance threshold check",
        "expected_result": "a refused or granted lease, as documented",
        "duration_minutes": 30,
        "criterion_ids": ["gm-1"],
    }
    payload.update(overrides)
    return plane.authorize_session(**payload)


def _doc_rows(doc: str) -> dict[str, str]:
    rows: dict[str, str] = {}
    for line in doc.splitlines():
        stripped = line.strip()
        if not stripped.startswith("| `"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        key = cells[0].strip("`")
        rows[key] = stripped
    return rows


# --- the model is published and states the enforcement gap ------------------------


def test_health_publishes_the_governance_model(plane: ControlPlane) -> None:
    governance = plane.health()["governance"]
    assert governance["mode"] == GOVERNANCE_MODE == "advisory_control_plane"
    assert governance["enforced_without_server_calls"] is ENFORCED_WITHOUT_SERVER_CALLS
    assert governance["enforced_without_server_calls"] is False
    assert "not a sandbox" in governance["enforcement_note"]
    assert governance["thresholds"]
    assert governance["not_established"]
    assert governance["evidence"]


def test_health_does_not_prompt_or_write_for_the_governance_model(plane: ControlPlane) -> None:
    before = sorted(p.name for p in plane.cfg.hai_home.rglob("*"))
    plane.health()
    after = sorted(p.name for p in plane.cfg.hai_home.rglob("*"))
    assert before == after


def test_every_threshold_declares_its_basis_and_evidence() -> None:
    model = governance_model(Config(hai_home=Path("/tmp/hai-governance-model")))
    for threshold in model["thresholds"]:
        assert threshold["basis"] in {"design_heuristic", "safety_limit"}
        assert threshold["evidence"]
        assert threshold["rationale"]
        assert threshold["enforced_by"]
        if threshold["basis"] == "design_heuristic":
            assert threshold["evidence"] == NO_EMPIRICAL_BASIS


# --- the documented thresholds are really enforced --------------------------------


def test_one_active_mission_is_enforced(plane: ControlPlane, project: Path) -> None:
    assert _open(plane, project)["ok"] is True
    second = _open(plane, project)
    assert second["ok"] is False
    assert second["error"] == "active_mission_exists"


def test_max_active_lanes_is_enforced(plane: ControlPlane) -> None:
    assert plane.set_focus("lane-a")["ok"] is True
    assert plane.set_focus("lane-b")["ok"] is True
    third = plane.set_focus("lane-c")
    assert third["ok"] is False
    assert third["error"] == "max_active_lanes"


def test_max_parallel_sessions_is_enforced(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    assert _authorize(plane, opened)["ok"] is True
    second = _authorize(plane, opened)
    assert second["ok"] is False
    assert second["error"] == "parallel_session_denied"


def test_lease_duration_is_clamped_to_the_documented_cap(plane: ControlPlane, project: Path) -> None:
    opened = _open(plane, project)
    granted = _authorize(plane, opened, duration_minutes=10_000_000)
    assert granted["ok"] is True
    expires = time.strptime(granted["session_lease"]["expires_at"], "%Y-%m-%dT%H:%M:%SZ")
    expires_at = time.mktime(expires) - time.timezone
    expected = time.time() + 1440 * 60
    assert abs(expires_at - expected) < 120


def test_distill_cardinality_is_enforced(plane: ControlPlane) -> None:
    intake = plane.intake("distill this")
    bundled = plane.distill(intake["intake_id"], "do A\ndo B", "one step")
    assert bundled["ok"] is False
    assert bundled["error"] == "invalid_args"


# --- documentation stays in sync with the model ----------------------------------


def test_governance_doc_lists_every_threshold_with_its_value() -> None:
    doc = GOVERNANCE_DOC.read_text(encoding="utf-8")
    rows = _doc_rows(doc)
    model = governance_model(Config(hai_home=Path("/tmp/hai-governance-model")))
    for threshold in model["thresholds"]:
        assert threshold["id"] in rows, threshold["id"]
        row = rows[threshold["id"]]
        assert str(threshold["value"]) in row, (threshold["id"], row)


def test_governance_doc_answers_the_three_questions() -> None:
    doc = GOVERNANCE_DOC.read_text(encoding="utf-8")
    for heading in (
        "## 1. Governance overhead",
        "## 2. Enforcement gap",
        "## 3. Empirical validation",
    ):
        assert heading in doc, heading
    assert "not a sandbox" in doc
    assert "80 lines" in doc
    assert "Not established" in doc


def test_readme_links_the_governance_model() -> None:
    readme = README.read_text(encoding="utf-8")
    assert "docs/GOVERNANCE_MODEL.md" in readme
