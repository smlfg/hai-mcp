# Graph Report - hai-mcp  (2026-09-19)

## Corpus Check
- 65 files · ~44,150 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 814 nodes · 1929 edges · 46 communities (44 shown, 2 thin omitted)
- Extraction: 91% EXTRACTED · 9% INFERRED · 0% AMBIGUOUS · INFERRED: 164 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `65563de7`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- ControlPlane
- server.py
- MissionEngine
- mission.py
- owner_gate.py
- test_owner_nonce_gate.py
- test_central_core.py
- LearningBudget
- test_stdio_boundary_coercion.py
- eval_impact.py
- PLAN: hai-mcp Close-Reliability Fix
- active_suspension
- test_flow_tools.py
- Wireframe Packet: HAI-MCP Mission Contract Lifecycle
- score_arm
- test_control_plane.py
- HAI-MCP Build Handoff
- run_smoke
- test_learning_budget.py
- EVIDENCE — Writer-Lock-Slice P-20260809T122702 Verify
- PLAN — Writer-Lock Alignment
- TOOL_CONTRACT — HAI-MCP v0.1
- OWNER GATE — the owner is a separate principal
- KORREKTUR-Slice: Fail-closed Härtung (unabhängiger Review FAIL)
- Build-Plan: Fail-closed Input-Härtung (Slice 1)
- EVIDENCE: active_mission Pointer Lifecycle (S1)
- GOAL — HAI-MCP
- EVIDENCE — Mission M-20260809T142626-c9e28f53
- EVIDENCE: Pointer Fix S2/S3 (2026-08-18)
- EVIDENCE — Writer-Lock Align (single_writer_non_consumptive)
- HAI-MCP
- EVIDENCE — MCP Align Attempt (Cursor CallMcpTool Not connected)
- PLAN_VALIDATION_REPORT
- PLAN_VALIDATION_REPORT
- A/B Harness Contract — v0
- PROJECT_STATE — hai-mcp
- test_stdio_owner_ack_integer_fails_closed
- test_stdio_default_gate_needs_the_owners_code
- AGENTS.md — HAI-MCP
- KORREKTUR-Slice für Composer: 2 Rest-Lücken der Flow-Tools
- NEXT_STEP — hai-mcp
- PLAN_VALIDATION_REPORT — Lane-Drop-Slice
- INTENT — hai-mcp
- isolated_hai_home
- client-snippets/README.md
- hai-mcp

## God Nodes (most connected - your core abstractions)
1. `ControlPlane` - 166 edges
2. `MissionEngine` - 50 edges
3. `_open()` - 47 edges
4. `assert_under()` - 35 edges
5. `Config` - 33 edges
6. `write_json()` - 29 edges
7. `get_control_plane()` - 28 edges
8. `_json()` - 26 edges
9. `LearningBudget` - 24 edges
10. `read_json()` - 23 edges

## Surprising Connections (you probably didn't know these)
- `test_health_kernel_fields()` --uses--> `ControlPlane`  [INFERRED]
  tests/test_central_core.py → src/hai_mcp/state.py
- `test_park_does_not_steal_lane()` --uses--> `ControlPlane`  [INFERRED]
  tests/test_control_plane.py → src/hai_mcp/state.py
- `test_distill_enforces_single_decision_and_parks_rest()` --uses--> `ControlPlane`  [INFERRED]
  tests/test_flow_tools.py → src/hai_mcp/state.py
- `test_distill_rejects_missing_or_bundled_fields()` --uses--> `ControlPlane`  [INFERRED]
  tests/test_flow_tools.py → src/hai_mcp/state.py
- `test_distill_rejects_unknown_and_malformed_intake()` --uses--> `ControlPlane`  [INFERRED]
  tests/test_flow_tools.py → src/hai_mcp/state.py

## Import Cycles
- None detected.

## Communities (46 total, 2 thin omitted)

### Community 0 - "ControlPlane"
Cohesion: 0.09
Nodes (64): ControlPlane, Path, _open(), plane(), project(), fixture, parametrize, Path (+56 more)

