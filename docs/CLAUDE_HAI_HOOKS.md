# Claude Code HAI hooks

The global Claude Code configuration runs `scripts/claude_hooks/hai_claude_hook.py` for
`SessionStart`, `UserPromptSubmit`, and mutating `PreToolUse` events. The hook reads HAI
state directly from `~/.hai`; it does not call MCP.

Mutation requires both an active mission and a non-expired session lease whose
`harness_id` exactly equals Claude Code's `session_id`. Authorize with that ID when calling
`hai_authorize_session`. `Agent`, file editors, notebooks, and non-allow-listed Bash are
blocked otherwise. Bash is fail-closed: only simple commands made entirely of the explicit
read allow-list pass without a mission.

To mark one session read-only, create this state file:

```sh
mkdir -p ~/.hai/claude-sessions && printf '%s\n' '{"mode":"read-only"}' > ~/.hai/claude-sessions/CLAUDE_SESSION_ID.json
```

Read-only mode never permits mutation. Delete that exact marker manually to leave the mode.

User, project, local, and plugin hooks also run inside Claude Code subagents. Anthropic's
hook reference states that subagent tool calls fire the same `PreToolUse` hooks and include
`agent_id` and `agent_type`; therefore this gate covers them using the parent `session_id`.
The `Agent` start itself is gated too.

Global user settings do not reach Anthropic-hosted cloud sessions. This installation covers
local terminal, IDE, and Desktop sessions using `~/.claude/settings.json`; cloud enforcement
requires equivalent runner-managed or repository settings.

Rollback after this installation:

```sh
cp ~/.claude/settings.json.hai-mcp-backup-20261126 ~/.claude/settings.json
```
