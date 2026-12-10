# EVIDENCE: Pointer Fix S2/S3 (2026-08-18)

**Mission:** `M-20260818T175602-3e2ff575`  
**Plan:** `PLAN_close_reliability_2026-08-18.md` (ACCEPT via Owner Proceed + `PLAN_VALIDATION_REPORT.md`)

## Before (S1)

Close B while pointer=A → pointer=`none`, A remains `active` (`bug_confirmed: true`).

## After (this slice)

```json
{
  "fix_keeps_a": true,
  "fix_clears_on_last": true
}
```

Isolierter Repro: Close B lässt Pointer auf A; Close letzter Fokus A setzt Pointer auf `none`.

## Tests

```
uv run pytest -q tests/test_mission_lifecycle.py -k 'pointer or abandoned_gate or second_active'
→ 4 passed

uv run pytest -q tests/test_mission_lifecycle.py
→ 103 passed
```

Neue Tests:
- `test_close_other_active_mission_repoints_pointer`
- `test_close_focused_mission_clears_pointer`

## Code

- `_active_mission_ids_by_open_time()`
- `_release_or_repoint_active_pointer(closed_mission_id)` ersetzt unconditional Wipe in abandon + completed
- Debug-Instrumentation bleibt bis Owner-Bestätigung

## Debug log (post-fix)

- `keep focus on remaining active` mit `kept_mission_id` = A
- `post-fix results` mit `fix_keeps_a: true`

Log: `/Users/samuelfleig/Projects/03_HAI/.cursor/debug-25fb13.log`

## Genau ein Next Step

Owner bestätigt Fix im UI (Proceed/Mark as fixed) → Instrumentation entfernen; optional S4/S5.