### Community 1 - "server.py"
Cohesion: 0.07
Nodes (62): http_bind_allowed(), http_token_from_env(), Any, Fail-closed bind policy: non-loopback hosts require a non-empty bearer token., wrap_with_bearer_token(), get_control_plane(), hai_accept_next_step(), hai_authorize_session() (+54 more)

### Community 2 - "MissionEngine"
Cohesion: 0.11
Nodes (22): validate_mission_id(), mission_state_lock(), Path, Serialize mission mutations (Unix/macOS). Reentrant within the same process., _canonical_json(), contract_hash(), MissionEngine, _new_id() (+14 more)

### Community 3 - "mission.py"
Cohesion: 0.09
Nodes (27): _invalid(), Any, Fail-closed validation for MCP JSON boundary values (no silent coercion)., strict_constraint_max_parallel(), strict_int(), strict_optional_time_limit_hours(), Config, ensure_hai_home() (+19 more)

### Community 4 - "owner_gate.py"
Cohesion: 0.07
Nodes (36): Exception, IdentifierError, ValueError, Raised when a syntactically invalid identifier reaches an internal store path.…, Return (ok, error_message). Strict: no coercion, no whitespace trimming.…, Return the id if valid, else raise a structured IdentifierError. Used by…, require_generated_id(), require_intake_id() (+28 more)

### Community 5 - "test_owner_nonce_gate.py"
Cohesion: 0.16
Nodes (32): HAI control-plane MCP server (model-agnostic)., _open(), _owner_relays(), plane(), project(), _propose(), Any, fixture (+24 more)

### Community 6 - "test_central_core.py"
Cohesion: 0.13
Nodes (27): ProjectStore, Any, Path, Logical project registry with per-device mount paths under…, Validate and persist a device mount. Returns (mount_record, error_dict)., _utc_now(), macbook_root(), _open_project_id() (+19 more)

### Community 7 - "LearningBudget"
Cohesion: 0.16
Nodes (11): BudgetSnapshot, LearningBudget, LearningStateError, Any, Path, ValueError, The persisted learning ledger cannot be trusted., Concurrent writer slots: floor + one per completed Learning Block, capped. An… (+3 more)

### Community 8 - "test_stdio_boundary_coercion.py"
Cohesion: 0.10
Nodes (29): _authorize(), _call(), _open_mission(), ClientSession, Path, Stdio integration tests: JSON boundary coercion must not bypass gates or limits., JSON break_glass_marker: 1 must not satisfy break-glass friction., JSON declares_blocker: 1 must not classify as blocker without literal true. (+21 more)

### Community 9 - "eval_impact.py"
Cohesion: 0.25
Nodes (20): main(), _authorize(), build_manifest(), cell_blocker_does_not_hide_path_drift(), cell_false_done_without_evidence(), cell_out_of_scope_park(), cell_stale_lease_after_recontract(), cell_stop_no_auto_next_mission() (+12 more)

### Community 10 - "PLAN: hai-mcp Close-Reliability Fix"
Cohesion: 0.09
Nodes (21): Beleg-Pfade (für `~/Projects/00_AKTUELL/EVIDENCE_*`), Boundaries, Bug A — Pointer-Wipe beim Close (server-side, definitiv, dokumentiert), Bug B — Cursor-Stdio-Transport "ready but Not connected" (client-side, transient), Geschätzter Aufwand, Goal (1 Satz), Non-Goal, PLAN: hai-mcp Close-Reliability Fix (+13 more)

### Community 11 - "active_suspension"
Cohesion: 0.23
Nodes (19): active_suspension(), LimitsSuspension, logbook_path(), _parse_utc(), Any, Path, Read the owner's append-only limit-suspension logbook. The owner can lift the…, The suspension in force, or None. Never raises. (+11 more)

### Community 12 - "test_flow_tools.py"
Cohesion: 0.16
Nodes (21): _criteria(), plane(), project(), fixture, MonkeyPatch, Path, test_additional_seven_tools_registered(), test_distill_enforces_single_decision_and_parks_rest() (+13 more)

