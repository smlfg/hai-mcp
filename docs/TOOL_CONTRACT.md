# TOOL_CONTRACT — HAI-MCP v0.1

## Non-goals

- No LLM inside the server
- No commit/push/delete tools
- No harness execution
- No merge with `hai-intake` packages

## Gate matrix

| Tool | Mutates | Gate |
|---|---|---|
| `hai_health` | no | none |
| `hai_status` | no | none |
| `hai_get_next_step` | no | none |
| `hai_read_artifacts` | no | none |
| `hai_park` | inbox only | none |
| `hai_set_focus` | ACTIVE_CONTEXT | soft: max 2 ACTIVE |
| `hai_propose_next_step` | NEXT_STEP.proposed.md | none |
| `hai_accept_next_step` | NEXT_STEP.md | **owner gate**: one-time code from the owner channel, or Touch ID on macOS, bound to the body (`ack_legacy`: owner_ack=true + reason) |
| `hai_checkpoint` | history/checkpoints | none |
| `hai_recover` | no (read + advice) | none |
| `hai_open_mission` | mission + contract v1 | valid finite contract; no second active mission. Orphaned active mission (no valid lease): `supersede_orphan=true` + reason abandons it under the **owner gate**, then opens |
| `hai_bind_project` | mount table | **owner_ack=true + reason** |
| `hai_authorize_session` | session lease | active mission; current contract version; capacity; exhausted capacity: **owner gate** (one-time code or Touch ID) |
| `hai_get_contract` | no | valid non-expired session lease |
| `hai_check_activity` | audit only | valid session lease |
| `hai_park_item` | parking record | rationale required; no execution right |
| `hai_recontract` | new contract version + lease revocation | **owner gate**: one-time code or Touch ID, bound to the diff (`ack_legacy`: owner_ack=true); reason required; break_glass needs marker |
| `hai_close_mission` | terminal mission state + lease revocation; rejected completion: audit only (`completion_rejected`) | completed: verified evidence per criterion; abandoned: **owner gate** (one-time code or Touch ID; `ack_legacy`: owner_ack=true) + reason |
| `hai_intake` | intake record only | none |
| `hai_distill` | decision + next step (parks the rest) | none |
| `hai_mission_start` | mission + contract v1 | thin wrapper over `hai_open_mission`; same gate |
| `hai_drift_check` | audit only | thin wrapper over `hai_check_activity`; valid session lease |
| `hai_proof` | terminal mission state (completed) | thin wrapper over `hai_close_mission`; verified evidence per criterion |
| `hai_stop` | day-stop record + lease invalidation | none (does not close missions) |

## Tool annotations

Derived from the `Mutates` column; `openWorldHint` is `false` for every tool. `idempotent` means that repeating the same call leaves the same state.

| Tool | readOnly | destructive | idempotent |
|---|---|---|---|
| `hai_health` | yes | no | yes |
| `hai_status` | yes | no | yes |
| `hai_get_next_step` | yes | no | yes |
| `hai_read_artifacts` | yes | no | yes |
| `hai_park` | no | no | no |
| `hai_set_focus` | no | no | yes |
| `hai_propose_next_step` | no | no | yes |
| `hai_accept_next_step` | no | yes | no |
| `hai_checkpoint` | no | no | no |
| `hai_recover` | yes | no | yes |
| `hai_open_mission` | no | no | no |
| `hai_bind_project` | no | no | yes |
| `hai_authorize_session` | no | no | no |
| `hai_get_contract` | yes | no | yes |
| `hai_check_activity` | no | no | no |
| `hai_park_item` | no | no | no |
| `hai_recontract` | no | yes | no |
| `hai_close_mission` | no | yes | no |
| `hai_intake` | no | no | no |
| `hai_distill` | no | no | no |
| `hai_mission_start` | no | no | no |
| `hai_drift_check` | no | no | no |
| `hai_proof` | no | yes | no |
| `hai_stop` | no | yes | no |

## Owner gate

The owner is a separate principal. Default mode `nonce`: the server delivers a one-time code through an owner channel the client cannot read (`file` or `ntfy`), or — on macOS with `HAI_OWNER_CHANNEL=touchid` — the server process itself shows a Touch ID prompt and records the approval. The client can pass a code channel only with a code a human relayed, and can pass Touch ID only by calling again after that process observed a successful biometric for the same fingerprint. `ack_legacy` keeps the old self-asserted `owner_ack`. Full contract: `docs/OWNER_GATE.md`. A fourth gated action exists: `hai_authorize_session` raises `grant_session_capacity` when the session capacity of a project is exhausted, so the owner can release session slots for that project and day.

## Capacity window

