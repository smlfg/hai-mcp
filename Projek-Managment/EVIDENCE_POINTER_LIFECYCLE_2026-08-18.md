# EVIDENCE: active_mission Pointer Lifecycle (S1)

**Mission:** `M-20260818T175322-1d97a976`  
**Date:** 2026-08-18  
**Plan:** `PLAN_close_reliability_2026-08-18.md`  
**Fail:** `03_HAI/fails/0008-active-mission-pointer-wipe.md`

## Hypotheses (debug session 25fb13)

| ID | Hypothesis | Result |
| --- | --- | --- |
| A | `save_active_pointer(None,"none")` auf Close läuft immer, unabhängig vom aktuellen Pointer | **CONFIRMED** |
| B | Close von Mission B bei Pointer=A setzt Pointer auf `none`, während A `active` bleibt | **CONFIRMED** |
| C | Zwei Opens sind erlaubt; letzter Open setzt Pointer auf B; Force-Pointer auf A + Close B reproduziert Fail 0008 | **CONFIRMED** |
| D | Lane-Drift (`ACTIVE_PROJECTS.md` vs `hai_status`) kommt vomselben Pointer-Bug | **REJECTED** — separates Dual-SoT: `~/.hai/ACTIVE_CONTEXT.json` vs `~/Control/ACTIVE_PROJECTS.md` / `~/HAI/ACTIVE_CONTEXT.json` |

## Call-Sites `save_active_pointer` in `mission.py`

| Line (approx) | Context | Behavior |
| --- | --- | --- |
| `save_active_pointer` def | writer | schreibt `active_mission.json` |
| ~362 | `open_mission` | setzt Pointer auf **neue** Mission (`active`) |
| ~1487 | `close_mission` abandoned | **unbedingt** `None` / `none` |
| ~1570 | `close_mission` completed | **unbedingt** `None` / `none` |

Keine weiteren Call-Sites (`rg save_active_pointer src/`).

## Lifecycle (beobachtet)

```
Open A  → pointer = A
Open B  → pointer = B
Force pointer → A
Close B (abandon) → pointer = none   ← BUG
Mission A status bleibt active
```

## Runtime Repro (isolated `HAI_HOME`)

Script: `uv run python` gegen temp home (kein Live-`~/.hai`-Mutate außer MCP-Mission).

Ergebnis:

```json
{
  "close_ok": true,
  "close_status": "abandoned",
  "pointer_after": {"mission_id": null, "status": "none"},
  "mission_a_status": "active",
  "bug_confirmed": true
}
```

Debug-Log: `/Users/samuelfleig/Projects/03_HAI/.cursor/debug-25fb13.log`  
Schlüsselzeilen:

- `close_abandoned` / `wipes_other_focus: true`
- `after close B` / `bug_confirmed: true`

## Diff-Spec für S3 (noch NICHT implementiert)

Ersetze in abandoned- und completed-Branches den unbedingten Wipe durch:

```python
current = self.load_active_pointer().get("mission_id")
if current == mission_id or current is None:
    self.save_active_pointer(None, "none")
else:
    other = next(
        (mid for mid in self._active_mission_ids_by_open_time() if mid != mission_id),
        None,
    )
    if other is None:
        self.save_active_pointer(None, "none")
    else:
        self.save_active_pointer(other, "active")
```

Neue Hilfsfunktion `_active_mission_ids_by_open_time()` — deterministisch nach `mission.json["created_at"]` (älteste zuerst).

Regression (S2, rot vor Fix):

1. `test_close_other_active_mission_repoints_pointer`
2. `test_close_focused_mission_clears_pointer`

## Gate-Hinweis

`Projek-Managment/PLAN_VALIDATION_REPORT.md` hat Verdict `ACCEPT` für den **Verified-Store**-Plan, **nicht** für `PLAN_close_reliability`.  
S3/S4/S5 Build ist fail-closed **BLOCKED** bis Plan-Validator `ACCEPT` für Close-Reliability.

## Genau ein Next Step

Owner/Validator: `PLAN_VALIDATION_REPORT.md` für `PLAN_close_reliability_2026-08-18.md` mit Verdict `ACCEPT` — dann S2 (rote Tests) → S3 (Fix).
