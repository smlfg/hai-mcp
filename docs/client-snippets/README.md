# Client snippets

Model-agnostic: same server binary, different host config files.

1. Adjust absolute `--directory` path to your clone.
2. Set `HAI_HOME` if not `~/.hai`.
3. Restart the client and verify tools: `hai_health`, `hai_status`, …

Legacy Hermes bridge (`~/.config/hai-agent-mcp`) can coexist; prefer this server for control-plane tools.

## Hook snippets (lease enforcement)

`claude-code.hooks.json` and `codex.hooks.json` are the pre-tool hooks that
make the lease binding real: a write without a valid session lease is blocked
by the harness instead of being a convention. They need a running HTTP
control plane (`hai-mcp --transport streamable-http`) — see
[`../HOOK_GATE.md`](../HOOK_GATE.md).

1. Adjust the absolute `--directory` path and the `--url` to your machine.
2. Merge the file into `.claude/settings.json` (Claude Code) or copy it to
   `~/.codex/hooks.json` (Codex).
3. Restart the client. Codex lists the registered hooks under `/hooks`.
