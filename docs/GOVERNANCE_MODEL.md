# GOVERNANCE_MODEL — what HAI-MCP enforces, and what it does not

This document answers the three questions raised in issue #38:

1. **Governance overhead** — why exactly one mission? Why 80 lines? Empirical or subjective?
2. **Enforcement gap** — what happens when the agent never calls HAI-MCP?
3. **Empirical validation** — what do the passing tests actually prove?

The machine-readable twin of this document lives in `src/hai_mcp/governance.py` and is
published by `hai_health` -> `governance`. `tests/test_governance_model.py` keeps both in
sync: it fails when a threshold changes in code and not in this file, and it checks that
every threshold listed here is really enforced by the server.

**Short answer:** HAI-MCP is an *advisory control plane*, not a sandbox. Its thresholds are
design heuristics taken from practice — none of them is measured. Its tests prove
implementation properties, not human outcomes.

---

## 1. Governance overhead — where the thresholds come from

### The thresholds that are in force

| id | value | enforced by | configurable | basis |
|---|---|---|---|---|
| `one_active_mission` | 1 | `hai_open_mission` -> `active_mission_exists` | no | design heuristic |
| `max_active_lanes` | 2 | `hai_set_focus` -> `max_active_lanes` | `Config.max_active_lanes` | design heuristic |
| `max_parallel_sessions` | 1 | `hai_authorize_session` -> `parallel_session_denied` | `constraints.max_parallel_sessions` | design heuristic |
| `max_lease_minutes` | 1440 | `hai_authorize_session` clamps `duration_minutes` | no | safety limit |
| `owner_code_ttl_seconds` | 600 | owner-gate challenge expiry | `HAI_OWNER_CODE_TTL` (min 30 s) | safety limit |
| `owner_touchid_timeout_seconds` | 60 | owner-gate Touch ID timeout | `HAI_OWNER_TOUCHID_TIMEOUT` (5–180 s) | safety limit |
| `distill_cardinality` | 1 decision + 1 next step | `hai_distill` -> `invalid_args` | no | design heuristic |

**Empirical or subjective?** Subjective — and now labelled as such in the code as well
(`basis` and `evidence` per threshold, `evidence: "none — heuristic from practice, not
measured"`). The numbers encode one person's working style: one commitment at a time,
few lanes in focus, one writer unless the contract says otherwise. They are *not* derived
from a study of human work, and no artifact in this repo can derive them.

Why each threshold exists, and what it costs:

- **One active mission.** One owner, one commitment. A second open mission would split the
  human's attention across two contracts; the price is that work is *serialised*. The
  escape hatch is explicit: `supersede_orphan=true` plus a reason, under the owner gate,
  abandons a mission whose lease has expired before a new one opens.
- **At most 2 ACTIVE lanes.** The number of things the owner holds in focus at the same
  time. Everything else is parked, not dropped (`hai_park`).
- **`max_parallel_sessions` (default 1).** Writer capacity is a *contract* decision, not a
  server policy: a mission may declare more than one writer, but it has to say so.
- **Lease cap (24 h).** A lease is a time-bounded promise. Longer requests are clamped
  rather than refused, so an over-long lease still starts — only shorter.
- **Owner-code TTL (10 min) and Touch ID timeout (60 s).** Safety limits, not preferences: a
  one-time code must not stay usable for a later, unrelated change, and the biometric
  prompt has to fail closed instead of waiting forever.
- **Distill cardinality (1 + 1).** One decision and one next step per intake; the rest is
  parked. A bundled multi-line plan is refused rather than silently split.

### What the overhead costs

Per mission: `hai_open_mission` -> `hai_authorize_session` -> `hai_check_activity` per
step -> `hai_proof` / `hai_close_mission`. Each owner-gated action (`hai_accept_next_step`,
`hai_recontract`, abandoning a mission) costs one owner interaction — a one-time code or a
Touch ID prompt — plus one repeat call that applies the approved change. That is the price
of the audit trail: every gated action leaves an event, and the owner approves the exact
diff, not an intention.

### About the "80 lines"

The step-size rule — a step should stay small enough that a human can verify it in one
glance, commonly quoted as roughly 80 changed lines — is **not implemented in this server**:

- the contract has no diff-size field (`objective`, `artifact`, `done_criteria`,
  `non_goals`, `constraints`),
- the server never measures a diff and never sees the patch an agent writes,
- nothing in `hai_check_activity` or `hai_proof` counts changed lines.

So the rule lives outside HAI-MCP: in the human's own workflow, in client-side tooling, or
in review practice. It is *not* empirically justified here either — it is the same kind of
heuristic as the numbers in the table above, and it is unenforced by construction. If it
should ever become a server-side gate, that is a contract change (a new constraint field, a
fail-closed check, a plan in `docs/plans/`) — not a documentation change.

