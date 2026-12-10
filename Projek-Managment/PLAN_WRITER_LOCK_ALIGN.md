# PLAN — Writer-Lock Alignment

## Plan identity

- **Mission:** `M-20260809T143326-1ca692f2`
- **Contract version:** `1`
- **Plan attempt:** `1/2`
- **Prepared for:** independent Plan-Acceptance-Gate
- **Build status:** not released; this document authorizes no implementation by itself.

## Problem and canonical behavior

The live HAI MCP status reports `writer_lock.mode == "single_writer_non_consumptive"`.
The checked workspace implementation currently exposes `"capacity"` from
`src/hai_mcp/mission.py`, couples writer admission to `learning_budget.worker_capacity()`,
and can admit multiple writers with disjoint paths.  This is a contract drift.

For this slice, the live mode is canonical.  The target behavior is one active writer
globally, unlimited compatible read-only leases, no learning-credit spend or admission
gate for writers, and a deterministic fail-closed denial for a second writer.

The existing verify finding is
`Projek-Managment/EVIDENCE_WRITER_LOCK_VERIFY.md`; it also identifies that the current
default day stop revokes every active lease of the focus mission.

## Scope and permitted build files

The executor may modify only the following project files after this plan receives an
`ACCEPT` verdict:

- `src/hai_mcp/mission.py`
- `src/hai_mcp/state.py`
- `tests/test_mission_lifecycle.py`
- `tests/test_flow_tools.py`
- `tests/test_learning_credits.py`
- `docs/TOOL_CONTRACT.md`
- `README.md`
- `CONTEXT.md`
- `Projek-Managment/EVIDENCE_WRITER_LOCK_ALIGN.md`

Existing untracked `Projek-Managment/` artifacts are evidence from earlier work and must
be preserved.  No file outside this list is part of the execution slice.

## Small public interface

`MissionStore.writer_lock_status()` remains the single status boundary.  Its stable,
caller-facing contract becomes:

- `mode: "single_writer_non_consumptive"`
- the active writer session identifier (or `null` when none exists)
- the active writer's mission identifier (or `null` when none exists)

It must not expose learning capacity as an admission control mechanism.  Compatibility
fields may remain only when they accurately describe the one-writer invariant and do not
invite callers to infer that capacity can be widened by learning.  Internal session scans,
write scopes, and lock acquisition remain implementation details.

## Ordered implementation plan

1. **Establish failing, isolated regression cases.**
   Add or adjust tests that construct `ControlPlane(Config(hai_home=tmp_path / "hai-home"))`.
   Cover the visible mode, one active writer, parallel readers, and a second writer denial.
   The expected denial is fail-closed (`writer_lock_held`) and identifies the holding
   writer session without disclosing unrelated write paths.

2. **Replace capacity admission with the one-writer lock.**
   In `src/hai_mcp/mission.py`, leave idempotency lookup before any new lock decision.
   For a new writer request, atomically check for an active writer under the existing
   `mission_state_lock`; if present deny it, otherwise grant a lease marked
   `writer_lock: "held"`.  Readers receive `writer_lock: "not_applicable"` and do not
   participate in the writer lock.  Remove learning budget/capacity from the authorization
   decision and status mode.  Expired, revoked, closed, and recontracted leases must cease
   to hold the lock through the existing active-lease validation path.

3. **Specify retry and recontract handoff behavior with tests.**
   A same-`request_id`, same-payload authorization retry returns its original writer lease
   with `idempotent_replay: true`; it neither spends learning credits nor re-runs lock
   admission.  A same ID with different normalized input remains an
   `idempotency_conflict`.  An owner-approved recontract revokes the old writer lease as
   the existing contract-version boundary requires; a later authorization against the new
   version can acquire the now-free lock.  Test that the owner gate remains literal
   `owner_ack is True` and that corrupt/incomplete learning state does not block either
   handoff or reader admission.

4. **Make the default day stop fail closed.**
   In `src/hai_mcp/state.py`, change the default `stop_day` behavior to record the day
   without globally revoking the active mission's leases.  The resulting record and return
   payload must explicitly state the revocation scope and contain an empty revoked-session
   list on the default path.  If the state-layer API keeps an exceptional global-revocation
   path, it must require a literal boolean `owner_ack is True` plus an explicit revocation
   request; anything else records only and preserves writer leases.  Tests must cover the
   default path, false/truthy-but-not-boolean acknowledgements, and the literal-true path
   if it exists.