### Community 13 - "Wireframe Packet: HAI-MCP Mission Contract Lifecycle"
Cohesion: 0.11
Nodes (17): 10. Implementation Handoff, 11. Parked Scope, 12. Owner Review Gate, 1. Owner Summary, 2. Assumptions, 3. Roles, 4. View Map, 5. State Map (+9 more)

### Community 14 - "score_arm"
Cohesion: 0.20
Nodes (15): ArmFn, Proposal, _contains_multiple_ideas(), Minimal provider-agnostic A/B scoring for the v0 distill contract., Use the v0 fixture convention: one idea per non-empty line., Score one proposal against the two frozen deterministic criteria., Run and compare two arms on the same fixture case., run_pair() (+7 more)

### Community 15 - "test_control_plane.py"
Cohesion: 0.21
Nodes (16): plane(), project(), fixture, parametrize, Path, test_accept_next_step_requires_literal_owner_ack_true(), test_checkpoint_and_recover(), test_get_next_step_and_artifacts() (+8 more)

### Community 16 - "HAI-MCP Build Handoff"
Cohesion: 0.14
Nodes (13): Confirmed core defects before the next slice, HAI-MCP Build Handoff, Non-negotiable boundaries, Remaining build plan, Requirement sources, Slice 1 — Harden and close the core seven, Slice 2 — Implement the additional seven, Slice 3 — Cursor MCP discovery and stdio proof (+5 more)

### Community 17 - "run_smoke"
Cohesion: 0.27
Nodes (12): _call(), main(), Any, ClientSession, Path, run_smoke(), _same_resolved_path(), write_artifact() (+4 more)

### Community 18 - "test_learning_budget.py"
Cohesion: 0.39
Nodes (11): _budget(), Path, Learning budget: writer capacity derived from durable learning, never raising…, test_abandon_requires_owner_ack_and_mints_nothing(), test_active_suspension_lifts_capacity_to_cap(), test_capacity_survives_a_destroyed_ledger(), test_capacity_without_learning_is_the_floor(), test_complete_enforces_server_time_and_mints_credits() (+3 more)

### Community 19 - "EVIDENCE — Writer-Lock-Slice P-20260809T122702 Verify"
Cohesion: 0.18
Nodes (10): 1. writer_lock, 2. resume_recontract, 3. day_stop_scope, 4. verification, EVIDENCE — Writer-Lock-Slice P-20260809T122702 Verify, Genau ein Next Step (nach diesem Fehlbefund), live_mode (Mission-Kriterium), Park / Prozess (+2 more)

### Community 20 - "PLAN — Writer-Lock Alignment"
Cohesion: 0.18
Nodes (10): Definition of done for the build lane, Non-goals, Ordered implementation plan, Plan identity, PLAN — Writer-Lock Alignment, Problem and canonical behavior, Risks and owner gates, Scope and permitted build files (+2 more)

### Community 21 - "TOOL_CONTRACT — HAI-MCP v0.1"
Cohesion: 0.20
Nodes (9): Artifact names (Run Contract), Errors, Gate matrix, Non-goals, Owner gate, Paths, Session / close device fields, TOOL_CONTRACT — HAI-MCP v0.1 (+1 more)

### Community 22 - "OWNER GATE — the owner is a separate principal"
Cohesion: 0.22
Nodes (8): Configuration, Legacy mode `ack_legacy`, Mechanism (mode `nonce`, the default), Owner channels, OWNER GATE — the owner is a separate principal, Result shapes, What this gate measures (and why that matters), Why

### Community 23 - "KORREKTUR-Slice: Fail-closed Härtung (unabhängiger Review FAIL)"
Cohesion: 0.22
Nodes (8): Bewiesene Lücken (Gegenproben des Reviewers), Gap 1 — IDs nicht fail-closed, Gap 2 — Root-/Pfadhärtung unvollständig, Gap 3 — Recontract Owner-Gate falsch (Whitelist + immutable mission_id sind schon PASS), Gap 4 — ohne Projekt-Root permissiv, KORREKTUR-Slice: Fail-closed Härtung (unabhängiger Review FAIL), Verifikation (Orchestrator prüft unabhängig nach), Vorgehen (TDD, echte Assertions)

