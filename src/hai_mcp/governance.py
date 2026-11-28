"""Governance model — thresholds, enforcement boundary, evidence status.

Descriptive only: no I/O, no state, no model calls. This module answers the
three questions the tool surface alone cannot answer:

1. Which governance thresholds are in force, and are they empirically justified?
2. What does the server enforce when the agent never calls it? (Answer: nothing.)
3. What do the tests actually prove?

The model is published through ``hai_health`` -> ``governance`` and kept in sync
with ``docs/GOVERNANCE_MODEL.md`` by ``tests/test_governance_model.py``.

Every threshold states:
- ``enforced_by``: the tool and error code that refuses the violation
- ``basis``: ``design_heuristic`` (from practice, not measured) or ``safety_limit``
- ``evidence``: what justifies the number — today, for the governance
  heuristics, nothing measured
"""

from __future__ import annotations

from typing import Any

from hai_mcp.config import Config
from hai_mcp.mission import DEFAULT_MAX_PARALLEL_SESSIONS, MAX_LEASE_MINUTES

GOVERNANCE_MODE = "advisory_control_plane"

# The enforcement gap, stated once and machine-readable: HAI-MCP bounds the
# work that is reported to it, not the agent that does the work.
ENFORCED_WITHOUT_SERVER_CALLS = False

ENFORCEMENT_NOTE = (
    "HAI-MCP governs only work that is reported to it. It is not a sandbox: an agent that "
    "never calls the server, or that runs its own shell, is not bounded by HAI-MCP. Real "
    "enforcement needs a client-side tool policy, an OS/container sandbox around the agent, "
    "and repository-side gates (pre-commit, CI)."
)

#: Governance heuristics carry no measurement yet. Say so instead of implying one.
NO_EMPIRICAL_BASIS = "none — heuristic from practice, not measured"

BASIS_DESIGN_HEURISTIC = "design_heuristic"
BASIS_SAFETY_LIMIT = "safety_limit"


def thresholds(cfg: Config) -> list[dict[str, Any]]:
    """The governance thresholds that are in force for this configuration."""
    return [
        {
            "id": "one_active_mission",
            "value": 1,
            "unit": "mission",
            "enforced_by": "hai_open_mission -> active_mission_exists",
            "configurable": False,
            "escape_hatch": (
                "supersede_orphan=true + owner gate abandons an orphaned mission first"
            ),
            "basis": BASIS_DESIGN_HEURISTIC,
            "evidence": NO_EMPIRICAL_BASIS,
            "rationale": (
                "One owner, one commitment: a second open mission would split the human's "
                "attention across two contracts. The price is that work is serialised."
            ),
        },
        {
            "id": "max_active_lanes",
            "value": cfg.max_active_lanes,
            "unit": "lane",
            "enforced_by": "hai_set_focus -> max_active_lanes",
            "configurable": "Config.max_active_lanes (no environment variable)",
            "basis": BASIS_DESIGN_HEURISTIC,
            "evidence": NO_EMPIRICAL_BASIS,
            "rationale": (
                "The number of things the owner holds in focus at the same time. Everything "
                "else is parked instead of dropped."
            ),
        },
        {
            "id": "max_parallel_sessions",
            "value": DEFAULT_MAX_PARALLEL_SESSIONS,
            "unit": "session",
            "enforced_by": "hai_authorize_session -> parallel_session_denied",
            "configurable": "constraints.max_parallel_sessions in the contract (>= 1)",
            "basis": BASIS_DESIGN_HEURISTIC,
            "evidence": NO_EMPIRICAL_BASIS,
            "rationale": (
                "Writer capacity is a contract decision, not a server policy: a mission may "
                "declare more than one writer, but it has to say so explicitly."
            ),
        },
        {
            "id": "max_lease_minutes",
            "value": MAX_LEASE_MINUTES,
            "unit": "minute",
            "enforced_by": "hai_authorize_session clamps duration_minutes",
            "configurable": False,
            "basis": BASIS_SAFETY_LIMIT,
            "evidence": NO_EMPIRICAL_BASIS,
            "rationale": (
                "A lease is a time-bounded promise. Longer requests are clamped instead of "
                "refused, so an over-long lease still starts, only shorter."
            ),
        },
        {
            "id": "owner_code_ttl_seconds",
            "value": cfg.owner_code_ttl_seconds,
            "unit": "second",
            "enforced_by": "owner gate challenge expiry (nonce mode)",
            "configurable": "HAI_OWNER_CODE_TTL (minimum 30 s)",
            "basis": BASIS_SAFETY_LIMIT,
            "evidence": NO_EMPIRICAL_BASIS,
            "rationale": (
                "A one-time code must not stay usable for a later, unrelated change. The code "
                "is bound to one exact change and expires."
            ),
        },
        {
            "id": "owner_touchid_timeout_seconds",
            "value": cfg.owner_touchid_timeout_seconds,
            "unit": "second",
            "enforced_by": "owner gate Touch ID prompt timeout",
            "configurable": "HAI_OWNER_TOUCHID_TIMEOUT (5 s .. 180 s)",
            "basis": BASIS_SAFETY_LIMIT,
            "evidence": NO_EMPIRICAL_BASIS,
            "rationale": (
                "The biometric prompt waits for the owner and then fails closed. No timeout "
                "means a stalled gate; a long one means a gate that stays open unattended."
            ),
        },
        {
            "id": "distill_cardinality",
            "value": 1,
            "unit": "decision + next_step",
            "enforced_by": "hai_distill -> invalid_args",
            "configurable": False,
            "basis": BASIS_DESIGN_HEURISTIC,
            "evidence": NO_EMPIRICAL_BASIS,
            "rationale": (
                "One decision and one next step per intake; the rest is parked. A bundled "
                "multi-line plan is refused instead of being silently split."
            ),
        },
    ]


