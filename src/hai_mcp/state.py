from __future__ import annotations

import hashlib
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hai_mcp.boundary import strict_int
from hai_mcp.build_info import describe_build
from hai_mcp.config import Config, ensure_hai_home
from hai_mcp.ids import validate_intake_id, validate_mission_id
from hai_mcp.locking import mission_state_lock
from hai_mcp.mission import MissionEngine, _new_id, _utc_now
from hai_mcp.projects import ProjectStore
from hai_mcp.paths import (
    PathError,
    assert_under,
    confined_artifact_dir,
    ensure_artifact_dir,
    require_project_path,
)
from hai_mcp.preflight import (
    BLOCKER,
    decide_readiness,
    environment_report,
    finding,
)
from hai_mcp.storage import atomic_write_text, read_json, write_json

ARTIFACT_NAMES = [
    "PROJECT_STATE.md",
    "PROMPT.md",
    "INTENT.md",
    "CODE_STATE.md",
    "BRIEFING.md",
    "NEXT_STEP.md",
    "NEXT_STEP.proposed.md",
    "EXECUTOR_HANDOFF_NEXT_STEP.md",
    "EXECUTION_REPORT_NEXT_STEP.md",
    "VALIDATION_REPORT_NEXT_STEP.md",
    "VERIFICATION_REPORT_NEXT_STEP.md",
    "LOOP_STATUS_NEXT_STEP.md",
    "BLOCKED_LOG_NEXT_STEP.md",
    "DRIFT_LOG.md",
]


