"""Touch ID OR-path for owner gate (tidcli subprocess, mocked in unit tests)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from hai_mcp.config import Config
from hai_mcp.state import ControlPlane

CODE_RE = re.compile(r"HAI owner code: ([2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4})")


class _Completed:
    def __init__(self, returncode: int) -> None:
        self.returncode = returncode


@pytest.fixture
def tidcli_plane(tmp_path: Path) -> ControlPlane:
    fake_bin = tmp_path / "tidcli"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    cfg = Config(
        hai_home=tmp_path / "hai_home",
        owner_home=tmp_path / "owner_home",
        owner_biometric="tidcli",
        owner_biometric_bin=fake_bin,
    )
    plane = ControlPlane(cfg)
    return plane


@pytest.fixture
def project(tmp_path: Path) -> Path:
    p = tmp_path / "proj"
    (p / "Projek-Managment").mkdir(parents=True)
    (p / "tests").mkdir()
    return p


def _owner_relays(plane: ControlPlane, pending: dict[str, Any]) -> str:
    path = plane.cfg.resolved_owner_home() / f"{pending['challenge_id']}.txt"
    match = CODE_RE.search(path.read_text(encoding="utf-8"))
    assert match, "owner file must carry the code"
    return match.group(1)


def _propose(plane: ControlPlane, project: Path, body: str = "# biometric slice\n") -> None:
    assert plane.propose_next_step(str(project), body)["ok"] is True


def test_biometric_true_with_tidcli_passes_and_consumes(tidcli_plane: ControlPlane, project: Path) -> None:
    _propose(tidcli_plane, project)
    pending = tidcli_plane.accept_next_step(str(project))
    assert pending["status"] == "pending_owner_code"
    ok = tidcli_plane.accept_next_step(str(project), owner_biometric=True)
    assert ok["ok"] is True and ok["canonical"] is True
    assert ok["owner_gate"]["challenge_id"] == pending["challenge_id"]
    record = json.loads(
        (
            tidcli_plane.cfg.hai_home
            / "owner"
            / "challenges"
            / f"{pending['challenge_id']}.json"
        ).read_text(encoding="utf-8")
    )
    assert record["status"] == "consumed"


def test_biometric_fails_leaves_challenge_pending_and_code_still_works(
    tidcli_plane: ControlPlane, project: Path
) -> None:
    tidcli_plane.mission.owner_gate.biometric_runner = lambda *a, **k: _Completed(1)
    _propose(tidcli_plane, project)
    pending = tidcli_plane.accept_next_step(str(project))
    fail = tidcli_plane.accept_next_step(str(project), owner_biometric=True)
    assert fail["ok"] is False and fail["detail"] == "owner_biometric_failed"
    record = json.loads(
        (
            tidcli_plane.cfg.hai_home
            / "owner"
            / "challenges"
            / f"{pending['challenge_id']}.json"
        ).read_text(encoding="utf-8")
    )
    assert record["status"] == "pending" and record.get("attempts", 0) == 0
    code = _owner_relays(tidcli_plane, pending)
    assert tidcli_plane.accept_next_step(str(project), owner_code=code)["ok"] is True


def test_biometric_off_rejects_owner_biometric_true(tmp_path: Path, project: Path) -> None:
    plane = ControlPlane(Config(hai_home=tmp_path / "hai_home", owner_home=tmp_path / "owner_home"))
    _propose(plane, project)
    res = plane.accept_next_step(str(project), owner_biometric=True)
    assert res["ok"] is False and res["error"] == "owner_biometric_unavailable"
    assert plane.status()["pending_owner_challenges"] == 0


def test_health_reports_biometric(tidcli_plane: ControlPlane) -> None:
    health = tidcli_plane.health()
    bio = health["owner_gate"]["biometric"]
    assert bio["mode"] == "tidcli" and bio["available"] is True


def test_biometric_runner_receives_reason(tidcli_plane: ControlPlane, project: Path) -> None:
    captured: list[Any] = []

    def runner(cmd: list[str], **kwargs: Any) -> _Completed:
        captured.append(cmd)
        return _Completed(0)

    tidcli_plane.mission.owner_gate.biometric_runner = runner
    _propose(tidcli_plane, project)
    tidcli_plane.accept_next_step(str(project))
    tidcli_plane.accept_next_step(str(project), owner_biometric=True)
    assert len(captured) == 1
    assert captured[0][0] == str(tidcli_plane.cfg.owner_biometric_bin)
    assert captured[0][1].startswith("HAI owner gate: accept_next_step")
