from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from hai_mcp import writers

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "opencode" / "hai-gate.mjs"
NODE = shutil.which("node")

requires_node = pytest.mark.skipif(NODE is None, reason="node is required for the OpenCode gate")

RUNNER = """import { pathToFileURL } from "node:url";

const plugin = await import(pathToFileURL(process.env.HAI_GATE_PLUGIN));
const gate = plugin.createGate({
  env: process.env,
  projectRoot: process.env.HAI_GATE_PROJECT_ROOT,
  haiHome: process.env.HAI_HOME,
  now: () => Number(process.env.HAI_GATE_NOW),
  pid: Number(process.env.HAI_GATE_PID),
});
const tool = process.argv[2] ?? "write";
const sessionId = process.argv[3] ?? "ses_test";
let ok = true;
let error = null;
try {
  await gate({ tool, sessionID: sessionId, callID: "call-1" }, {});
} catch (err) {
  ok = false;
  error = err?.message ?? String(err);
}
process.stdout.write(
  JSON.stringify({
    ok,
    error,
    writer_file: plugin.writerFile(process.env.HAI_HOME, process.env.HAI_GATE_PROJECT_ROOT),
  }) + "\\n",
);
"""

FOREVER = "2099-01-01T00:00:00Z"
PAST = "2000-01-01T00:00:00Z"