@dataclass
class ControlPlane:
    cfg: Config

    def __post_init__(self) -> None:
        ensure_hai_home(self.cfg)
        self.mission = MissionEngine(self.cfg)

    @property
    def active_path(self) -> Path:
        return self.cfg.hai_home / "ACTIVE_CONTEXT.json"

    @property
    def inbox_dir(self) -> Path:
        return self.cfg.hai_home / "inbox"

    @property
    def checkpoints_dir(self) -> Path:
        return self.cfg.hai_home / "history" / "checkpoints"

    @property
    def intake_dir(self) -> Path:
        return self.cfg.hai_home / "intake"

    @property
    def distill_dir(self) -> Path:
        return self.cfg.hai_home / "distillations"

    @property
    def stop_dir(self) -> Path:
        return self.cfg.hai_home / "stops"

    def load_active(self) -> dict[str, Any]:
        data = read_json(self.active_path, {"version": 1, "focus_id": None, "active": []})
        if "active" not in data or not isinstance(data["active"], list):
            data["active"] = []
        return data

    def save_active(self, data: dict[str, Any]) -> None:
        write_json(self.active_path, data)

    def health(self, project_path: str | None = None) -> dict[str, Any]:
        home = ensure_hai_home(self.cfg)
        result: dict[str, Any] = {
            "ok": True,
            "server": "hai-mcp",
            "version": "0.1.0",
            "hai_home": str(home),
            "hai_home_writable": os.access(home, os.W_OK),
            "model_calls": False,
            "max_active_lanes": self.cfg.max_active_lanes,
            "kernel": "contract_kernel",
            "authenticated_owner": False,
            "semantic_verification": False,
            "projects": ProjectStore(home).list_projects(),
            "owner_gate": self.mission.owner_gate.describe(),
            "build": describe_build(),
        }
        if self.cfg.warnings:
            result["config_warnings"] = list(self.cfg.warnings)
        if project_path:
            try:
                project = require_project_path(project_path)
                ad = confined_artifact_dir(self.cfg, project)
                result["project_path"] = str(project)
                result["artifact_dir"] = str(ad)
                result["artifact_dir_exists"] = ad.is_dir()
            except PathError as exc:
                return {"ok": False, "error": exc.code, "message": exc.message}
        return result

    def status(self, project_path: str | None = None) -> dict[str, Any]:
        active = self.load_active()
        inbox_count = len(list(self.inbox_dir.glob("*.md"))) if self.inbox_dir.is_dir() else 0
        out: dict[str, Any] = {
            "ok": True,
            "focus_id": active.get("focus_id"),
            "active": active.get("active", []),
            "active_count": len(active.get("active", [])),
            "max_active_lanes": self.cfg.max_active_lanes,
            "inbox_count": inbox_count,
            "hai_home": str(self.cfg.hai_home),
            "owner_gate": self.cfg.owner_gate,
            "pending_owner_challenges": self.mission.owner_gate.pending_count(),
            "slots": self.slot_status(),
        }
        if project_path:
            try:
                project = require_project_path(project_path)
                ad = confined_artifact_dir(self.cfg, project)
                next_step = ad / "NEXT_STEP.md"
                out["project_path"] = str(project)
                out["has_next_step"] = next_step.is_file()
                out["has_proposed"] = (ad / "NEXT_STEP.proposed.md").is_file()
            except PathError as exc:
                return {"ok": False, "error": exc.code, "message": exc.message}
        return out

    def get_next_step(self, project_path: str) -> dict[str, Any]:
        try:
            project = require_project_path(project_path)
            ad = confined_artifact_dir(self.cfg, project)
            path = ad / "NEXT_STEP.md"
            if path.is_symlink():
                assert_under(path, ad)  # reject a symlinked NEXT_STEP.md escaping the artifact dir
        except PathError as exc:
            return {"ok": False, "error": exc.code, "message": exc.message}
        if not path.is_file():
            return {
                "ok": True,
                "exists": False,
                "path": str(path),
                "content": None,
                "source": "none",
            }
        return {
            "ok": True,
            "exists": True,
            "path": str(path),
            "content": path.read_text(encoding="utf-8"),
            "source": "canonical",
        }

    def read_artifacts(self, project_path: str, max_chars: Any = 4000) -> dict[str, Any]:
        try:
            project = require_project_path(project_path)
            ad = confined_artifact_dir(self.cfg, project)
        except PathError as exc:
            return {"ok": False, "error": exc.code, "message": exc.message}
        parsed, err = strict_int(max_chars, "max_chars", min_value=1)
        if err:
            return err
        assert parsed is not None
        max_chars = max(500, min(parsed, 20000))
        artifacts: dict[str, Any] = {}
        for name in ARTIFACT_NAMES:
            p = ad / name
            if p.is_symlink():
                try:
                    assert_under(p, ad)  # skip a symlinked artifact file escaping the artifact dir
                except PathError:
                    continue
            if not p.is_file():
                continue
            text = p.read_text(encoding="utf-8")
            truncated = len(text) > max_chars
            artifacts[name] = {
                "path": str(p),
                "chars": len(text),
                "truncated": truncated,
                "content": text[:max_chars],
            }
        return {
            "ok": True,
            "project_path": str(project),
            "artifact_dir": str(ad),
            "artifact_dir_exists": ad.is_dir(),
            "artifacts": artifacts,
            "present": sorted(artifacts.keys()),
        }

    def park(self, text: str, tags: list[str] | None = None) -> dict[str, Any]:
        if not text or not str(text).strip():
            return {"ok": False, "error": "invalid_args", "message": "text is required"}
        ts = time.strftime("%Y%m%dT%H%M%S")
        # unique suffix so multiple parks within the same second never overwrite (verlustfrei parken)
        slug = f"park_{ts}_{os.getpid()}_{uuid.uuid4().hex[:8]}.md"
        path = self.inbox_dir / slug
        tag_line = ", ".join(tags or [])
        body = (
            f"# Parked thought\n\n"
            f"- created: {time.strftime('%Y-%m-%dT%H:%M:%S%z')}\n"
            f"- tags: {tag_line or '(none)'}\n\n"
            f"{text.strip()}\n"
        )
        before = self.load_active()
        atomic_write_text(path, body)
        after = self.load_active()
        return {
            "ok": True,
            "path": str(path),
            "active_unchanged": before == after,
            "active_count": len(after.get("active", [])),
            "message": "parked; ACTIVE lanes not modified",
        }

    def set_focus(
        self,
        focus_id: str,
        project_path: str | None = None,
        label: str | None = None,
        release: bool = False,
    ) -> dict[str, Any]:
        if not focus_id or not str(focus_id).strip():
            return {"ok": False, "error": "invalid_args", "message": "focus_id is required"}
        focus_id = focus_id.strip()
        data = self.load_active()
        active: list[dict[str, Any]] = list(data.get("active", []))
        existing_ids = {item.get("id") for item in active}
        if release is True:
            # Releasing a lane is the allowed recovery when the soft lane capacity is
            # full. It touches the lane list only - no work product, no owner gate.
            if focus_id not in existing_ids:
                return {
                    "ok": False,
                    "error": "invalid_args",
                    "message": f"no ACTIVE lane with id {focus_id!r}",
                    "active": active,
                }
            active = [item for item in active if item.get("id") != focus_id]
            data["active"] = active
            if data.get("focus_id") == focus_id:
                data["focus_id"] = active[0].get("id") if active else None
            self.save_active(data)
            return {
                "ok": True,
                "released": focus_id,
                "focus_id": data.get("focus_id"),
                "active": active,
                "active_count": len(active),
                "message": "lane released; no work product was touched",
            }
        if focus_id not in existing_ids:
            if len(active) >= self.cfg.max_active_lanes:
                return {
                    "ok": False,
                    "error": "max_active_lanes",
                    "message": (
                        f"already {len(active)} ACTIVE lanes "
                        f"(max {self.cfg.max_active_lanes}); park or drop one first"
                    ),
                    "active": active,
                }
            entry: dict[str, Any] = {
                "id": focus_id,
                "label": label or focus_id,
                "activated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }
            if project_path:
                try:
                    project = require_project_path(project_path)
                    entry["project_path"] = str(project)
                except PathError as exc:
                    return {"ok": False, "error": exc.code, "message": exc.message}
            active.append(entry)
        else:
            # update label/project if provided
            for item in active:
                if item.get("id") == focus_id:
                    if label:
                        item["label"] = label
                    if project_path:
                        try:
                            project = require_project_path(project_path)
                            item["project_path"] = str(project)
                        except PathError as exc:
                            return {"ok": False, "error": exc.code, "message": exc.message}
        data["active"] = active
        data["focus_id"] = focus_id
        self.save_active(data)
        return {
            "ok": True,
            "focus_id": focus_id,
            "active": active,
            "active_count": len(active),
        }

    def propose_next_step(self, project_path: str, content: str) -> dict[str, Any]:
        if not content or not str(content).strip():
            return {"ok": False, "error": "invalid_args", "message": "content is required"}
        try:
            project = require_project_path(project_path)
            ad = ensure_artifact_dir(self.cfg, project)
        except PathError as exc:
            return {"ok": False, "error": exc.code, "message": exc.message}
        path = ad / "NEXT_STEP.proposed.md"
        header = (
            f"<!-- proposed by hai-mcp at {time.strftime('%Y-%m-%dT%H:%M:%S%z')} "
            f"— not canonical until hai_accept_next_step -->\n\n"
        )
        atomic_write_text(path, header + content.strip() + "\n")
        return {
            "ok": True,
            "path": str(path),
            "canonical": False,
            "message": "proposal written; promote via hai_accept_next_step (owner-gated)",
        }

    def accept_next_step(
        self,
        project_path: str,
        owner_ack: Any = False,
        reason: str | None = None,
        content: str | None = None,
        owner_code: Any = None,
    ) -> dict[str, Any]:
        reason_text = str(reason or "").strip()

        # Legacy gate (HAI_OWNER_GATE=ack_legacy): the client asserts approval itself.
        if self.cfg.owner_gate == "ack_legacy":
            if owner_ack is not True:
                return {
                    "ok": False,
                    "error": "owner_gate_required",
                    "gate": "ack_legacy",
                    "message": "hai_accept_next_step requires owner_ack=true (literal boolean) and a reason",
                }
            if not reason_text:
                return {
                    "ok": False,
                    "error": "owner_gate_required",
                    "gate": "ack_legacy",
                    "message": "reason is required when accepting a next step",
                }

        try:
            project = require_project_path(project_path)
            ad = ensure_artifact_dir(self.cfg, project)
        except PathError as exc:
            return {"ok": False, "error": exc.code, "message": exc.message}
        proposed = ad / "NEXT_STEP.proposed.md"
        if content and str(content).strip():
            body = content.strip() + "\n"
        elif proposed.is_file():
            body = proposed.read_text(encoding="utf-8")
            # strip proposal marker lines
            lines = [
                ln
                for ln in body.splitlines()
                if not ln.startswith("<!-- proposed by hai-mcp")
            ]
            body = "\n".join(lines).strip() + "\n"
        else:
            return {
                "ok": False,
                "error": "no_proposal",
                "message": "no NEXT_STEP.proposed.md and no content provided",
            }

        # Nonce gate (default): the code is bound to THIS body — swapping content after
        # the owner saw it invalidates the challenge.
        if self.cfg.owner_gate == "ack_legacy":
            gate_info: dict[str, Any] = {"gate": "ack_legacy"}
        else:
            body_sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
            passed, gate_result = self.mission.owner_gate.require(
                action="accept_next_step",
                subject={"project_path": str(project), "body_sha256": body_sha},
                summary=f"Accept NEXT_STEP for {project.name}",
                preview={"project_path": str(project), "next_step": body.strip()[:600]},
                owner_code=owner_code,
            )
            if not passed:
                return gate_result
            gate_info = gate_result
            if not reason_text:
                if gate_info.get("channel") == "touchid":
                    reason_text = f"owner approved with Touch ID ({gate_info['challenge_id']})"
                else:
                    reason_text = f"owner code accepted ({gate_info['challenge_id']})"

        canonical = ad / "NEXT_STEP.md"
        history_dir = ad / "history"
        history_dir.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%S")
        if canonical.is_file():
            atomic_write_text(
                history_dir / f"NEXT_STEP_{stamp}_prev.md",
                canonical.read_text(encoding="utf-8"),
            )
        meta = (
            f"\n\n---\n"
            f"_Accepted via hai-mcp_\n"
            f"- at: {time.strftime('%Y-%m-%dT%H:%M:%S%z')}\n"
            f"- reason: {reason_text}\n"
            f"- gate: {gate_info['gate']}\n"
        )
        # avoid duplicating meta if re-accepting same body
        final = body.rstrip() + meta
        atomic_write_text(canonical, final)
        if proposed.is_file():
            proposed.unlink()
        hist_note = {
            "event": "accept_next_step",
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "reason": reason_text,
            "project_path": str(project),
            "path": str(canonical),
            "owner_gate": gate_info,
        }
        write_json(history_dir / f"accept_{stamp}.json", hist_note)
        return {
            "ok": True,
            "path": str(canonical),
            "canonical": True,
            "reason": reason_text,
            "owner_gate": gate_info,
        }

    def checkpoint(self, note: str | None = None, project_path: str | None = None) -> dict[str, Any]:
        stamp = time.strftime("%Y%m%dT%H%M%S")
        cp_dir = self.checkpoints_dir / stamp
        cp_dir.mkdir(parents=True, exist_ok=True)
        active = self.load_active()
        write_json(cp_dir / "ACTIVE_CONTEXT.json", active)
        payload: dict[str, Any] = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "note": note or "",
            "focus_id": active.get("focus_id"),
            "active": active.get("active", []),
        }
        if project_path:
            try:
                project = require_project_path(project_path)
                ad = confined_artifact_dir(self.cfg, project)
                art_snap: dict[str, str] = {}
                if ad.is_dir():
                    for name in ("NEXT_STEP.md", "NEXT_STEP.proposed.md", "BRIEFING.md", "PROJECT_STATE.md"):
                        p = ad / name
                        if p.is_symlink():
                            try:
                                assert_under(p, ad)  # skip symlinked artifact escaping the dir
                            except PathError:
                                continue
                        if p.is_file():
                            dest = cp_dir / "project" / name
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            atomic_write_text(dest, p.read_text(encoding="utf-8"))
                            art_snap[name] = str(dest)
                payload["project_path"] = str(project)
                payload["artifacts"] = art_snap
            except PathError as exc:
                return {"ok": False, "error": exc.code, "message": exc.message}
        write_json(cp_dir / "meta.json", payload)
        return {
            "ok": True,
            "checkpoint_id": stamp,
            "path": str(cp_dir),
            "meta": payload,
        }

    def open_mission(
        self,
        objective: str,
        artifact: str,
        done_criteria: list[Any] | None,
        non_goals: list[str] | None,
        constraints: dict[str, Any] | None,
        owner: str,
        supersede_orphan: Any = False,
        supersede_reason: str = "",
        owner_ack: Any = False,
        owner_code: Any = None,
    ) -> dict[str, Any]:
        return self.mission.open_mission(
            objective=objective,
            artifact=artifact,
            done_criteria=done_criteria,
            non_goals=non_goals,
            constraints=constraints,
            owner=owner,
            supersede_orphan=supersede_orphan,
            supersede_reason=supersede_reason,
            owner_ack=owner_ack,
            owner_code=owner_code,
        )

    def authorize_session(
        self,
        mission_id: str,
        contract_version: Any,
        agent_identity: str,
        role: str,
        contribution: str,
        expected_result: str,
        duration_minutes: Any,
        capabilities: list[str] | None = None,
        criterion_ids: list[str] | None = None,
        device_id: str | None = None,
        harness_id: str | None = None,
    ) -> dict[str, Any]:
        return self.mission.authorize_session(
            mission_id=mission_id,
            contract_version=contract_version,
            agent_identity=agent_identity,
            role=role,
            contribution=contribution,
            expected_result=expected_result,
            duration_minutes=duration_minutes,
            capabilities=capabilities,
            criterion_ids=criterion_ids,
            device_id=device_id,
            harness_id=harness_id,
        )

    def bind_project(
        self,
        project_id: str,
        device_id: str,
        local_path: str,
        owner_ack: Any = False,
        reason: str = "",
    ) -> dict[str, Any]:
        return self.mission.bind_project(
            project_id=project_id,
            device_id=device_id,
            local_path=local_path,
            owner_ack=owner_ack,
            reason=reason,
        )

    def get_contract(self, session_id: str) -> dict[str, Any]:
        return self.mission.get_contract(session_id)

    def check_activity(
        self,
        session_id: str,
        activity_step: str,
        affected_paths: list[str] | None = None,
        trace_events: list[dict[str, Any]] | None = None,
        criterion_id: str | None = None,
        activity_kind: str | None = None,
        evidence: dict[str, Any] | None = None,
        declares_blocker: Any = False,
    ) -> dict[str, Any]:
        return self.mission.check_activity(
            session_id=session_id,
            activity_step=activity_step,
            affected_paths=affected_paths,
            trace_events=trace_events,
            criterion_id=criterion_id,
            activity_kind=activity_kind,
            evidence=evidence,
            declares_blocker=declares_blocker,
        )

    def park_item(
        self,
        idea: str,
        origin_session_id: str,
        trigger_event: str,
        mission_id: str,
        rationale: str,
    ) -> dict[str, Any]:
        return self.mission.park_item(
            idea=idea,
            origin_session_id=origin_session_id,
            trigger_event=trigger_event,
            mission_id=mission_id,
            rationale=rationale,
        )

    def recontract(
        self,
        mission_id: str,
        contract_version: Any,
        reason: str,
        changes: dict[str, Any],
        mode: str = "normal",
        owner_ack: Any = False,
        break_glass_marker: Any = False,
        owner_code: Any = None,
    ) -> dict[str, Any]:
        return self.mission.recontract(
            mission_id=mission_id,
            contract_version=contract_version,
            reason=reason,
            changes=changes,
            mode=mode,
            owner_ack=owner_ack,
            break_glass_marker=break_glass_marker,
            owner_code=owner_code,
        )

    def close_mission(
        self,
        mission_id: str,
        contract_version: Any,
        evidence: dict[str, Any] | None,
        outcome_summary: str,
        closure: str,
        owner_ack: Any = False,
        device_id: str | None = None,
        owner_code: Any = None,
    ) -> dict[str, Any]:
        return self.mission.close_mission(
            mission_id=mission_id,
            contract_version=contract_version,
            evidence=evidence,
            outcome_summary=outcome_summary,
            closure=closure,
            owner_ack=owner_ack,
            device_id=device_id,
            owner_code=owner_code,
        )

    # --- Additional daily-loop flow surface (thin, over the hardened engine) ---

    def intake(self, raw: str) -> dict[str, Any]:
        """Capture a raw, immutable thought. Returns only an id — never actionable, never an agent trigger."""
        if not raw or not str(raw).strip():
            return {"ok": False, "error": "invalid_args", "message": "raw intake text is required"}
        intake_id = _new_id("I")
        self.intake_dir.mkdir(parents=True, exist_ok=True)
        path = self.intake_dir / f"{intake_id}.json"
        try:
            assert_under(self.intake_dir, self.cfg.hai_home)
            assert_under(path, self.cfg.hai_home)
        except PathError as exc:
            return {"ok": False, "error": exc.code, "message": exc.message}
        record = {
            "intake_id": intake_id,
            "raw": str(raw),
            "actionable": False,
            "captured_at": _utc_now(),
        }
        write_json(path, record)
        return {
            "ok": True,
            "intake_id": intake_id,
            "actionable": False,
            "message": "captured only; no decision and no action taken",
        }

    def distill(
        self,
        intake_id: str,
        decision: str,
        next_step: str,
        parklist: list[str] | None = None,
    ) -> dict[str, Any]:
        """Reduce an intake to EXACTLY one decision + one next step; everything else is parked.

        The server enforces cardinality: 0 or >1 decisions/steps are rejected, and a single
        field carrying a bundled multi-line plan is refused (crude anti-smuggle guard).
        """
        ok, msg = validate_intake_id(intake_id)
        if not ok:
            return {"ok": False, "error": "invalid_args", "message": msg}
        ipath = self.intake_dir / f"{intake_id}.json"
        if not ipath.is_file():
            return {"ok": False, "error": "invalid_args", "message": f"intake not found: {intake_id}"}

        decision = str(decision or "").strip()
        next_step = str(next_step or "").strip()
        if not decision:
            return {"ok": False, "error": "invalid_args", "message": "exactly one decision is required"}
        if not next_step:
            return {"ok": False, "error": "invalid_args", "message": "exactly one next_step is required"}
        if "\n" in decision or "\n" in next_step:
            return {
                "ok": False,
                "error": "invalid_args",
                "message": "decision and next_step must each be a single item (no bundled multi-line plan)",
            }

        parklist = [str(x).strip() for x in (parklist or []) if str(x).strip()]
        parked_paths: list[str] = []
        for item in parklist:
            r = self.park(item, tags=["distilled", intake_id])
            if r.get("ok"):
                parked_paths.append(r["path"])

        distill_id = _new_id("A")
        self.distill_dir.mkdir(parents=True, exist_ok=True)
        path = self.distill_dir / f"{distill_id}.json"
        try:
            assert_under(self.distill_dir, self.cfg.hai_home)
            assert_under(path, self.cfg.hai_home)
        except PathError as exc:
            return {"ok": False, "error": exc.code, "message": exc.message}
        record = {
            "distill_id": distill_id,
            "intake_id": intake_id,
            "decision": decision,
            "next_step": next_step,
            "parked_count": len(parked_paths),
            "distilled_at": _utc_now(),
        }
        write_json(path, record)
        return {
            "ok": True,
            "intake_id": intake_id,
            "decision": decision,
            "next_step": next_step,
            "parked_count": len(parked_paths),
            "message": "one decision, one next step; the rest is parked",
        }

    def stop_day(
        self,
        day: str,
        loop_closed: bool,
        clearer: str,
        agency_gained: str,
        manual_practice: list[str] | None = None,
    ) -> dict[str, Any]:
        """Hard terminal for the workday: record the three answers, invalidate active leases.

        Does NOT complete or abandon a mission (that needs proof/owner gate); the mission is
        left paused (leases revoked) and there is deliberately no next-day plan.

        ``manual_practice`` is the currency logbook: what the human did by hand today
        (read a diff, ran the tests, wrote a regex). Like a pilot's manual-flying log —
        the skills needed to verify the agent stay current only if they are exercised.
        """
        day = str(day or "").strip()
        if not day:
            return {"ok": False, "error": "invalid_args", "message": "day is required"}
        if manual_practice is not None and not isinstance(manual_practice, list):
            return {"ok": False, "error": "invalid_args", "message": "manual_practice must be a list of strings"}
        practice = [str(x).strip() for x in (manual_practice or []) if str(x).strip()]

        paused_mission = None
        revoked: list[str] = []
        with mission_state_lock(self.cfg.hai_home):
            active = self.mission.load_active_pointer()
            if active.get("mission_id") and active.get("status") == "active":
                paused_mission = active["mission_id"]
                revoked = self.mission.revoke_all_sessions(paused_mission, reason="day_stopped")

        stop_id = _new_id("A")
        self.stop_dir.mkdir(parents=True, exist_ok=True)
        path = self.stop_dir / f"{stop_id}.json"
        try:
            assert_under(self.stop_dir, self.cfg.hai_home)
            assert_under(path, self.cfg.hai_home)
        except PathError as exc:
            return {"ok": False, "error": exc.code, "message": exc.message}
        record = {
            "stop_id": stop_id,
            "day": day,
            "loop_closed": bool(loop_closed),
            "clearer": str(clearer or "").strip(),
            "agency_gained": str(agency_gained or "").strip(),
            "manual_practice": practice,
            "paused_mission": paused_mission,
            "revoked_sessions": revoked,
            "next_mission": None,
            "stopped_at": _utc_now(),
        }
        write_json(path, record)
        return {
            "ok": True,
            "status": "day_stopped",
            "day": day,
            "stop_id": stop_id,
            "path": str(path),
            "manual_practice": practice,
            "paused_mission": paused_mission,
            "revoked_sessions": revoked,
            "next_mission": None,
            "message": "day sealed; leases invalidated; no next-day plan; parked items stay parked",
        }

    def recover(self, checkpoint_id: str | None = None) -> dict[str, Any]:
        cps = sorted(
            [p for p in self.checkpoints_dir.iterdir() if p.is_dir()],
            key=lambda p: p.name,
        )
        if not cps and not checkpoint_id:
            active = self.load_active()
            return {
                "ok": True,
                "mode": "no_checkpoint",
                "next_action": "Call hai_status, then hai_get_next_step on the focus project. If unclear, park meta thoughts and set one focus.",
                "focus_id": active.get("focus_id"),
                "active": active.get("active", []),
            }
        if checkpoint_id:
            cp = self.checkpoints_dir / checkpoint_id
            if not cp.is_dir():
                return {
                    "ok": False,
                    "error": "invalid_args",
                    "message": f"checkpoint not found: {checkpoint_id}",
                }
        else:
            cp = cps[-1]
        meta = read_json(cp / "meta.json", {})
        snap_active = read_json(cp / "ACTIVE_CONTEXT.json", {})
        return {
            "ok": True,
            "mode": "from_checkpoint",
            "checkpoint_id": cp.name,
            "path": str(cp),
            "meta": meta,
            "snapshot_active": snap_active,
            "next_action": (
                "Do not rebuild architecture. Restore focus from snapshot if needed, "
                "read NEXT_STEP.md, execute only that step or ask Owner."
            ),
        }

    # --- Read-only diagnosis: occupied slots and executable-path preflight ---

    def slot_status(self) -> dict[str, Any]:
        """Read-only diagnosis of the occupied slots (ACTIVE lanes + the mission slot).

        Answers what an orchestrator actually needs: why is the workflow blocked, how
        much capacity is really used, and which allowed lifecycle action clears it.
        """
        active = self.load_active()
        lanes = list(active.get("active", []) or [])
        max_lanes = int(self.cfg.max_active_lanes)
        used = len(lanes)
        lane_blocked = used >= max_lanes
        lane_actions: list[dict[str, Any]] = []
        if lane_blocked:
            lane_actions.append(
                {
                    "tool": "hai_set_focus",
                    "arguments": {"focus_id": "<lane id>", "release": True},
                    "owner_gate_required": False,
                    "effect": (
                        "releases one ACTIVE lane slot; lane capacity is soft, so no owner "
                        "gate is needed and no work product is touched"
                    ),
                }
            )
        lane_block: dict[str, Any] = {
            "max": max_lanes,
            "used": used,
            "free": max(0, max_lanes - used),
            "focus_id": active.get("focus_id"),
            "items": [
                {
                    "id": item.get("id"),
                    "label": item.get("label"),
                    "project_path": item.get("project_path"),
                    "activated_at": item.get("activated_at"),
                }
                for item in lanes
            ],
            "capacity_effect": "blocked" if lane_blocked else "available",
            "capacity_reason": (
                f"{used} of {max_lanes} ACTIVE lanes are occupied; no further focus lane "
                "can be added until one is released"
                if lane_blocked
                else None
            ),
            "allowed_actions": lane_actions,
            "owner_gate_required": False,
        }

        pointer = self.mission.load_active_pointer()
        mission_id = (
            str(pointer["mission_id"])
            if pointer.get("status") == "active" and pointer.get("mission_id")
            else None
        )
        mission_block: dict[str, Any] = {
            "mission_id": mission_id,
            "state": "none",
            "capacity_effect": "available",
            "capacity_reason": None,
            "lease": {
                "state": "none",
                "valid_leases": [],
                "expired_leases": [],
                "stale_leases": [],
                "revoked_leases": [],
            },
            "allowed_actions": [],
            "owner_gate_required": False,
        }
        if mission_id:
            lease = self.mission.mission_lease_state(mission_id)
            contract = self.mission.current_contract(mission_id) or {}
            live = lease["lease_state"] == "live"
            fresh = lease["lease_state"] == "none"
            supersede_action = {
                "tool": "hai_open_mission",
                "arguments": {
                    "supersede_orphan": True,
                    "supersede_reason": "<why the mission in the slot is abandoned>",
                },
                "owner_gate_required": True,
                "effect": (
                    "abandons the mission in the slot under the owner gate and opens "
                    "the new mission in one call"
                ),
            }
            abandon_action = {
                "tool": "hai_close_mission",
                "arguments": {
                    "mission_id": mission_id,
                    "closure": "abandoned",
                    "outcome_summary": "<why the mission is abandoned>",
                    "owner_code": "<code from the owner channel>",
                },
                "owner_gate_required": True,
                "effect": (
                    "closes the mission under the owner gate; the next mission can be "
                    "opened afterwards"
                ),
            }
            if live:
                state = "live"
                reason = (
                    f"the mission slot holds the live mission {mission_id} (a valid session "
                    "lease is running); only one mission can be active at a time"
                )
                actions = [
                    {
                        "tool": "hai_close_mission",
                        "arguments": {
                            "mission_id": mission_id,
                            "closure": "completed",
                            "evidence": "<verified evidence per done criterion>",
                        },
                        "owner_gate_required": False,
                        "effect": (
                            "frees the mission slot once every done criterion is backed "
                            "by verified evidence"
                        ),
                    },
                    abandon_action,
                ]
                gate_required = False
            elif fresh:
                state = "fresh"
                reason = (
                    f"the mission slot holds the mission {mission_id} (no worker lease yet); "
                    "only one mission can be active at a time, so a new mission cannot open "
                    "until this one is closed or superseded"
                )
                actions = [
                    {
                        "tool": "hai_authorize_session",
                        "arguments": {
                            "mission_id": mission_id,
                            "contract_version": lease.get("contract_version"),
                            "agent_identity": "<worker>",
                            "role": "<role>",
                            "contribution": "<contribution>",
                            "expected_result": "<expected result>",
                            "duration_minutes": 30,
                            "criterion_ids": ["<criterion id>"],
                        },
                        "owner_gate_required": False,
                        "effect": "starts the work in the slot; no owner gate needed",
                    },
                    supersede_action,
                    abandon_action,
                ]
                gate_required = False
            else:
                state = "frozen"
                reason = (
                    f"the mission slot holds the frozen mission {mission_id} (no valid "
                    "session lease); a new mission cannot open until it is closed under "
                    "the owner gate"
                )
                actions = [supersede_action, abandon_action]
                gate_required = True
            mission_block = {
                "mission_id": mission_id,
                "state": state,
                "objective": str(contract.get("objective", ""))[:200],
                "contract_version": lease.get("contract_version"),
                "capacity_effect": "blocked",
                "capacity_reason": reason,
                "lease": {
                    "state": lease["lease_state"],
                    "valid_leases": lease["valid_leases"],
                    "expired_leases": lease["expired_leases"],
                    "stale_leases": lease["stale_leases"],
                    "revoked_leases": lease["revoked_leases"],
                },
                "allowed_actions": actions,
                "owner_gate_required": gate_required,
            }

        reasons: list[str] = []
        if lane_blocked and lane_block["capacity_reason"]:
            reasons.append(lane_block["capacity_reason"])
        if mission_block["capacity_effect"] == "blocked" and mission_block["capacity_reason"]:
            reasons.append(mission_block["capacity_reason"])
        return {
            "ok": True,
            "lanes": lane_block,
            "mission": mission_block,
            "capacity": {
                "state": "degraded" if reasons else "ok",
                "reasons": reasons,
                "owner_gate": self.mission.owner_gate.describe(),
            },
        }


    def preflight(
        self,
        *,
        mission_id: str | None = None,
        contract_version: Any = None,
        agent_identity: str | None = None,
        role: str | None = None,
        contribution: str | None = None,
        expected_result: str | None = None,
        duration_minutes: Any = None,
        criterion_ids: list[str] | None = None,
        capabilities: list[str] | None = None,
        device_id: str | None = None,
        harness_id: str | None = None,
        worker_command: str | None = None,
        worktree_path: str | None = None,
        reference_paths: list[str] | None = None,
        worker_flags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Read-only: may the intended work step run, and who has to act?

        HAI authorization and external worker executability are checked separately, so a
        granted lease is never mistaken for an executable worker. The result is one
        readiness value - ready, owner_decision_required or environment_blocked - plus
        the concrete next action and, when needed, exactly one owner decision.
        """
        lease_fields: dict[str, Any] = {
            "agent_identity": agent_identity,
            "role": role,
            "contribution": contribution,
            "expected_result": expected_result,
            "duration_minutes": duration_minutes,
            "criterion_ids": criterion_ids,
        }
        provided = {key for key, value in lease_fields.items() if value not in (None, "", [])}
        lease_intent = bool(provided)
        if lease_intent and provided != set(lease_fields):
            missing = sorted(set(lease_fields) - provided)
            return {
                "ok": False,
                "error": "invalid_args",
                "message": "incomplete lease intent; missing: " + ", ".join(missing),
                "required_lease_fields": sorted(lease_fields),
            }
        duration: int | None = None
        wanted_criteria: list[str] = []
        if lease_intent:
            for name in ("agent_identity", "role", "contribution", "expected_result"):
                if not str(lease_fields[name]).strip():
                    return {
                        "ok": False,
                        "error": "invalid_args",
                        "message": f"{name} is required for a lease request",
                    }
            duration, dur_err = strict_int(duration_minutes, "duration_minutes", min_value=1)
            if dur_err:
                return dur_err
            assert duration is not None
            wanted_criteria = [str(c).strip() for c in (criterion_ids or []) if str(c).strip()]
            if not wanted_criteria:
                return {
                    "ok": False,
                    "error": "invalid_args",
                    "message": "criterion_ids must reference at least one done criterion",
                }

        explicit_target = bool(mission_id)
        target_id = str(mission_id).strip() if mission_id else None
        if target_id:
            id_ok, id_msg = validate_mission_id(target_id)
            if not id_ok:
                return {"ok": False, "error": "invalid_args", "message": id_msg}
        pointer = self.mission.load_active_pointer()
        pointer_id = (
            str(pointer["mission_id"])
            if pointer.get("status") == "active" and pointer.get("mission_id")
            else None
        )
        if target_id is None:
            target_id = pointer_id
        meta = self.mission.load_mission_meta(target_id) if target_id else None
        if target_id and meta is None:
            return {
                "ok": False,
                "error": "invalid_args",
                "message": f"mission not found: {target_id}",
            }

        findings: list[dict[str, Any]] = []
        owner_decision: dict[str, Any] | None = None
        hai_blocked = False
        version: int | None = None
        contract: dict[str, Any] = {}
        lease_state: dict[str, Any] = {}

        if target_id is None:
            hai_authorization: dict[str, Any] = {
                "status": "ready",
                "mission_id": None,
                "mission_state": "none",
                "contract_version": None,
                "lease_intent": "not_requested",
                "owner_gate": {"required": False},
                "findings": [],
                "note": "the mission slot is free; opening a mission needs no owner gate",
            }
        else:
            status = str(meta.get("status"))
            contract = self.mission.current_contract(target_id) or {}
            current_version = int(meta.get("current_version", 0))
            lease_state = self.mission.mission_lease_state(target_id)
            if status != "active":
                hai_blocked = True
                findings.append(
                    finding(
                        "mission_not_active",
                        BLOCKER,
                        f"mission {target_id} is {status}, not active",
                        remedy=(
                            "open a new mission for the intended work: "
                            "hai_open_mission(objective=..., artifact=..., done_criteria=[...], "
                            "constraints={...}, owner=...)"
                        ),
                    )
                )
            else:
                if pointer_id != target_id:
                    hai_blocked = True
                    findings.append(
                        finding(
                            "mission_not_the_active_mission",
                            BLOCKER,
                            f"mission {target_id} is not the mission in the slot ({pointer_id})",
                            remedy="close or supersede the mission in the slot first",
                        )
                    )
                version = current_version
                if contract_version is not None:
                    wanted, ver_err = strict_int(contract_version, "contract_version", min_value=1)
                    if ver_err:
                        return ver_err
                    if wanted != current_version:
                        hai_blocked = True
                        findings.append(
                            finding(
                                "contract_version_mismatch",
                                BLOCKER,
                                (
                                    f"contract version {wanted} is stale; the mission is at "
                                    f"version {current_version}"
                                ),
                                remedy=(
                                    f"work against contract version {current_version}; a "
                                    "recontract is owner-gated"
                                ),
                            )
                        )
                if lease_intent:
                    valid_ids = {str(c.get("id")) for c in contract.get("done_criteria", [])}
                    unknown = [cid for cid in wanted_criteria if cid not in valid_ids]
                    if unknown:
                        hai_blocked = True
                        findings.append(
                            finding(
                                "criterion_not_in_contract",
                                BLOCKER,
                                "criterion ids not part of the contract: " + ", ".join(unknown),
                                remedy="pick a done criterion of the current contract",
                                criterion_ids=unknown,
                            )
                        )
                    allowed_caps = {
                        str(c) for c in contract.get("constraints", {}).get("capabilities", [])
                    }
                    wanted_caps = {str(c).strip() for c in (capabilities or []) if str(c).strip()}
                    if wanted_caps and not wanted_caps.issubset(allowed_caps):
                        hai_blocked = True
                        missing_caps = sorted(wanted_caps - allowed_caps)
                        owner_decision = {
                            "gate": self.cfg.owner_gate,
                            "action": "recontract",
                            "question": (
                                "May the mission contract be recontracted so the worker gets "
                                + ", ".join(missing_caps)
                                + "?"
                            ),
                            "effect": (
                                "a new contract version is created and every existing lease "
                                "is revoked"
                            ),
                            "call": {
                                "tool": "hai_recontract",
                                "arguments": {
                                    "mission_id": target_id,
                                    "contract_version": current_version,
                                    "reason": "<why the capability is needed>",
                                    "changes": {
                                        "constraints": {"capabilities": sorted(wanted_caps)}
                                    },
                                },
                                "note": (
                                    "the owner code from the owner channel is passed as owner_code"
                                ),
                            },
                        }
                        findings.append(
                            finding(
                                "capabilities_exceed_contract",
                                BLOCKER,
                                "requested capabilities exceed the contract: "
                                + ", ".join(missing_caps),
                                remedy="the owner decides whether the contract is recontracted",
                                owner_decision_required=True,
                                capabilities=missing_caps,
                            )
                        )
                    max_parallel = int(
                        contract.get("constraints", {}).get("max_parallel_sessions", 1)
                    )
                    in_use = len(lease_state.get("valid_leases", []))
                    if in_use >= max_parallel:
                        hai_blocked = True
                        findings.append(
                            finding(
                                "parallel_session_denied",
                                BLOCKER,
                                (
                                    f"max_parallel_sessions={max_parallel} is already reached "
                                    f"({in_use} valid lease(s))"
                                ),
                                remedy=(
                                    "let the running lease finish, or let the owner approve a "
                                    "recontract that raises max_parallel_sessions"
                                ),
                            )
                        )
                    project_id = contract.get("constraints", {}).get("project_id")
                    if project_id:
                        if not device_id:
                            hai_blocked = True
                            findings.append(
                                finding(
                                    "device_id_required",
                                    BLOCKER,
                                    "the contract has a project_id, so the worker needs a device_id",
                                    remedy="pass the device_id of the machine that runs the worker",
                                )
                            )
                        elif (
                            ProjectStore(self.cfg.hai_home).get_mount_path(
                                str(project_id), str(device_id)
                            )
                            is None
                        ):
                            hai_blocked = True
                            owner_decision = {
                                "gate": "owner_ack",
                                "action": "bind_project",
                                "question": (
                                    f"May device {device_id} be bound to project {project_id}?"
                                ),
                                "effect": (
                                    "the worker can resolve the project paths of the mission "
                                    "on this device"
                                ),
                                "call": {
                                    "tool": "hai_bind_project",
                                    "arguments": {
                                        "project_id": str(project_id),
                                        "device_id": str(device_id),
                                        "local_path": "<local path of the project on this device>",
                                        "owner_ack": True,
                                        "reason": "<why the mount is needed>",
                                    },
                                    "note": "hai_bind_project requires owner_ack=true plus a reason",
                                },
                            }
                            findings.append(
                                finding(
                                    "device_mount_required",
                                    BLOCKER,
                                    f"no mount for device {device_id!r} and project {project_id!r}",
                                    remedy="the owner binds the device mount",
                                    owner_decision_required=True,
                                )
                            )
                if (
                    not explicit_target
                    and not lease_intent
                    and lease_state.get("lease_state") == "frozen"
                ):
                    # Nobody named a target and nobody asked for a lease: the orchestrator
                    # wants to start the owner-prioritized work. The slot is held by a
                    # frozen mission, so exactly one owner decision is needed.
                    hai_blocked = True
                    owner_decision = {
                        "gate": self.cfg.owner_gate,
                        "action": "abandon_mission",
                        "question": (
                            f"May the frozen mission {target_id} be abandoned so the "
                            "owner-prioritized work can start?"
                        ),
                        "effect": (
                            "the frozen mission is closed as abandoned and the new mission "
                            "is opened in the same call"
                        ),
                        "call": {
                            "tool": "hai_open_mission",
                            "arguments": {
                                "objective": "<the owner-prioritized objective>",
                                "artifact": "<artifact>",
                                "done_criteria": [
                                    {"id": "dc-1", "description": "<description>"}
                                ],
                                "constraints": {"project_path": "<project path>"},
                                "owner": "<owner>",
                                "supersede_orphan": True,
                                "supersede_reason": "<why the frozen mission is abandoned>",
                            },
                            "note": (
                                "the owner code from the owner channel is passed as owner_code; "
                                "HAI never abandons a mission on its own"
                            ),
                        },
                    }
                    findings.append(
                        finding(
                            "mission_slot_frozen",
                            BLOCKER,
                            (
                                f"the mission slot holds the frozen mission {target_id} (no "
                                "valid session lease); the owner-prioritized work cannot "
                                "start until the owner decides about it"
                            ),
                            remedy=(
                                "ask the owner once to abandon the frozen mission, or resume "
                                "it with hai_authorize_session"
                            ),
                            owner_decision_required=True,
                        )
                    )
            hai_authorization = {
                "status": "blocked" if hai_blocked else "ready",
                "mission_id": target_id,
                "mission_state": (
                    "live"
                    if lease_state.get("lease_state") == "live"
                    else ("frozen" if status == "active" else status)
                ),
                "contract_version": version,
                "lease_intent": "checked" if lease_intent else "not_requested",
                "lease": {
                    "state": lease_state.get("lease_state", "none"),
                    "valid_leases": lease_state.get("valid_leases", []),
                    "max_parallel_sessions": int(
                        contract.get("constraints", {}).get("max_parallel_sessions", 1)
                    ),
                },
                "owner_gate": {
                    "required": owner_decision is not None,
                    "mode": self.cfg.owner_gate,
                    "channel": self.cfg.owner_channel,
                },
                "findings": findings,
            }

        environment = environment_report(
            worker_command=worker_command,
            worktree_path=worktree_path,
            reference_paths=reference_paths,
            worker_flags=worker_flags,
        )
        readiness = decide_readiness(
            owner_decision=owner_decision,
            hai_blocked=hai_blocked,
            environment_blocked=environment["status"] == "blocked",
        )

        audited_id = (
            target_id
            if target_id and meta and str(meta.get("status")) != "active"
            else None
        )
        audit = self.mission.audit_mission_closure(audited_id)
        audit["scope"] = "mission" if audited_id else "last_switch"

        blockers = [
            item
            for item in list(hai_authorization.get("findings", []))
            + list(environment.get("findings", []))
            if item.get("severity") == BLOCKER
        ]
        next_action = self._preflight_next_action(
            readiness=readiness,
            environment=environment,
            hai_authorization=hai_authorization,
            owner_decision=owner_decision,
            mission_id=target_id,
            version=version,
            lease_intent=lease_intent,
            lease_call=(
                {
                    "mission_id": target_id,
                    "contract_version": version,
                    "agent_identity": agent_identity,
                    "role": role,
                    "contribution": contribution,
                    "expected_result": expected_result,
                    "duration_minutes": duration,
                    "criterion_ids": wanted_criteria,
                    "capabilities": (
                        [str(c).strip() for c in capabilities if str(c).strip()]
                        if capabilities
                        else None
                    ),
                    "device_id": device_id,
                    "harness_id": harness_id,
                }
                if lease_intent
                else None
            ),
        )
        return {
            "ok": True,
            "readiness": readiness,
            "checked_at": _utc_now(),
            "mission_id": target_id,
            "hai_authorization": hai_authorization,
            "worker_environment": environment,
            "audit": audit,
            "owner_decision": owner_decision,
            "blockers": blockers,
            "next_action": next_action,
        }

    def _preflight_next_action(
        self,
        *,
        readiness: str,
        environment: dict[str, Any],
        hai_authorization: dict[str, Any],
        owner_decision: dict[str, Any] | None,
        mission_id: str | None,
        version: int | None,
        lease_intent: bool,
        lease_call: dict[str, Any] | None,
    ) -> str:
        if readiness == "environment_blocked":
            blocked = [c for c in environment.get("checks", []) if c.get("status") == "blocked"]
            if blocked:
                first = blocked[0]
                detail = str(first.get("detail", ""))
                remedy = str(first.get("remedy", "") or "")
                return f"do not fan out yet: {detail}. {remedy}".strip()
        if readiness == "owner_decision_required" and owner_decision:
            call = owner_decision.get("call", {}) or {}
            arguments = ", ".join(
                f"{key}={value!r}" for key, value in (call.get("arguments") or {}).items()
            )
            return (
                f"ask the owner once: {owner_decision.get('question')} "
                f"then call {call.get('tool')}({arguments})"
            )
        if hai_authorization.get("status") == "blocked":
            blockers = [
                item
                for item in hai_authorization.get("findings", [])
                if item.get("severity") == BLOCKER
            ]
            if blockers:
                first = blockers[0]
                return str(first.get("remedy") or first.get("message"))
        if lease_intent and lease_call:
            arguments = ", ".join(
                f"{key}={value!r}"
                for key, value in lease_call.items()
                if value is not None
            )
            return (
                f"call hai_authorize_session({arguments}) and start the worker inside its "
                "sandbox - no owner decision required"
            )
        return (
            f"mission {mission_id} (contract v{version}) authorizes the work: call "
            "hai_authorize_session with the worker identity, role, contribution, expected "
            "result, duration and criterion ids, then start the worker - no owner decision "
            "required"
        )

