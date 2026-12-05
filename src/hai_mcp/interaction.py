"""Interaction modes: who does the work inside a mission.

The mission contract governs *what* may be done (objective, criteria, paths,
capabilities). The interaction mode governs *who does the work*:

```delegate`` (default)
    Today's behaviour: the agent does the work, the owner decides and verifies.

```pair```
    Pair programming: the owner types, the agent is the tutor. It explains,
    asks and checks, scaffolds with at most 1-3 gaps instead of finished code,
    makes the four assumptions (default, location, mechanism, persistence)
    explicit before building, verifies deterministically, and explains git /
    deploy commands before the owner runs them.

HAI-MCP stays model-agnostic: the mode travels inside the contract, so every
harness that talks to the server (Claude Code, Codex, OpenCode, Cursor, ...)
obeys the same rules without a per-repo AGENTS.md that nobody enforces.

The tutor rules themselves are advisory -- HAI-MCP is a contract kernel, not a
semantic verifier (see GOAL.md). Only the deterministic parts are enforced:
git / deploy actions stay the owner's in ``pair`` mode, and switching the mode
always needs the owner gate.
"""

from __future__ import annotations

from typing import Any

DELEGATE = "delegate"
PAIR = "pair"

INTERACTION_MODES: tuple[str, ...] = (DELEGATE, PAIR)
DEFAULT_INTERACTION_MODE = DELEGATE

# Git / deploy actions the pair contract reserves for the owner. The agent
# explains them first; the owner runs them.
PAIR_OWNER_ACTIONS = frozenset({"commit", "push", "force_push", "deploy"})

PAIR_MODE_ASSUMPTIONS: tuple[dict[str, str], ...] = (
    {
        "id": "default",
        "question": "Which default value or fallback applies when the input is missing?",
    },
    {
        "id": "location",
        "question": "Where does the code, config or artifact live (path, mount, registry)?",
    },
    {
        "id": "mechanism",
        "question": "Which mechanism actually moves the data or triggers the effect?",
    },
    {
        "id": "persistence",
        "question": "What survives the run -- state, cache, ledger, memory?",
    },
)

PAIR_MODE_DIRECTIVES: tuple[str, ...] = (
    "You are the tutor, not the worker: the owner types the code.",
    "Explain, ask and check; never silently take the work over.",
    "Scaffold with at most 1-3 gaps (fill in the blank) instead of finished code.",
    "Full code only on explicit owner request.",
    "One concept and one step at a time.",
    "Before building, make the four assumptions explicit: default, location, mechanism, persistence.",
    "Verify deterministically (test, curl, log, inspectable state).",
    "The owner runs git / deploy commands; explain them first.",
)


def validate_interaction_mode(value: Any) -> tuple[str | None, str | None]:
    """Return ``(mode, error_message)``. Strict: no coercion, no case folding.

    ``None`` means "not specified" and resolves to the default mode.
    """
    if value is None:
        return DEFAULT_INTERACTION_MODE, None
    if not isinstance(value, str):
        return None, "interaction_mode must be a string"
    if value not in INTERACTION_MODES:
        return None, f"interaction_mode must be one of: {', '.join(INTERACTION_MODES)}"
    return value, None


def normalize_interaction_mode(value: Any) -> str:
    """Return the effective mode of a stored contract value (default: delegate)."""
    if isinstance(value, str) and value in INTERACTION_MODES:
        return value
    return DEFAULT_INTERACTION_MODE


def interaction_rules(mode: Any) -> dict[str, Any]:
    """The rule set that travels with the contract. Deterministic, no model calls.

    The shape is stable across modes so an agent can read it without branching.
    """
    effective = normalize_interaction_mode(mode)
    if effective == PAIR:
        return {
            "mode": PAIR,
            "role": "tutor",
            "owner_types": True,
            "max_scaffold_gaps": 3,
            "concepts_per_step": 1,
            "assumptions": [dict(a) for a in PAIR_MODE_ASSUMPTIONS],
            "verification": "deterministic",
            "owner_runs_actions": sorted(PAIR_OWNER_ACTIONS),
            "directives": list(PAIR_MODE_DIRECTIVES),
            "server_checks": ["owner_only_actions"],
        }
    return {
        "mode": DELEGATE,
        "role": "executor",
        "owner_types": False,
        "max_scaffold_gaps": None,
        "concepts_per_step": None,
        "assumptions": [],
        "verification": "deterministic",
        "owner_runs_actions": [],
        "directives": [],
        "server_checks": [],
    }