def _run(
    tmp_path: Path,
    *,
    tool: str = "write",
    session_id: str = "ses_session",
    project_root: Path,
    hai_home: Path,
    now: int | None = None,
    env: dict[str, str] | None = None,
) -> dict:
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    stamp = now if now is not None else int(time.time() * 1000)
    environ = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "HAI_HOME": str(hai_home),
        "HAI_GATE_PLUGIN": str(PLUGIN),
        "HAI_GATE_PROJECT_ROOT": str(project_root),
        "HAI_GATE_NOW": str(stamp),
        "HAI_GATE_PID": str(os.getpid()),
    }
    if env:
        environ.update(env)
    proc = subprocess.run(
        [NODE, str(runner), tool, session_id],
        capture_output=True,
        text=True,
        env=environ,
        cwd=str(tmp_path),
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert proc.stdout.strip(), proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _live_slot(hai_home: Path, project_root: Path, **overrides) -> dict:
    entry = {
        "session_id": "S-holder",
        "harness_id": "h-holder",
        "lease_id": "S-holder",
        "lease_expires_at": FOREVER,
        "pid": os.getpid(),
        "expires_at": FOREVER,
        "source": "hai-mcp",
    }
    entry.update(overrides)
    return writers.write_writer(hai_home, str(project_root), entry)


@requires_node
def test_read_tools_are_never_checked(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    _live_slot(hai_home, project)

    for tool in ("read", "grep", "glob", "list"):
        result = _run(
            tmp_path,
            tool=tool,
            session_id="ses_other",
            project_root=project,
            hai_home=hai_home,
        )
        assert result["ok"] is True, result


@requires_node
def test_a_foreign_live_writer_blocks_the_write(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    _live_slot(hai_home, project)

    result = _run(
        tmp_path,
        tool="write",
        session_id="ses_other",
        project_root=project,
        hai_home=hai_home,
    )
    assert result["ok"] is False
    assert "S-holder" in result["error"]
    assert FOREVER in result["error"]

    audit = (hai_home / "audit" / "opencode-gate.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(audit) == 1
    entry = json.loads(audit[0])
    assert entry["event"] == "opencode_gate_block"
    assert entry["reason"] == "foreign_live_writer"
    assert entry["tool"] == "write"
    assert entry["holder"]["session_id"] == "S-holder"
    assert entry["holder"]["expires_at"] == FOREVER


@requires_node
def test_bash_is_treated_like_write(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    _live_slot(hai_home, project)

    result = _run(
        tmp_path,
        tool="bash",
        session_id="ses_other",
        project_root=project,
        hai_home=hai_home,
    )
    assert result["ok"] is False


@requires_node
def test_the_second_session_is_blocked_after_the_first_one_wrote(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"

    first = _run(tmp_path, session_id="ses_first", project_root=project, hai_home=hai_home)
    assert first["ok"] is True

    second = _run(tmp_path, session_id="ses_second", project_root=project, hai_home=hai_home)
    assert second["ok"] is False
    assert "ses_first" in second["error"]

    audit = (hai_home / "audit" / "opencode-gate.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(audit) == 1


@requires_node
def test_a_dead_pid_does_not_block(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    _live_slot(hai_home, project, pid=4194303)

    result = _run(tmp_path, session_id="ses_other", project_root=project, hai_home=hai_home)
    assert result["ok"] is True

    slot = writers.read_writer(hai_home, str(project))
    assert slot["session_id"] == "ses_other"


@requires_node
def test_an_expired_lease_does_not_block(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    _live_slot(hai_home, project, lease_expires_at=PAST)

    result = _run(tmp_path, session_id="ses_other", project_root=project, hai_home=hai_home)
    assert result["ok"] is True


@requires_node
def test_an_expired_slot_does_not_block(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    _live_slot(hai_home, project, expires_at=PAST, lease_expires_at=PAST)

    result = _run(tmp_path, session_id="ses_other", project_root=project, hai_home=hai_home)
    assert result["ok"] is True


@requires_node
def test_a_broken_slot_file_does_not_block(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    path = writers.writer_file(hai_home, str(project))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")

    result = _run(tmp_path, session_id="ses_other", project_root=project, hai_home=hai_home)
    assert result["ok"] is True
    assert not (hai_home / "audit" / "opencode-gate.jsonl").exists()


@requires_node
def test_a_missing_hai_home_does_not_block(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "does-not-exist"

    result = _run(tmp_path, session_id="ses_other", project_root=project, hai_home=hai_home)
    assert result["ok"] is True


@requires_node
def test_gate_off_disables_the_hook(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    _live_slot(hai_home, project)

    result = _run(
        tmp_path,
        session_id="ses_other",
        project_root=project,
        hai_home=hai_home,
        env={"HAI_GATE": "off"},
    )
    assert result["ok"] is True
    assert not (hai_home / "audit" / "opencode-gate.jsonl").exists()
    assert writers.read_writer(hai_home, str(project))["session_id"] == "S-holder"


@requires_node
def test_the_slot_is_written_once_and_then_only_read(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"

    first = _run(tmp_path, session_id="ses_first", project_root=project, hai_home=hai_home)
    assert first["ok"] is True
    path = writers.writer_file(hai_home, str(project))
    claimed = path.read_text(encoding="utf-8")

    second = _run(tmp_path, session_id="ses_first", project_root=project, hai_home=hai_home)
    assert second["ok"] is True
    assert path.read_text(encoding="utf-8") == claimed


@requires_node
def test_the_plugin_and_the_control_plane_use_the_same_slot_file(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"

    result = _run(tmp_path, session_id="ses_first", project_root=project, hai_home=hai_home)
    assert result["ok"] is True
    assert result["writer_file"] == str(writers.writer_file(hai_home, str(project)))
    assert writers.read_writer(hai_home, str(project)) is not None


@requires_node
def test_the_horizon_is_extended_when_it_runs_out(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"

    start = int(time.time() * 1000)
    first = _run(tmp_path, session_id="ses_first", project_root=project, hai_home=hai_home, now=start)
    assert first["ok"] is True
    path = writers.writer_file(hai_home, str(project))
    claimed = json.loads(path.read_text(encoding="utf-8"))
    assert writers.parse_timestamp(claimed["expires_at"]) > start / 1000

    # 20 minutes later the horizon is nearly used up: the slot is extended.
    later = start + 20 * 60 * 1000
    second = _run(tmp_path, session_id="ses_first", project_root=project, hai_home=hai_home, now=later)
    assert second["ok"] is True
    renewed = json.loads(path.read_text(encoding="utf-8"))
    assert renewed["expires_at"] > claimed["expires_at"]
    assert renewed["session_id"] == "ses_first"


@requires_node
def test_a_slot_of_an_ancestor_root_is_used(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    sub = project / "src"
    sub.mkdir()
    hai_home = tmp_path / "hai_home"
    _live_slot(hai_home, project)

    result = _run(tmp_path, session_id="ses_other", project_root=sub, hai_home=hai_home)
    assert result["ok"] is False
    assert "S-holder" in result["error"]


@requires_node
def test_the_own_session_is_not_blocked_by_its_own_lease(tmp_path: Path) -> None:
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    hai_home = tmp_path / "hai_home"
    session_id = "ses_owner"
    key = "h-" + hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:12]
    _live_slot(hai_home, project, harness_id=key, session_id="S-owner")

    result = _run(tmp_path, session_id=session_id, project_root=project, hai_home=hai_home)
    assert result["ok"] is True