5. **Keep the public MCP route conservative within the current boundary.**
   `src/hai_mcp/server.py` is intentionally out of scope.  Its existing `hai_stop` route
   has no owner-ack argument, so after Step 4 it can only exercise the safe record-only
   default.  Do not add a public global-revocation switch in this slice.  If exposing one
   is required by review, stop for a contract/boundary expansion that explicitly includes
   `src/hai_mcp/server.py`; do not silently modify it.

6. **Synchronize written contract language.**
   Update only the permitted documentation files to state the canonical mode, writer/reader
   behavior, retry and recontract handoff, learning-budget non-gating, and record-only
   default day stop.  Remove any wording that claims that learning increases writer capacity
   or that day stop implicitly invalidates all leases.

7. **Verify without touching the live HAI store.**
   Run targeted tests first, then the complete suite using a temporary `HAI_HOME`:

   ```sh
   temp_hai_home="$(mktemp -d)"
   HAI_HOME="$temp_hai_home" uv run pytest -q \
     tests/test_learning_credits.py tests/test_mission_lifecycle.py tests/test_flow_tools.py
   HAI_HOME="$temp_hai_home" uv run pytest -q
   ```

   The executor must not remove the temporary directory unless separately authorized; it
   may leave it for inspection.  The evidence records the exact temporary path, commands,
   exit status, changed files, and the assertion that live `~/.hai` was never targeted.

## Test matrix and acceptance criteria

| Case | Expected result | Evidence location |
| --- | --- | --- |
| First writer | granted; `writer_lock: "held"`; no learning spend | `tests/test_learning_credits.py` |
| Parallel readers | granted while writer exists; `not_applicable` | `tests/test_learning_credits.py` |
| Second writer | denied `writer_lock_held`, holder ID present | `tests/test_learning_credits.py` |
| Same request retry | original lease and `idempotent_replay: true` | `tests/test_mission_lifecycle.py` or `tests/test_learning_credits.py` |
| Recontract handoff | literal owner acknowledgement revokes old lease; new version can acquire one lock | `tests/test_mission_lifecycle.py` |
| Corrupt learning state | reports status issue but does not gate writer/reader or recontract handoff | `tests/test_learning_credits.py` |
| Default day stop | day record succeeds; no unrelated writer/reader revocation | `tests/test_flow_tools.py` |
| Exceptional day stop | only if implemented: literal `owner_ack is True` and explicit request can revoke; all other values fail closed | `tests/test_flow_tools.py` |
| Regression | targeted suite and full suite pass with temporary `HAI_HOME` | `Projek-Managment/EVIDENCE_WRITER_LOCK_ALIGN.md` |

## Non-goals

- No UI, worker panel, or lane-cap change.
- No new active lane, auth, secret, permission, model, deployment, commit, or push.
- No migration or mutation of live `~/.hai`.
- No change to `NEXT_STEP.md` in this execution attempt.
- No public `hai_stop` API expansion unless a later, explicitly authorized contract update
  adds `src/hai_mcp/server.py` to the permitted boundary.

## Risks and owner gates

- The current workspace has untracked `Projek-Managment/` evidence.  Preserve it; do not
  rewrite prior evidence or treat it as generated output.
- `GOAL.md`, referenced by the local agent instructions, is absent.  This plan uses the
  mission contract, current `NEXT_STEP.md`, and verify evidence as the bounded source of
  truth; creating `GOAL.md` is out of scope.
- Recontract and any global revocation are owner-gated actions.  Tests may exercise literal
  acknowledgement only in isolated temporary state; no live acknowledgement is implied.
- If test tooling cannot run without writing live `~/.hai`, the executor stops and reports
  the command and error instead of weakening isolation.
- If a required correction extends beyond the listed files, the executor stops for an
  explicit recontract/boundary decision.

## Definition of done for the build lane

The build may report completion only when the canonical mode and fail-closed writer
semantics are implemented and covered; retry/recontract and safe day-stop behavior have
isolated regression tests; permitted documentation matches; targeted and full tests pass
against a temporary `HAI_HOME`; and
`Projek-Managment/EVIDENCE_WRITER_LOCK_ALIGN.md` contains reproducible command results
and confirms that no live HAI state was mutated.
