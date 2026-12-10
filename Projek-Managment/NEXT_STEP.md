# NEXT_STEP — hai-mcp

Stand: 2026-08-09 ~15:15, nach MCP-Align-Versuch (DEGRADED in Cursor-Chat).

## Der eine Schritt

**Cursor-Fenster neu laden (Developer: Reload Window) oder neuen Chat öffnen, bis `CallMcpTool`/`hai_health` wieder geht — dann `hai_status` und Writer-Lock-Mode belegen.**

Beleg Align-Versuch: `Projek-Managment/EVIDENCE_MCP_ALIGN_2026-08-09.md`.  
Fail: `03_HAI/fails/0010-hai-mcp-callmcp-not-connected-after-cli-reload.json`.  
Workspace-ControlPlane (nicht MCP-Call) meldet bereits `writer_lock.mode == capacity`. CLI `agent mcp` sagt ready; dieser Chat bleibt Not connected.

## Fertig wenn

1. In einer verbundenen Session: `hai_status(project_path=.../hai-mcp)` → `writer_lock.mode` per MCP-Call belegt (Ziel: `capacity`).
2. Danach die 4 Slice-Kriterien erneut mit Belegpfaden (oder Owner-Kanon-Entscheidung).

## Abbruch wenn

- Reload Window / neuer Chat nicht innerhalb einer Session → stehen lassen; nicht in `src/` patchen.