def overhead() -> dict[str, Any]:
    """What the governance loop costs per mission — the price of the gates."""
    return {
        "per_mission": [
            "hai_open_mission",
            "hai_authorize_session",
            "hai_proof or hai_close_mission",
        ],
        "per_step": ["hai_check_activity"],
        "per_owner_gated_action": (
            "one owner interaction (one-time code or Touch ID) plus one repeat call that "
            "applies the approved change"
        ),
        "note": (
            "The overhead is the price of the audit trail: every gated action leaves an event, "
            "and the owner sees the exact diff before approving it."
        ),
    }


def evidence() -> dict[str, Any]:
    """What the existing artifacts show — and what they do not."""
    return {
        "unit_and_contract_tests": {
            "artifact": "tests/ (pytest suite)",
            "shows": (
                "that the implemented contract, gates and boundaries behave as specified "
                "(implementation properties)"
            ),
            "does_not_show": (
                "that people work more productively with HAI, or that they keep more control"
            ),
        },
        "impact_eval_v1": {
            "artifact": "evals/hai_mcp_impact_v1 (hard-assertion cells, deterministic, no LLM)",
            "shows": (
                "regression guards for governance scenarios: out-of-scope parking, stale lease "
                "after recontract, false completion without evidence, ungranted sensitive "
                "capability, blocker that hides path drift, stop without an auto next mission"
            ),
            "does_not_show": "any human or model outcome; it replays scripted scenarios only",
        },
        "ab_harness_v0": {
            "artifact": "docs/eval/AB_HARNESS_CONTRACT.md (two fixtures, format-only scoring)",
            "shows": (
                "that a distilled proposal has the required shape and parks the rest"
            ),
            "does_not_show": (
                "a live A/B comparison: no provider integration, no LLM judge, no humans"
            ),
        },
    }


def not_established() -> list[str]:
    """Open questions that the current evidence cannot answer."""
    return [
        "that people are more productive with HAI than without it",
        "that people keep more control (fewer unnoticed drifts, fewer surprise completions)",
        "that any threshold in this model is optimal — none of them is measured",
        "that the governance overhead pays for itself",
    ]


def governance_model(cfg: Config) -> dict[str, Any]:
    """Return the machine-readable governance model for the running configuration."""
    return {
        "mode": GOVERNANCE_MODE,
        "enforced_without_server_calls": ENFORCED_WITHOUT_SERVER_CALLS,
        "enforcement_note": ENFORCEMENT_NOTE,
        "owner_gate_mode": cfg.owner_gate,
        "thresholds": thresholds(cfg),
        "overhead": overhead(),
        "evidence": evidence(),
        "not_established": not_established(),
    }
