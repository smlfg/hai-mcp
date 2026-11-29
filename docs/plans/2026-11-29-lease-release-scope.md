# Slice: Lease-Freigabe pro Session (Issue #25)

> Kontext: BRUEGGEN-Einsatz am 16.11. mit 4 Codex-Panes und einem Meta-Orchestrator.
> Ein Pane räumte beim Aufräumen auf und beendete 5 Leases, darunter fremde — der aktive
> Writer eines anderen Panes bekam dadurch `lease_revoked`.

## Befund (vor dem Fix)

`hai_stop` war der einzige Revocation-Pfad **ohne** Owner-Gate: `state.py:stop_day()`
rief `revoke_all_sessions(mission_id, reason)` und beendete damit alle aktiven
Leases der aktiven Mission — auch die fremder Sessions. `revoke_all_sessions`
kennt die aufrufende Session nicht; `stop_day` hatte keinen `session_id`.

Die übrigen Revocation-Pfade sind bereits owner-gated: `hai_recontract`,
`hai_close_mission` (abandoned/completed). Systemgetriebene Revocation-Pfade wie
`capacity_window_ended` gibt es in diesem Stand nicht.

## Ziel

Eine Session darf nur ihre eigenen Leases freigeben. Fremde Leases beenden darf nur
der Owner (owner-gated).

## Umsetzung

1. `MissionEngine.release_session(session_id, reason)` beendet genau eine Lease
   (`mission.py`). Fremde Leases werden nie angefasst; der Audit-Event
   `session_released` hält Mission, Session und Grund fest.
2. `hai_stop` bekommt `session_id`:
   - **mit** `session_id` → nur diese Lease endet, kein Owner-Gate.
   - **ohne** `session_id` → alle aktiven Leases enden. Das berührt fremde Leases
     und ist deshalb owner-gated (Nonce-Code / Touch ID; `ack_legacy`:
     `owner_ack=true` + `reason`). Neue Gate-Action `stop_day`.
3. `stop_day` prüft den Store (`assert_under`) **vor** der Lease-Mutation: ein
   Stop-Record, der aus `HAI_HOME` hinausführt, darf keinen halb angewandten
   Zustand hinterlassen.
4. `lease_scope` (`own_session` | `all_sessions`) steht im Stop-Record und in der
   Tool-Antwort.

Bewusst unverändert: `hai_recontract` und `hai_close_mission` beenden weiter alle
Leases ihrer Mission (durch den Contract bereits owner-gated).

## Akzeptanz

- Pane A ruft `hai_stop` mit eigener `session_id` → nur die Lease von Pane A endet;
  die Lease von Pane B bleibt `active` und bleibt benutzbar.
- `hai_stop` ohne `session_id`, solange fremde Leases aktiv sind →
  `owner_gate_required` / `pending_owner_code`, **keine** Lease wird beendet.
  Erst nach dem Owner-Code enden alle.
- Unbekannte Session-Id → `invalid_args`, keine Lease wird beendet.

## Tests

- `tests/test_flow_tools.py`: eigene Lease freigeben, fremde Leases brauchen den
  Owner, unbekannte Session-Id.
- `tests/test_owner_nonce_gate.py`: eigene Lease ohne Owner-Code; Bulk-Stop nur mit
  Code.

## Verifikation

```bash
uv run pytest -q
```