---

## 2. Enforcement gap — what if the agent simply does not call HAI-MCP?

### The honest statement

HAI-MCP governs only work that is *reported to it*. It is **not** a sandbox. An agent that
never calls the server is not constrained by it, and neither is an agent that has its own
shell. The server refuses to *offer* tools such as "commit & push" or "rm -rf" — but an
agent with a bash tool does not need the server's permission to run them.

The machine-readable form of this statement is in `hai_health` -> `governance`:
`mode: "advisory_control_plane"`, `enforced_without_server_calls: false`.

### What *is* enforced, inside the server's own surface

- **Input typing.** Wrong types are refused, not coerced (`invalid_args`); the server stays
  reachable instead of silently mangling a value.
- **Path confinement.** All writes resolve under `HAI_HOME`, the project root, or the
  device mount; traversal, absolute paths and symlink escapes fail closed
  (`path_outside_root`).
- **Lease validity.** Contract version, expiry, and capability subset are checked before
  any activity is recorded (`contract_version_mismatch`, `lease_expired`,
  `parallel_session_denied`).
- **Owner gate.** In `nonce` mode the code is delivered out of band (`file`/`ntfy`) or
  the server itself shows the Touch ID prompt; the client never sees the code, and the code
  is bound to one exact change. `ack_legacy` is explicitly an honour system and
  `hai_health` says so (`owner_gate.mode = "ack_legacy"`).
- **Evidence.** A completion needs verified evidence per criterion (file existence +
  SHA-256). A claimed completion without evidence is refused and audited
  (`completion_rejected`).
- **Attention budget.** One active mission, lane cap, lease cap, cardinality rules.

### What is *not* enforced

- An agent that never calls the server — nothing at all.
- Shell commands the agent runs itself, writes outside HAI's roots, or network egress.
- A compromised owner channel, a relay that leaks the code, or `ack_legacy` mode.
- The honesty of the human who approves, and the truth of the objective a mission is
  opened with.

### What actually creates enforcement

HAI-MCP cannot close that gap alone. Enforcement comes from the layer *around* it:

1. **Client-side tool policy.** Deny-by-default allowlist in the MCP client (Claude Code
   permissions, Cursor rules): the agent physically cannot call a tool that is not allowed.
2. **OS or container sandbox.** Run the agent as a separate user, read-only mounts except
   the working tree, no network egress except what the mission needs.
3. **Repository-side gates.** A pre-commit hook or CI job that checks the mission state
   (open contract, valid lease, evidence for the claims) — the agent cannot skip it.
4. **Separate stores.** `HAI_OWNER_HOME` is deliberately outside `HAI_HOME`, so the agent
   cannot read the pending owner codes (see `docs/OWNER_GATE.md`).
5. **Detection instead of prevention.** The audit chain (`hai_status`, `hai_recover`,
   the per-mission audit files) shows what happened after the fact — useful, but not a
   boundary.

---

## 3. Empirical validation — what the tests do and do not show

| artifact | what it shows | what it does **not** show |
|---|---|---|
| `tests/` (pytest suite) | that the implemented contract, gates and boundaries behave as specified — implementation properties | that people work more productively, or keep more control, with HAI |
| `evals/hai_mcp_impact_v1` (hard-assertion cells, deterministic, no LLM) | regression guards for governance scenarios: out-of-scope parking, stale lease after recontract, false completion without evidence, ungranted sensitive capability, blocker hiding path drift, stop without an auto next mission | any human or model outcome — it replays scripted scenarios only |
| `docs/eval/AB_HARNESS_CONTRACT.md` (two fixtures, format-only scoring) | that a distilled proposal has the required shape and parks the rest | a live A/B comparison: no provider integration, no LLM judge, no humans |

A green suite is therefore evidence about *the implementation*, not about *the human*. The
number of passing tests is a property of the repository that moves with every slice; the
quality of the claims in this file does not move with it.

### Not established (open questions)

- that people are more productive with HAI than without it,
- that people keep more control (fewer unnoticed drifts, fewer surprise completions),
- that any threshold in the table above is optimal — none of them is measured,
- that the governance overhead pays for itself.

### What would count as evidence

- A pre-registered A/B study with human participants, HAI versus no HAI, on the same
  tasks, with the decision rules fixed before the run.
- Outcome metrics that measure control rather than speed: time-to-detect a scope drift,
  owner interventions per mission, share of missions closed with verified evidence,
  self-reported ability to say what the agent did (trust calibration).
- A threshold sweep: run the same tasks with different values for `max_active_lanes` and
  `max_parallel_sessions` and compare the outcomes — that is what would turn the table
  above from heuristics into measurements.

Until such a study exists, this repository documents the governance model, its cost, and
its limits — and does not claim the outcome.
