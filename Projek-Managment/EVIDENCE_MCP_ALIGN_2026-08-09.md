# EVIDENCE — MCP Align Attempt (Cursor CallMcpTool Not connected)

Stand: 2026-08-09 ~15:13 Europe/Berlin  
Lane: NEXT_STEP Reload → Writer-Lock re-verify  
Control plane this chat: **DEGRADED**

## Attempted reload

```text
agent mcp disable hai-mcp  → ok
agent mcp enable hai-mcp   → ok
agent mcp list             → hai-mcp: ready
agent mcp list-tools       → 26 tools listed
```

Cursor IDE `CallMcpTool` / `hai_health` in **this** chat: `Error: Not connected` (before and after disable/enable).

Conclusion: CLI approval/reload is not enough; this chat's MCP transport stays dead until Owner **Developer: Reload Window** or a **new chat**.

## Workspace ControlPlane probe (same code as mcp.json `uv run … hai-mcp`)

```bash
cd /Users/samuelfleig/Projects/03_HAI/hai-mcp
uv run python -c '… ControlPlane(Config(hai_home=~/.hai)).status(…)'
```

Result:

| Field | Value |
| --- | --- |
| `writer_lock.mode` | **`capacity`** |
| `worker_capacity` | 3 |
| `worker_slots_in_use` | 3 |
| `worker_slots_free` | 0 |
| `focus_mission_id` | `M-20260809T150918-3e57ac16` (other chat; not this session) |
| `health.ok` | true |

Repo `mission.py` `writer_lock_status()` hardcodes `"mode": "capacity"`. Workspace runtime matches NEXT_STEP Fertig #1 expectation.

## What this does **not** prove

- Not a live MCP `hai_status` CallMcpTool result in this chat (required by NEXT_STEP Fertig #1).
- Four Slice-Kriterien (resume_recontract / day_stop / pytest suite) not re-run here — Abort after transport fail per NEXT_STEP.

## Verdict

**PARKED / BLOCKED on Cursor MCP transport.**  
Workspace already aligned to `capacity`; Live-Cursor-Call missing. No feature patch in this lane.

## Exactly one next step

Owner: **Cmd+Shift+P → Developer: Reload Window** (or new Cursor chat with hai-mcp connected), then one Mission whose first tool call is `hai_status` and records `writer_lock.mode` — if `capacity`, close Fertig #1 and continue the 4-criteria verify; if still `single_writer_non_consumptive`, Owner canon decision.
