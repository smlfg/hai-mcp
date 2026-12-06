# PreToolUse gate — lease enforcement in the harness

**Status:** implemented. Closes the gap from
[smlfg/hai-mcp#32](https://github.com/smlfg/hai-mcp/issues/32).

## The gap this closes

HAI-MCP decides in the control plane. A lease
(`hai_authorize_session`) says *which* agent may write *where* for *how
long*. But a harness cannot be forced to call the control plane before it
writes: "exactly one lane writes" was a convention, not a block.

Both harnesses now offer a hook that runs **before** the tool call and can
deny it:

- **Claude Code** — `PreToolUse` runs before the permission prompt, and a
  deny blocks the call in *every* permission mode, including
  `bypassPermissions`
  (<https://code.claude.com/docs/en/permissions>).
- **Codex** — `PreToolUse` can "block the call, or rewrite its input"
  (<https://developers.openai.com/codex/hooks>). Codex has had a pre-tool hook
  since 0.166; the `notify` key is *not* a gate (it only fires
  `agent-turn-complete`).

The hook asks the control plane, the control plane decides, the harness
enforces.

## Flow

```
Claude Code / Codex
        │  PreToolUse hook payload (JSON on stdin)
        ▼
hai hook-pretooluse            ← parses the payload, extracts write targets
        │  MCP call: hai_pretooluse_gate
        ▼
HAI-MCP control plane          ← lease lookup + path scope, fail closed
        │  { "decision": "allow" | "deny", "reason": "..." }
        ▼
hook output                    ← deny → tool call blocked, reason shown in the pane
                                 allow → no output, normal permission flow continues
```

The gate is **read-only**: it never mutates the mission, the contract or the
lease. It only answers a question.

## Decision table

| Situation | Decision |
|---|---|
| No lease bound to this session | `deny` + pointer to `hai_authorize_session` |
| Lease expired, revoked, or on a stale contract version | `deny` |
| Target outside the leased scope (project root / `allowed_paths`) | `deny` |
| Lease valid, target allowed | `allow` |
| Control plane unreachable or timeout | `deny` (fail closed) |
| Hook payload unreadable | `deny` (fail closed) |

`allow` prints **nothing**: an empty hook output means "no objection", so the
harness permission flow continues unchanged. A deny prints a
`permissionDecision: "deny"` block with a readable reason — the same JSON
shape works for Claude Code and Codex.

## Setup

### 1. Run one control plane over HTTP

The gate asks the *running* control plane. With the stdio transport the
control plane is a per-client child process, so the hook cannot reach it;
point every pane at one HTTP control plane instead (this is also the
single-writer setup the project is moving to):

```bash
uv run hai-mcp --transport streamable-http --host 127.0.0.1 --port 8765
```

The client configuration then points at the endpoint instead of the stdio
command:

```json
{
  "mcpServers": {
    "hai": { "url": "http://127.0.0.1:8765/mcp" }
  }
}
```

If the control plane is bound to a non-loopback host, set `HAI_HTTP_TOKEN`;
the hook reads it from the environment and sends it as a bearer token.

### 2. Install the hook

- Claude Code → [`client-snippets/claude-code.hooks.json`](client-snippets/claude-code.hooks.json)
  (merge into `.claude/settings.json` or `~/.claude/settings.json`)
- Codex → [`client-snippets/codex.hooks.json`](client-snippets/codex.hooks.json)
  (`~/.codex/hooks.json`, or `.codex/hooks.json` in a trusted project)

Adjust the two absolute paths in the snippet (`uv run --directory …` and the
control plane URL) to your machine. Both snippets are copy-paste ready.

### 3. Bind the lease to the harness session

The lease has to be tied to the harness session, otherwise every pane would
share one lease. `hai_authorize_session` takes a `harness_id`; the gate
looks up the lease whose `harness_id` matches the session id of the hook
payload.

Harness session ids (`3f2b…`, `thr_123`) are not valid hai-mcp identifiers,
so the gate derives a stable, ident-safe key from them:

```
harness_id = "h-" + sha256(harness session id)[:12]
```

The gate prints the key it expects in the denial reason, so the loop is
self-correcting:

1. The agent tries to write → denied: *"no active lease is bound to this
   session (harness_id 'h-9c1a2b3c4d5e'). Call hai_authorize_session(…,
   harness_id='h-9c1a2b3c4d5e', …) first."*
2. The agent calls `hai_authorize_session` with that `harness_id`.
3. The same call now goes through.

## What the gate does not do

- **It is not a replacement for the owner gate.** Touch ID and the one-time
  owner code stay inside hai-mcp; the hook never approves anything, it only
  blocks.
- **It is not a policy language.** No Cedar, no OPA. The rule set is
  "valid lease + target inside the leased scope".
- **It does not support `--dangerously-skip-permissions` / `--yolo`.** In
  those modes the harness skips its own permission flow; the hook still runs
  and still denies.
- **Reads are not gated.** Only write-capable tools are asked about; read
  tools and calls into hai-mcp itself (`hai_*`) are left to the normal flow.
  hai-mcp's own tools carry their own gates (owner gate, lease checks).
- **Path extraction from shell commands is best effort.** The gate derives
  write targets from file arguments and from the paths a *write* command
  mentions (`rm`, `cp`, `mv`, `mkdir`, redirections, `apply_patch`
  headers). A command that writes without naming a path (for example
  `pip install`) has no target to check — the lease still applies, the path
  scope does not.
- **It is not a sandbox.** The gate blocks the tool calls the harness knows
  about. A determined agent that talks to the filesystem outside the harness
  is out of scope.

## Troubleshooting

| Symptom | Cause |
|---|---|
| Every write is denied with "control plane … not reachable" | The control plane is not running on that URL, or `HAI_HTTP_TOKEN` does not match. Start it with `--transport streamable-http`. |
| Every write is denied with "no active lease is bound to this session" | The agent has not authorized a lease for this harness session, or it used a different `harness_id`. Copy the `harness_id` from the denial. |
| The reason says "more than one lease is bound" | Two leases carry the same `harness_id` (for example after a reconnect). Revoke the stale one (`hai_recontract`, `hai_close_mission`, `hai_stop`). |
| Nothing happens at all | The matcher does not match the tool name, or the hook is not registered. Codex lists its hooks under `/hooks`; Claude Code shows hook errors in the transcript. |

Set `HAI_HOOK_DEBUG=1` to have the hook write its decision to stderr.
