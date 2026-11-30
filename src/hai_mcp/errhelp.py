"""Actionable validation errors: a valid example call plus the valid field lists.

A wrong parameter used to answer with a bare "unknown field" or "must be one of",
so the caller guessed for minutes. Every failed tool call now carries:

* ``example_call`` — a valid invocation of the same tool. Placeholders are filled
  from the actual call, but only when the value itself is valid (a malformed
  mission id is never copied into the example).
* ``valid_fields`` — the allowed field names per map-shaped argument.
* ``valid_values`` — the allowed values per closed-vocabulary argument, including
  the criterion ids of the current mission when the engine knows them.

The vocabulary is static data plus what the engine already loaded; the server
still never calls a model.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from hai_mcp.contract_fields import (
    CONSTRAINT_FIELDS,
    CRITERION_FIELDS,
    RECONTRACT_MUTABLE_FIELDS,
    VALID_CLOSURE_KINDS,
    VALID_RECONTRACT_MODES,
)
from hai_mcp.ids import validate_intake_id, validate_mission_id, validate_session_id
from hai_mcp.projects import validate_ident

# Arguments that must stay integers; a placeholder for them is rendered unquoted.
_INT_PARAMS = frozenset(
    {"contract_version", "duration_minutes", "max_chars", "max_parallel_sessions", "time_limit_hours"}
)

# Identifiers that are only copied into an example when they are well formed.
_ID_VALIDATORS = {
    "mission_id": validate_mission_id,
    "session_id": validate_session_id,
    "origin_session_id": validate_session_id,
    "intake_id": validate_intake_id,
}

# Valid example call plus the closed vocabularies per tool. "<name>" marks a
# placeholder that is filled from the actual call when that value is valid.
TOOL_SPECS: dict[str, dict[str, Any]] = {
    "hai_health": {"example": {}},
    "hai_status": {"example": {}},
    "hai_get_next_step": {"example": {"project_path": "/path/to/project"}},
    "hai_read_artifacts": {"example": {"project_path": "/path/to/project", "max_chars": 4000}},
    "hai_park": {"example": {"text": "thought to park", "tags": ["note"]}},
    "hai_set_focus": {
        "example": {"focus_id": "lane-1", "project_path": "/path/to/project", "label": "Lane 1"}
    },
    "hai_propose_next_step": {
        "example": {"project_path": "/path/to/project", "content": "next step text"}
    },
    "hai_accept_next_step": {
        "example": {"project_path": "/path/to/project", "content": "next step text"}
    },
    "hai_checkpoint": {
        "example": {"note": "before risky change", "project_path": "/path/to/project"}
    },
    "hai_recover": {"example": {}},
    "hai_open_mission": {
        "example": {
            "objective": "bounded objective",
            "artifact": "expected artifact",
            "done_criteria": [{"id": "dc-1", "description": "verifiable criterion"}],
            "owner": "samuel",
            "constraints": {
                "allowed_paths": ["src"],
                "capabilities": ["read", "write"],
                "max_parallel_sessions": 1,
            },
        },
        "valid_fields": {
            "done_criteria[]": list(CRITERION_FIELDS),
            "constraints": list(CONSTRAINT_FIELDS),
        },
    },
    "hai_mission_start": {
        "example": {
            "problem": "bounded objective",
            "artifact": "expected artifact",
            "done_criteria": [{"id": "dc-1", "description": "verifiable criterion"}],
            "owner": "samuel",
            "time_limit_hours": 8,
        },
        "valid_fields": {
            "done_criteria[]": list(CRITERION_FIELDS),
            "constraints": list(CONSTRAINT_FIELDS),
        },
    },
    "hai_authorize_session": {
        "example": {
            "mission_id": "<mission_id>",
            "contract_version": "<contract_version>",
            "agent_identity": "codex-1",
            "role": "worker",
            "contribution": "implement the agreed slice",
            "expected_result": "slice implemented and verified",
            "duration_minutes": 30,
            "criterion_ids": ["<criterion_id>"],
        },
    },
    "hai_get_contract": {"example": {"session_id": "<session_id>"}},
    "hai_check_activity": {
        "example": {
            "session_id": "<session_id>",
            "activity_step": "edit src/module.py",
            "criterion_id": "<criterion_id>",
            "affected_paths": ["src/module.py"],
        },
    },
    "hai_drift_check": {
        "example": {
            "session_id": "<session_id>",
            "activity_step": "edit src/module.py",
            "criterion_id": "<criterion_id>",
        },
    },
    "hai_park_item": {
        "example": {
            "idea": "idea to park",
            "origin_session_id": "<session_id>",
            "trigger_event": "what triggered it",
            "mission_id": "<mission_id>",
            "rationale": "why it is parked",
        },
    },
    "hai_recontract": {
        "example": {
            "mission_id": "<mission_id>",
            "contract_version": "<contract_version>",
            "reason": "scope changed",
            "changes": {"objective": "new bounded objective"},
            "mode": "normal",
        },
        "valid_fields": {
            "changes": sorted(RECONTRACT_MUTABLE_FIELDS),
            "constraints": list(CONSTRAINT_FIELDS),
        },
        "valid_values": {"mode": sorted(VALID_RECONTRACT_MODES)},
    },
    "hai_close_mission": {
        "example": {
            "mission_id": "<mission_id>",
            "contract_version": "<contract_version>",
            "closure": "completed",
            "outcome_summary": "what was delivered",
            "evidence": {"dc-1": {"path": "docs/report.md"}},
        },
        "valid_values": {"closure": sorted(VALID_CLOSURE_KINDS)},
    },
    "hai_proof": {
        "example": {
            "mission_id": "<mission_id>",
            "contract_version": "<contract_version>",
            "evidence": {"dc-1": {"path": "docs/report.md"}},
            "outcome_summary": "what was delivered",
        },
    },
    "hai_bind_project": {
        "example": {
            "project_id": "my-project",
            "device_id": "macbook",
            "local_path": "/path/to/project",
            "owner_ack": True,
            "reason": "bind device mount",
        },
        "valid_values": {"owner_ack": ["true"]},
    },
    "hai_intake": {"example": {"raw": "raw thought to capture"}},
    "hai_distill": {
        "example": {
            "intake_id": "<intake_id>",
            "decision": "exactly one decision",
            "next_step": "exactly one next step",
        }
    },
    "hai_stop": {
        "example": {
            "day": "2026-11-16",
            "loop_closed": True,
            "clearer": "what became clearer",
            "agency_gained": "what agency was gained",
        },
        "valid_values": {"loop_closed": ["true", "false"]},
    },
}


def _render(value: Any) -> str:
    """Render a value as it would appear in a JSON tool call."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return json.dumps(value, ensure_ascii=False)