The contract carries `constraints.max_parallel_sessions` — the baseline number of
concurrent leases. When that baseline is exhausted, the request does not fail
silently: the server raises an **owner challenge** for the action
`grant_session_capacity`. The owner releases N session slots for one
logical project on one UTC day — once, with Touch ID or a one-time code — and
every client of that project reads the same window from
`HAI_HOME/capacity/`.

- `capacity_sessions` (optional, default `HAI_CAPACITY_GRANT_SESSIONS`, 1..50): how
  many slots the release should free. Ask for the whole crew (4 for four panes)
  so the owner approves once instead of once per pane.
- `owner_code` (optional): the one-time code for the release. Omit it on the
  first call; with `HAI_OWNER_CHANNEL=touchid` call again unchanged after the
  owner approved.
- The window belongs to one project and one UTC day. A new day needs a new
  release.
- `hai_status` reports the window in `capacity` (`project_key`, `day`, `sessions_granted`,
  `effective_max_parallel_sessions`, `valid_sessions`, `remaining_capacity`,
  `exhausted`) and the open owner challenges in `owner_challenges`
  (`challenge_id`, `action`, `status`, `summary`, `channel`, `expires_at`,
  `expires_in_seconds`). An expired challenge stays visible as
  `status: "expired"` instead of disappearing.

## Paths

- `HAI_HOME` (env, default `~/.hai`)
- `HAI_OWNER_HOME` (env, default `~/.hai-owner`) — owner channel `file`, and the optional Touch ID file fallback; never inside `HAI_HOME`
- `HAI_OWNER_CHANNEL=touchid` — macOS Touch ID / device-owner prompt spawned by the server. Optional `HAI_OWNER_TOUCHID_TIMEOUT`, `HAI_OWNER_TOUCHID_HELPER`, `HAI_OWNER_TOUCHID_FALLBACK=file`
- Logical projects: `HAI_HOME/core/projects.json` (`project_id` + per-device `mounts`)
- `HAI_CAPACITY_GRANT_SESSIONS` — how many session slots one owner release frees by default (1..50, default 1)
- Capacity windows: `HAI_HOME/capacity/` — one window per project and UTC day
- Project artifacts: `<project_path>/Projek-Managment/` (legacy) or device mount + relative prefixes when `project_id` is set
- All writes resolved and confined

## Artifact names (Run Contract)

- `PROJECT_STATE.md`
- `PROMPT.md` / `INTENT.md`
- `CODE_STATE.md`
- `BRIEFING.md`
- `NEXT_STEP.md` (canonical)
- `NEXT_STEP.proposed.md` (proposal only)
- Optional: `EXECUTION_REPORT_NEXT_STEP.md`, `VALIDATION_REPORT_NEXT_STEP.md`, …

## Errors

Structured JSON in tool result with `ok: false` and `error` code:

- `path_outside_root`
- `missing_project`
- `max_active_lanes`
- `owner_gate_required`
- `no_proposal`
- `invalid_args`
- `active_mission_exists`
- `mission_not_active`
- `contract_version_mismatch`
- `lease_expired`
- `lease_revoked`
- `review_required`
- `parallel_session_denied`
- `device_mount_required`
- `owner_channel_unavailable` (owner code could not be delivered, or Touch ID could not run; gate stays closed)
- `owner_denied` (Touch ID was cancelled, timed out, or attested a different change; gate stays closed)

`hai_authorize_session` on an exhausted session capacity does not deny silently: it raises the owner gate (`owner_gate_required` with `status: pending_owner_code` or `owner_approved` and a `challenge_id`) for the action `grant_session_capacity`. With the legacy `ack_legacy` gate there is no second principal left to ask, so the call keeps `parallel_session_denied` and reports the `capacity` block.

`owner_gate_required` carries `detail`: `malformed_owner_code`, `invalid_owner_code`, `no_pending_challenge`; or `status: pending_owner_code` / `owner_approved` with the `challenge_id`. `owner_denied` carries `detail`: `user_cancel`, `timeout`, `auth_failed`, `fingerprint_mismatch`, `reason_mismatch`. See `docs/OWNER_GATE.md`.

## Transport note

Optional `streamable-http` transport is trusted-localhost or bearer-token gated (`HAI_HTTP_TOKEN`); it is not adversarial owner authentication.

## Session / close device fields

- `hai_authorize_session`: optional `device_id`, `harness_id` (required `device_id` when contract has `project_id`)
- `hai_authorize_session`: optional `owner_code` (one-time code for a capacity release), optional `capacity_sessions` (slots the owner should free)
- `hai_close_mission` / `hai_proof`: optional `device_id` (required when contract has `project_id`)
