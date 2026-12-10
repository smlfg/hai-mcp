# Readable Touch ID approval context

Implemented and ready for orchestrator review; no commit, push, deployment, native
prompt, helper modification, or live server/configuration change performed.

## Changed source, tests and docs

- `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/src/hai_mcp/owner_gate.py`: normalized, fingerprint-bound context;
  German bounded decision text; honest missing/opaque-label fallbacks.
- `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/src/hai_mcp/server.py`: optional approval_context and MCP Context injection
  for all three gated tools, clientInfo title/name agent fallback and tool guidance.
- `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/src/hai_mcp/state.py`: propagate context through all gated actions.
- `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/src/hai_mcp/mission.py`: propagate context and bind recontract reason /
  abandon outcome summary so a visible decision cannot change under old approval.
- `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/tests/test_owner_touchid_gate.py`: revise existing reason assertions;
  all-action/all-label reapproval, normalization, hidden suffix binding, opaque
  identifiers, honest fallback, and changed-reason regression coverage.
- `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/tests/test_stdio_touchid_labels.py`: real MCP stdio schema and end-to-end
  propagation for all three gated actions, explicit agent override, clientInfo agent
  fallback, opaque clientInfo and prompt contents. Only biometric helper is mocked.
- `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/docs/OWNER_GATE.md` and `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/docs/TOOL_CONTRACT.md`: context contract,
  trust limitations, normalization, display budgets and follow-up requirements.

## Verification

Full suite: **223 passed**, explicit exit status in `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/tests.log`.
Command: `UV_NO_SYNC=1 UV_CACHE_DIR=$PWD/.uv-cache uv run --extra dev pytest -q`.
Dependency download was unavailable (DNS); the isolated venv uses locally copied
reference SDK packages. Its editable path and entry-point shebangs were rewritten
locally. Import readback:

- hai_mcp: `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/src/hai_mcp/__init__.py`
- server: `/Users/samuelfleig/Documents/ChatGPT/HAI/touchid-dialog-labels/src/hai_mcp/server.py`

`git diff --check` passed. No source outside this checkout was changed.

## Sample native reason (formatter output; native UI not yet tested)

Agent: Codex · Session: Touch ID verbessern · Thema: Lesbare Freigabe · Aktion: Nächsten Schritt übernehmen · Änderung: Freigabedialog mit Agent und Session anzeigen

## Limits / open work

Labels are client-provided descriptive context, not authenticated agent identity.
MCP does not expose a human chat title, so callers must pass session/topic.
Old callers still work and see honest not-benannt labels where information is absent.
Prompt text is capped at 360 characters with independent budgets for each field;
full normalized labels remain internally bound. User-provided change excerpts are
not scrubbed of meaningful technical content. Existing one-use/process-local gate,
exact-change binding, denial, timeout and configured fallback policy remain intact.
Parent must complete independent review, optional native UI proof, then commit/push.
Evidence files REPORT.md/tests.log are local review artifacts, not intended staging.
