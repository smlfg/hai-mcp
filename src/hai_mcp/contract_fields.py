"""Canonical vocabularies for contract fields and closed argument values.

Single source of truth: the mission engine validates against these sets, and the
error-help layer (:mod:`hai_mcp.errhelp`) quotes them back to a caller that
guessed an argument wrong.
"""

from __future__ import annotations

# Contract fields a recontract diff may change.
RECONTRACT_MUTABLE_FIELDS = frozenset({"objective", "artifact", "done_criteria", "non_goals", "constraints"})

# Contract fields the engine owns; a recontract diff must not touch them.
RECONTRACT_SYSTEM_FIELDS = frozenset(
    {
        "mission_id",
        "contract_version",
        "contract_hash",
        "status",
        "created_at",
        "recontracted_at",
        "recontract_reason",
        "recontract_mode",
    }
)

# Recontract modes (see hai_recontract).
VALID_RECONTRACT_MODES = frozenset({"normal", "blocker", "break_glass"})

# Closure kinds for hai_close_mission.
VALID_CLOSURE_KINDS = frozenset({"completed", "abandoned"})

# Fields of one done-criteria object.
CRITERION_FIELDS = ("id", "description", "verifiable")

# Fields of the constraints map.
CONSTRAINT_FIELDS = (
    "allowed_paths",
    "capabilities",
    "device_id",
    "max_parallel_sessions",
    "owner",
    "project_id",
    "project_path",
    "time_limit_hours",
)
