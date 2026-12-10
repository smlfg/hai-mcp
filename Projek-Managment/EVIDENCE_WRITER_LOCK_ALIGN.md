# EVIDENCE — Writer-Lock Align (single_writer_non_consumptive)

**Mission:** `M-20260819T154955-5ae1026d`
**Session:** `S-20260819T155003-d977971c` (writer, cursor-main-kimi-k3)
**Datum:** 2026-08-19
**Plan:** `PLAN_WRITER_LOCK_ALIGN.md` — ACCEPT via `PLAN_VALIDATION_REPORT.md` (Attempt 1/2)
**Plan-Council:** `workbench/plan-council/out/grade-PLAN_WRITER_LOCK_ALIGN-score_ok-20260819T135117Z.json` — SCORE_OK 0.835 ≥ 0.75
**Owner-Entscheid:** Live ist Kanon — genau ein Writer global (Chat 2026-08-19 ~15:50)

## Zusätzlich in diesem Lauf

Pointer-Fix-Cleanup: Debug-Instrumentation (4 Blöcke, `debug-25fb13.log`) aus
`src/hai_mcp/mission.py` entfernt nach Owner-Bestätigung. `tests/test_mission_lifecycle.py`: 103 passed.

## Was geändert wurde

| Datei | Änderung |
|---|---|
| `src/hai_mcp/mission.py` | `writer_lock_status()` → `mode: "single_writer_non_consumptive"`, `active_writer_session_id`/`active_writer_mission_id`/`holder`; Capacity-Felder entfernt. Writer-Admission: atomic 1-Writer-Check unter `mission_state_lock`, Denial `writer_lock_held` mit Holder-ID (keine fremden Write-Pfade). Learning-Gate raus. `_scope_conflict` entfernt (ungenutzt). Lease-Record: `writer_lock: "held"|"not_applicable"`. |
| `src/hai_mcp/state.py` | `stop_day` Default = record-only (`revoked_sessions: []`, `revocation_scope: "none"`). Ausnahme-Pfad: `revoke_leases=True` + literal `owner_ack is True`, sonst fail-closed `owner_gate_required` ohne jede Revokation. |
| `tests/test_learning_credits.py` | `test_writer_authorization_is_non_consumptive_and_single_writer`; Reader-Test auf Mode + `not_applicable`; Race-Test auf `writer_lock_held`; neu: `test_expired_writer_frees_the_single_writer_lock`. |
| `tests/test_mission_lifecycle.py` | `test_second_writer_is_denied_by_single_writer_lock` (ersetzt Scope-Conflict-Test); neu: `test_recontract_frees_the_writer_lock_for_the_new_version`. |
| `tests/test_flow_tools.py` | `test_stop_seals_day…` auf record-only; neu: `test_stop_day_revocation_requires_literal_owner_ack` (1/"true"/None → deny; bare `owner_ack=True` ohne Request → record-only; `True`+`True` → revokes). |
| `tests/test_worker_capacity.py` | Capacity-Ära-Tests auf Kanon umgeschrieben: disjoint/nested scopes → `writer_lock_held`; Learning-Blocks und Suspension admit KEINEN zweiten Writer mehr. Ledger-Floor-Tests (`worker_capacity()` wirft nie) bleiben. |
| `docs/TOOL_CONTRACT.md`, `README.md`, `CONTEXT.md` | Kanonischer Mode, Day-Stop record-only, Learning nicht-gating, Credit als historical markiert. |

## Test-Matrix (aus Plan) — Ergebnisse

| Case | Erwartet | Ergebnis |
|---|---|---|
| First writer | granted, `writer_lock: "held"`, kein Learning-Spend | PASS |
| Parallel readers | granted bei gehaltenem Writer, `not_applicable` | PASS |
| Second writer | denied `writer_lock_held`, Holder-ID, keine Fremd-Pfade | PASS |
| Same request retry | Original-Lease, `idempotent_replay: true` | PASS (bestehend) |
| Recontract handoff | literal owner_ack revoked alten Writer; neue Version erwirbt Lock | PASS (neu) |
| Corrupt learning state | Status-Fehler, aber kein Gate für Writer/Reader | PASS (bestehend) |
| Default day stop | Record only, keine Revokation | PASS |
| Exceptional day stop | nur literal `owner_ack is True` + expliziter Request; Rest fail-closed | PASS |

## Kommandos (temp HAI_HOME, live ~/.hai unberührt)

```sh
temp_hai_home=/var/folders/cp/51bmm8v964s4mtd3ydyys65m0000gn/T/tmp.C8CKhiTO7C
HAI_HOME="$temp_hai_home" uv run pytest -q tests/test_learning_credits.py tests/test_mission_lifecycle.py tests/test_flow_tools.py
→ 135 passed

HAI_HOME="$temp_hai_home" uv run pytest -q
→ 185 passed
```

Temp-Verzeichnis bleibt zur Inspektion bestehen (nicht autorisiert zu löschen).
Live `~/.hai` wurde nie als Ziel verwendet — alle Läufe mit `HAI_HOME`-Override auf temp.

## Nicht angefasst (Non-Goals eingehalten)

- `src/hai_mcp/server.py` — öffentliche `hai_stop`-Route ohne owner_ack-Arg → nur record-only Pfad erreichbar.
- Vorbestandene, nicht-committete Änderungen in `config.py`, `server.py`, `storage.py` (29 Zeilen, aus früherer Lane) — unverändert gelassen.
- Kein Commit, kein Push, keine `~/.hai`-Mutation.

## Genau ein Next Step

Owner reviewed den Diff; bei Freigabe Commit durch Owner-Entscheid. Der laufende
MCP-Server läuft noch auf Alt-Stand — bei nächstem Reload meldet `hai_status.writer_lock`
den Mode aus dem Code, der jetzt dem Live-Kanon entspricht (`single_writer_non_consumptive`).