### Community 24 - "Build-Plan: Fail-closed Input-Härtung (Slice 1)"
Cohesion: 0.22
Nodes (8): Akzeptanzkriterien, Ausgangslage, Betroffene Module, Build-Plan: Fail-closed Input-Härtung (Slice 1), Reihenfolge (ein WIP-Slice), Rote Tests zuerst (nur tmp_path-HAI_HOME; kein erfolgreicher Out-of-Root-Zugriff wird gezeigt, nur Ablehnung + unveränderter Zustand), Sichere Defaults, Verifikation

### Community 25 - "EVIDENCE: active_mission Pointer Lifecycle (S1)"
Cohesion: 0.22
Nodes (8): Call-Sites `save_active_pointer` in `mission.py`, Diff-Spec für S3 (noch NICHT implementiert), EVIDENCE: active_mission Pointer Lifecycle (S1), Gate-Hinweis, Genau ein Next Step, Hypotheses (debug session 25fb13), Lifecycle (beobachtet), Runtime Repro (isolated `HAI_HOME`)

### Community 26 - "GOAL — HAI-MCP"
Cohesion: 0.25
Nodes (7): Acceptance, Compatibility, GOAL — HAI-MCP, In scope, Out of scope (explicit), Thesis (this slice), Transport (fail-closed)

### Community 27 - "EVIDENCE — Mission M-20260809T142626-c9e28f53"
Cohesion: 0.25
Nodes (7): artifacts_present, EVIDENCE — Mission M-20260809T142626-c9e28f53, focus_true, next_step_exists, single_step, status_flag, Zusatz

### Community 28 - "EVIDENCE: Pointer Fix S2/S3 (2026-08-18)"
Cohesion: 0.25
Nodes (7): After (this slice), Before (S1), Code, Debug log (post-fix), EVIDENCE: Pointer Fix S2/S3 (2026-08-18), Genau ein Next Step, Tests

### Community 29 - "EVIDENCE — Writer-Lock Align (single_writer_non_consumptive)"
Cohesion: 0.25
Nodes (7): EVIDENCE — Writer-Lock Align (single_writer_non_consumptive), Genau ein Next Step, Kommandos (temp HAI_HOME, live ~/.hai unberührt), Nicht angefasst (Non-Goals eingehalten), Test-Matrix (aus Plan) — Ergebnisse, Was geändert wurde, Zusätzlich in diesem Lauf

### Community 30 - "HAI-MCP"
Cohesion: 0.25
Nodes (7): HAI-MCP, Install / run, Legacy, Owner gate, State, Tests, Tools (v0.1 — 23 tools, one state engine)

### Community 31 - "EVIDENCE — MCP Align Attempt (Cursor CallMcpTool Not connected)"
Cohesion: 0.29
Nodes (6): Attempted reload, EVIDENCE — MCP Align Attempt (Cursor CallMcpTool Not connected), Exactly one next step, Verdict, What this does **not** prove, Workspace ControlPlane probe (same code as mcp.json `uv run … hai-mcp`)

### Community 32 - "PLAN_VALIDATION_REPORT"
Cohesion: 0.29
Nodes (6): Attempt, Build Release, Checked Plan, Findings, PLAN_VALIDATION_REPORT, Verdict

### Community 33 - "PLAN_VALIDATION_REPORT"
Cohesion: 0.29
Nodes (6): Attempt, Build Release, Checked Plan, Findings, PLAN_VALIDATION_REPORT, Verdict

### Community 34 - "A/B Harness Contract — v0"
Cohesion: 0.33
Nodes (5): A/B Harness Contract — v0, Arme, Deterministische Bewertung, Input und Fixtures, Zweck

### Community 35 - "PROJECT_STATE — hai-mcp"
Cohesion: 0.33
Nodes (5): Geparkte Fäden (Auswahlstand dieses Tages), Laufzustand (hai_status, 2026-08-09), PROJECT_STATE — hai-mcp, Repo, Server