def _is_placeholder(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("<") and value.endswith(">")


def _resolve(name: str, call: Mapping[str, Any], valid_values: Mapping[str, Any]) -> Any:
    """Return the value to use for a placeholder, or None when it stays a placeholder."""
    if name == "criterion_ids":
        # Only the mission knows which criterion ids exist; never echo a guessed one.
        ids = [str(i) for i in (valid_values.get("criterion_ids") or [])]
        return [ids[0]] if ids else None
    if name == "criterion_id":
        ids = [str(i) for i in (valid_values.get("criterion_ids") or [])]
        return ids[0] if ids else None
    value = call.get(name)
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    validator = _ID_VALIDATORS.get(name)
    if validator is not None:
        ok, _ = validator(value)
        return value if ok else None
    if name in ("project_id", "device_id"):
        ok, _ = validate_ident(str(value), name)
        return value if ok else None
    if isinstance(value, (str, int, float, bool, list, dict)):
        return value
    return None


def _render_param(
    name: str,
    template: Any,
    call: Mapping[str, Any],
    valid_values: Mapping[str, Any],
) -> str:
    if name in ("criterion_id", "criterion_ids"):
        # The mission owns the criterion vocabulary; never echo a guessed id.
        value = _resolve(name, call, valid_values)
        return _render(value) if value is not None else _render(template)
    if not _is_placeholder(template):
        return _render(template)
    value = _resolve(name, call, valid_values)
    if value is None:
        # Keep the placeholder readable; an integer placeholder stays unquoted.
        return template if name in _INT_PARAMS else _render(template)
    if name in _INT_PARAMS:
        if isinstance(value, bool) or not isinstance(value, int):
            return template
        return str(value)
    return _render(value)


def build_example(
    tool: str,
    call: Mapping[str, Any] | None = None,
    valid_values: Mapping[str, Any] | None = None,
) -> str:
    """Return a valid example call for `tool`, or "" when the tool has none."""
    spec = TOOL_SPECS.get(tool)
    if spec is None:
        return ""
    call = call or {}
    valid_values = valid_values or {}
    parts = [
        f"{name}={_render_param(name, template, call, valid_values)}"
        for name, template in spec.get("example", {}).items()
    ]
    return f"{tool}({', '.join(parts)})"


def _merge_vocabularies(
    reported: Any,
    static: Any,
) -> dict[str, list[str]]:
    """Merge engine-reported vocabularies over the static ones."""
    merged: dict[str, list[str]] = {}
    for source in (static or {}, reported or {}):
        if not isinstance(source, Mapping):
            continue
        for param, values in source.items():
            if isinstance(values, (list, tuple)):
                merged[str(param)] = [str(v) for v in values]
            elif values is not None:
                merged[str(param)] = [str(values)]
    return merged


def _hint(
    example: str,
    valid_fields: Mapping[str, list[str]],
    valid_values: Mapping[str, list[str]],
) -> str:
    parts: list[str] = []
    if example:
        parts.append(f"example: {example}")
    for param, fields in valid_fields.items():
        parts.append(f"valid fields ({param}): {', '.join(fields)}")
    for param, values in valid_values.items():
        parts.append(f"valid values ({param}): {', '.join(values)}")
    return " | ".join(parts)


def decorate(
    tool: str,
    result: Any,
    call: Mapping[str, Any] | None = None,
) -> Any:
    """Attach a valid example call and the valid field/value lists to a failure.

    Successful results are returned unchanged. The input dict is not mutated.
    """
    if not isinstance(result, dict) or result.get("ok") is not False:
        return result
    spec = TOOL_SPECS.get(tool)
    if spec is None:
        return result

    out = dict(result)
    valid_fields = _merge_vocabularies(out.get("valid_fields"), spec.get("valid_fields"))
    valid_values = _merge_vocabularies(out.get("valid_values"), spec.get("valid_values"))

    # Vocabularies the engine knows at runtime (criterion ids, capabilities of
    # the current mission) win over the static ones.
    for key, param in (("valid_criterion_ids", "criterion_ids"), ("valid_capabilities", "capabilities")):
        reported = out.get(key)
        if isinstance(reported, (list, tuple)):
            valid_values[param] = [str(v) for v in reported]

    example = build_example(tool, call, valid_values)
    if example:
        out["example_call"] = example
    if valid_fields:
        out["valid_fields"] = valid_fields
    if valid_values:
        out["valid_values"] = valid_values

    hint = _hint(example, valid_fields, valid_values)
    if hint:
        base = str(out.get("message") or "").strip()
        out["message"] = f"{base} | {hint}" if base else hint
    return out
