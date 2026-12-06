# OpenCode write gate — `tool.execute.before` with a writer slot

**Status:** implemented. Closes the OpenCode half of
[smlfg/hai-mcp#32](https://github.com/smlfg/hai-mcp/issues/32)
(see [#35](https://github.com/smlfg/hai-mcp/issues/35)).

## The gap this closes

HAI-MCP decides in the control plane. A lease (`hai_authorize_session`)
says *which* agent may write *where* for *how long*. But a harness cannot be
forced to call the control plane before it writes: "exactly one lane writes"
was a convention, not a block.

OpenCode has the same enforcement point as Claude Code and Codex. The
`@opencode-ai/plugin` package exposes:

```ts
"tool.execute.before"?: (input: {
    tool: string;
    sessionID: string;
    callID: string;
}, output: {
    args: any;
}) => Promise<void>;
```

A `throw` inside that hook aborts the tool call. Plugins live in
`~/.config/opencode/plugins/*.{js,mjs,ts}`.

The evidence that this is needed: on 2026-11-20, 13 OpenCode sessions and 2
Claude sessions wrote into the same git worktree, 12 of the 13 OpenCode
sessions never called a single `hai_*` tool. The mission was opened ~5 hours
too late.

## How the gate works

The hook runs on **every** tool call, so it must be cheap. A Python or MCP
round trip per tool call is too expensive and too noisy. Instead the hook
reads **one small file** per tool call:

```
$HAI_HOME/writers/<sha256(project_root)[:16]>.json
```

and the control plane publishes that file when it grants a lease.

| Situation | Decision |
|---|---|
| `HAI_GATE=off` | hook disabled entirely |
| read-only tool (`read`, `grep`, `glob`, `list`, …) | never checked |
| no slot file | slot claimed for this session, call allowed |
| slot belongs to this session | allowed, horizon extended when it runs out |
| slot of another session, writer alive, not expired | **blocked** |
| slot of another session, writer dead or lease expired | taken over, call allowed |
| broken slot file / missing `~/.hai` | allowed (fail open) |

Only a **confirmed foreign live writer** blocks a tool call. Every internal
error of the plugin fails open — a damaged lock file must never lock the
editor out of its own worktree.

The blocked call fails with a readable reason that names the holder:

```
HAI write gate: blocked 'write' in /home/samuel/worktree.
Another session holds the writer slot: session S-20261121T003848-a1b2c3d4
(harness h-9c1a2b3c4d5e), valid until 2026-11-21T00:38:48Z.
Do not write: let that session finish (hai_close_mission / hai_stop) or wait
until its lease expires.
```

Every block appends one line to `~/.hai/audit/opencode-gate.jsonl`. Allowed
calls are not logged.

## Setup

1. Copy the plugin into the OpenCode plugin directory:

   ```bash
   cp plugins/opencode/hai-gate.mjs ~/.config/opencode/plugins/hai-gate.mjs
   ```

2. Start OpenCode **inside the project root** the mission is bound to. The
   plugin uses the git worktree of the session, falls back to the project
   directory and finally to the current directory.

3. Bind the lease to the harness session, so the control plane can attribute
   the writer slot to your session:

   ```
   hai_authorize_session(
     …,
     harness_id = "h-9c1a2b3c4d5e",   # "h-" + sha256(opencode session id)[:12]
   )
   ```

   The plugin derives the same key from the OpenCode session id, so the
   blocked message and the lease point at the same session.

### Environment

| Variable | Meaning |
|---|---|
| `HAI_GATE` | `off` (or `0` / `false` / `no`) switches the hook off |
| `HAI_GATE_WRITER_MINUTES` | horizon of a claimed slot, default 30 |
| `HAI_GATE_DEBUG` | `1` prints plugin errors to stderr |
| `HAI_HOME` | store of the control plane, default `~/.hai` |

## Who writes the slot

- **The control plane** publishes the slot of a lease in
  `hai_authorize_session` (session id, harness id, lease expiry) and
  releases it again in `hai_close_mission`, `hai_recontract` and
  `hai_stop` (lease revocation). A live slot of another lease is never
  overwritten — the writer slot is a mutex.
- **The plugin** claims the slot for its own session when there is none, and
  takes it over when the previous holder died (`pid`) or its lease expired.
  A slot without a harness id cannot be attributed to a session and is
  therefore taken over instead of blocking on it.

The slot file is written by both sides, so the format lives in one place per
language: `src/hai_mcp/writers.py` (Python) and
`plugins/opencode/hai-gate.mjs` (JavaScript). The hash of the project root
and the field names must stay identical — a test asserts that both sides
compute the same file.

## Cost per tool call

- one file read (~150 bytes), no control-plane call;
- one file write when the slot is claimed, and one more when its horizon is
  about to run out (roughly every 15 minutes of continuous work).

So a session talks to the control plane exactly once (`hai_authorize_session`)
and afterwards only reads a file.

## What this does not do

- **It is not the mission gate.** The slot prevents *parallel* writers; it
  cannot tell whether the single writer works under a mission. "Only with a
  mission" needs the control plane to publish the slot — which it does as
  soon as a lease exists.
- **`bash` is not fine granular.** The hook treats `bash` like `write`:
  without a valid writer slot the whole command is refused.
- **It is not a sandbox.** It blocks the tool calls OpenCode knows about.

## Acceptance criteria

| # | Criterion | Covered by |
|---|---|---|
| 1 | second session in the same project root is blocked, with session id and expiry of the holder | `tests/test_opencode_gate.py` |
| 2 | one control-plane call per session, none per tool | slot written once, then only read (`tests/test_opencode_gate.py`) |
| 3 | dead `pid` or expired lease blocks no longer than necessary | `tests/test_opencode_gate.py`, `tests/test_writer_slot.py` |
| 4 | `HAI_GATE=off` disables the hook completely | `tests/test_opencode_gate.py` |
| 5 | broken slot file / missing `~/.hai` block nothing | `tests/test_opencode_gate.py` |
| 6 | read-only tools are never checked | `tests/test_opencode_gate.py` |

## Troubleshooting

| Symptom | Cause |
|---|---|
| every write is blocked with "another session holds the writer slot" | a lease of another session still holds the slot; close it (`hai_close_mission` / `hai_stop`) or wait for the lease to expire |
| the block message names a session that is not yours | your lease was authorized without the `harness_id` the plugin expects; re-authorize with it |
| nothing is ever blocked | no slot was ever published or claimed — check `$HAI_HOME/writers` and that the plugin runs |
| a write is blocked although the other session is gone | the slot file still names a live process; remove `$HAI_HOME/writers/<hash>.json` or wait for the expiry |