### Community 36 - "test_stdio_owner_ack_integer_fails_closed"
Cohesion: 0.33
Nodes (5): _call(), ClientSession, Path, FastMCP bool params coerce JSON 1 -> True; Any preserves int for fail-closed…, test_stdio_owner_ack_integer_fails_closed()

### Community 37 - "test_stdio_default_gate_needs_the_owners_code"
Cohesion: 0.33
Nodes (5): _call(), ClientSession, Path, Over real stdio, with the DEFAULT configuration: owner_ack=true is not a gate…, test_stdio_default_gate_needs_the_owners_code()

### Community 38 - "AGENTS.md — HAI-MCP"
Cohesion: 0.40
Nodes (4): AGENTS.md — HAI-MCP, Layout, Read first, Rules

### Community 39 - "KORREKTUR-Slice für Composer: 2 Rest-Lücken der Flow-Tools"
Cohesion: 0.40
Nodes (4): Gap 1 — neue Store-Verzeichnisse nicht confined (Sicherheit), Gap 2 — stop_day() Lease-Revocation nicht atomar (Korrektheit), KORREKTUR-Slice für Composer: 2 Rest-Lücken der Flow-Tools, Verifikation

### Community 40 - "NEXT_STEP — hai-mcp"
Cohesion: 0.40
Nodes (4): Abbruch wenn, Der eine Schritt, Fertig wenn, NEXT_STEP — hai-mcp

### Community 41 - "PLAN_VALIDATION_REPORT — Lane-Drop-Slice"
Cohesion: 0.40
Nodes (4): Gesamtbegründung, PLAN_VALIDATION_REPORT — Lane-Drop-Slice, Prüfpunkte (Zyklus 2), Verdict: ACCEPT — mit Auflagen

### Community 42 - "INTENT — hai-mcp"
Cohesion: 0.50
Nodes (3): INTENT — hai-mcp, Was ausdrücklich nicht dazugehört, Wofür hai-mcp da ist

### Community 43 - "isolated_hai_home"
Cohesion: 0.50
Nodes (3): isolated_hai_home(), fixture, Every test (and every subprocess inheriting os.environ) gets isolated HAI_HOME…

## Knowledge Gaps
- **165 isolated node(s):** `hai-mcp`, `Read first`, `Rules`, `Layout`, `Thesis (this slice)` (+160 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **2 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `ControlPlane` connect `ControlPlane` to `server.py`, `MissionEngine`, `mission.py`, `test_owner_nonce_gate.py`, `test_central_core.py`, `eval_impact.py`, `test_flow_tools.py`, `test_control_plane.py`?**
  _High betweenness centrality (0.175) - this node is a cross-community bridge._
- **Why does `Config` connect `mission.py` to `ControlPlane`, `server.py`, `MissionEngine`, `owner_gate.py`, `test_owner_nonce_gate.py`, `test_central_core.py`, `LearningBudget`, `eval_impact.py`, `test_flow_tools.py`, `test_control_plane.py`, `test_learning_budget.py`?**
  _High betweenness centrality (0.069) - this node is a cross-community bridge._
- **Why does `MissionEngine` connect `MissionEngine` to `ControlPlane`, `mission.py`, `owner_gate.py`, `test_central_core.py`?**
  _High betweenness centrality (0.049) - this node is a cross-community bridge._
- **Are the 122 inferred relationships involving `ControlPlane` (e.g. with `_authorize()` and `cell_blocker_does_not_hide_path_drift()`) actually correct?**
  _`ControlPlane` has 122 INFERRED edges - model-reasoned connections that need verification._
- **Are the 7 inferred relationships involving `MissionEngine` (e.g. with `Config` and `IdentifierError`) actually correct?**
  _`MissionEngine` has 7 INFERRED edges - model-reasoned connections that need verification._
- **What connects `hai-mcp`, `Read first`, `Rules` to the rest of the system?**
  _165 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `ControlPlane` be split into smaller, more focused modules?**
  _Cohesion score 0.09194053208137715 - nodes in this community are weakly interconnected._