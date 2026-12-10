# PLAN: hai-mcp Close-Reliability Fix

**Plan-ID:** P-2026-08-18-close-reliability
**Date:** 2026-08-18
**Goal:** Eine echte HAI-Mission über echtes MCP closen — ohne "Not connected", ohne Backfill.

---

## Goal (1 Satz)

Die zwei dokumentierten Close-Reliability-Defekte in hai-mcp so beheben, dass eine in einer frischen Cursor-Chat-Session geöffnete Mission über `hai_close_mission` mit echten Evidence-Pfaden geschlossen wird und Checkpoint + Audit + Pointer-Verhalten ohne manuellen Backfill stimmen.

## Non-Goal

- Keine Pipeline-Promotion (`present_unqualified` → `qualified`) — bleibt separater Slice.
- Kein Live-Ship an Cursor/Claude-Code-Clients — Server-only.
- Keine `beads` / `mcp-agent-mail` / `cao` Integration.
- Keine Änderung an Cursor-Hooks, MCP-Konfiguration, `~/HAI/*`-Schema-Dateien.
- Kein HAI-MACAPP / HAI-TikTok.
- Kein MBP setup-verify.

## Boundaries

**Write-Root:**
- `/Users/samuelfleig/Projects/03_HAI/hai-mcp/src/hai_mcp/mission.py`
- `/Users/samuelfleig/Projects/03_HAI/hai-mcp/tests/test_mission_lifecycle.py`
- Neue Test-Datei optional: `tests/test_close_idempotency.py`

**Read-only:**
- `/Users/samuelfleig/Projects/03_HAI/hai-mcp/src/hai_mcp/state.py`
- `/Users/samuelfleig/Projects/03_HAI/hai-mcp/src/hai_mcp/server.py`
- `~/.hai/missions/` (Inspect only)
- `~/Projects/03_HAI/fails/000{6,7,8,…}*.{md,json}`
- `~/Projects/03_HAI/LOGBUCH.md`

**Verboten:**
- Schreibzugriff auf `~/.hai/missions/*` ohne laufende Mission (kein Direct-Write).
- Schreibzugriff auf `~/HAI/*.json` (Contract-Schemas sind unveränderlich in diesem Slice).
- Secrets, Tokens, API-Keys lesen oder schreiben.

---

## Root-Cause-Analyse (zwei Bugs)

### Bug A — Pointer-Wipe beim Close (server-side, definitiv, dokumentiert)

`src/hai_mcp/mission.py:1487` (im `closure == "abandoned"`-Branch) und
`src/hai_mcp/mission.py:1570` (im `closure == "completed"`-Branch) rufen beide
**unbedingt** `self.save_active_pointer(None, "none")`.

Folge: Wenn zwei Missionen parallel aktiv sind und eine andere als die gepointete
geschlossen wird, wird der Focus-Pointer auf `none` gewischt. Der
`.cursor/hooks/hai-before-shell.py` liest den Pointer als Session-Lease; ist er
`none`, blockiert er alle mutierenden Shells der rechtmäßig aktiven Mission. Fail
0008 dokumentiert das konkret für 2026-08-09, Fail 0007 (Dispatch-Blockaden bei
Harness-Ausfall) hat denselben Mit-Verursacher.

Belegstellen:
- `~/Projects/03_HAI/fails/0008-active-mission-pointer-wipe.md` (root-fix noch offen)
- `~/Projects/03_HAI/fails/0007-dispatch-blockiert-bei-harness-ausfall.md`
- `mission.py:1487` und `mission.py:1570` (Quellcode)

### Bug B — Cursor-Stdio-Transport "ready but Not connected" (client-side, transient)

Cursor's `CallMcpTool` antwortet `Not connected`, während `GetMcpTools` / `agent
mcp list` den Server als `ready` meldet und das Tool-Schema vollständig lädt.
Dokumentiert in:
- `fails/0006-hai-mcp-not-connected-mbp-verify-close.md`
- `fails/0010-hai-mcp-callmcp-not-connected-after-cli-reload.json`
- `fails/0011-hai-mcp-not-connected-worker-pool-close.md`

Die beiden letzten Fails wurden bereits via `ControlPlane_API_uv_run`-Backfill
gelöst. Workaround in Cursor: "Developer: Reload Window" oder neuer Chat.

Server-seitig können wir das nicht fixen — es ist ein Cursor/MCP-Runtime-
Verhalten. Aber wir können einen **Health-Probe** bereitstellen, damit der
Agent vor jedem Close einen `hai_health()`-Ping macht und einen Reload-Hinweis
gibt, statt ins "Not connected" zu laufen.

---

## Slices

### S1 — Root-Cause präzise nachzeichnen (Diagnose, ~30 min, read-only)

**DoD:** Dokument `Projek-Managment/EVIDENCE_POINTER_LIFECYCLE_2026-08-18.md`
existiert mit:
- Vollständiger Liste aller `save_active_pointer`-Call-Sites in `mission.py`
  (gefunden via `rg save_active_pointer src/`).
- Lebenszyklus-Diagramm: Open → (parallel Opens) → Close → was passiert mit
  Pointer.
- Konkrete Diff-Spec für S3 (welche Zeilen, welche Bedingungen).

### S2 — Regression-Tests schreiben (TDD rot, ~1 h)

**DoD:** In `tests/test_mission_lifecycle.py` zwei neue Tests, beide
initial **rot**:

1. `test_close_other_active_mission_repoints_pointer`
   - Precondition: Mission A (gepointet) und Mission B beide aktiv.
   - Action: B completed closen.
   - Assert: Pointer zeigt auf A.

2. `test_close_focused_mission_clears_pointer`
   - Precondition: Nur Mission A aktiv, gepointet.
   - Action: A completed closen.
   - Assert: Pointer ist `none`.

Test-Run: `pytest tests/test_mission_lifecycle.py -k pointer` → beide rot.

### S3 — Bug A fix implementieren (TDD grün, ~1 h)

**DoD:** Beide Tests aus S2 grün. Weitere Tests in der Datei müssen grün
bleiben (kein Regress).

Implementierung: In `mission.py:1487` und `mission.py:1570` den Aufruf ersetzen
durch:
```python
current = self.load_active_pointer().get("mission_id")
if current == mission_id or current is None:
    self.save_active_pointer(None, "none")
else:
    # Repoint to another active mission, prefer oldest-by-open-time.
    other = next(
        (mid for mid, m in self._active_mission_ids_by_open_time()
         if mid != mission_id),
        None,
    )
    self.save_active_pointer(other, "active")
```
(neue Hilfsfunktion `_active_mission_ids_by_open_time` in `mission.py` oder
`state.py` nach Ermessen, abtestbar, deterministisch — mtime-Order oder
`mission.json["opened_at"]`-Order.)

Test-Run: `pytest tests/test_mission_lifecycle.py` → alle grün.

### S4 — Close-Idempotenz (Safety, ~1 h)

**DoD:** Neuer Test `test_close_mission_is_idempotent` in
`tests/test_close_idempotency.py`:
- Mission completed closen.
- Zweiter Close-Aufruf mit gleichen Parametern → `ok: True`, `status: "completed"`
  (idempotent), **kein** neuer Audit-Event, **keine** neuen Side-Effects.

Implementierung: In `close_mission` am Anfang prüfen, ob `meta["status"]`
bereits im Zielzustand ist; bei `abandoned` mit `owner_ack=true` ebenfalls
akzeptieren. Frühe Rückgabe mit `{"ok": True, "status": "already_closed",
"mission_id": ..., "audit_event_id": None}` (oder ähnlich).

Schutz: Doppelte Audit-Events und doppelte Pointer-Operationen vermeiden.

### S5 — `hai_health()` Probe (Server-side Vorbereitung, ~30 min)

**DoD:** Tool `hai_health` existiert und liefert:
```json
{
  "ok": true,
  "server_pid": <int>,
  "uptime_seconds": <int>,
  "missions_dir_writable": true,
  "last_close_at": "<iso>" | null,
  "pointer_state": {"mission_id": ..., "status": ...}
}
```

Test: `tests/test_health_probe.py` — Tool liefert gültige Antwort, Felder
vorhanden, `missions_dir_writable=true` in Test-Environment.

**Hinweis:** Das ist **Vorbereitung**. Der eigentliche Client-Workaround
("vor jedem Close `hai_health` pingen") ist **nicht** Teil dieses Slices — der
Owner wählt, ob/wie der Hinweis in Agent-Prompts eingebaut wird.

### S6 — End-to-End Close (Owner Gate, ~1 h, erfordert Samuel)

**DoD:** Das ist die **einzige** Akzeptanz-Bedingung für den ganzen Plan.

1. Frischer Cursor-Chat.
2. Über hai-mcp eine echte Mission öffnen (`hai_open_mission` mit Objective
   "verify close reliability fix", Artifact, done_criteria).
3. Eine Session authorisieren (`hai_authorize_session`).
4. Eine kleine, messbare Arbeit tun (z. B. Test grün laufen lassen und
   Pfad-Evidence nehmen).
5. Mission closen via `hai_close_mission(completed)` mit echten
   Evidence-Pfaden.
6. Verifikation:
   - `~/.hai/history/checkpoints/<ts>/` existiert.
   - `missions/<mid>/mission.json["status"] == "completed"`.
   - Audit-Log hat genau einen `mission_completed`-Event.
   - Pointer zeigt korrekt (auf verbliebene aktive Mission oder `none`).

**S6 ist BLOCKED bis S1–S5 grün.**

---

## Stop-Kriterien

- S6 schlägt **2× in Folge** fehl → STOP. Neuer Fail-Record in
  `~/Projects/03_HAI/fails/00XX-*.md` mit voller Evidenz. Zurück zum Owner.
- Eine Slices bricht **> 1 unzusammenhängenden Test** → STOP. Diagnose zuerst.
- S3 macht S2 nicht grün → STOP. Root-Cause-Analyse in S1 war falsch.
- Beliebiger Worker sieht einen Unrelated-Bug → in `fails/` loggen, **nicht**
  in diesem Slice fixen.

---

## Rollback

Jeder Slice ist einzelner Commit (`git -C hai-mcp add -p && git commit -m
"slice:S{n} <title>"`). Rollback = `git revert <sha>`. Keine Migration nötig.

---

## Geschätzter Aufwand

| Slice | Aufwand | Blocking? |
|---|---|---|
| S1 Diagnose | 30 min | Voraussetzung für S2, S3 |
| S2 Tests rot | 1 h | Voraussetzung für S3 |
| S3 Fix Bug A | 1 h | Voraussetzung für S6 |
| S4 Idempotenz | 1 h | Parallel zu S3 möglich |
| S5 Health-Probe | 30 min | Parallel zu S3/S4 möglich |
| S6 E2E Owner Gate | 1 h | Voraussetzung für Plan-Accept |

Total ~5 h Engineering + 1 h Owner. Ein Tag, fokussiert.

---

## Risk-Register

| Risk | Mitigation |
|---|---|
| Pointer-Repoint-Semantik mehrdeutig | S1 klärt; S2-Tests definieren Erwartung explizit. |
| `_active_mission_ids_by_open_time` hat keine Quelle | `mission.json["opened_at"]` ist bereits da (Fail 0008 zeigt es). |
| Cursor-Reload-Window-Workaround ändert sich | S5 liefert Health-Probe; Owner entscheidet ob/wie Prompt angepasst wird. |
| S6-Bedingung "echte Mission" zu vage | Objective + Artifact + done_criteria sind explizit; Slice ist messbar. |
| Concurrency: Zwei S3-Commits kollidieren | Worker = 1, max 1 Reader parallel; HAI-Protokoll. |

---

## Verifikation nach Plan-Abschluss

`bash /Users/samuelfleig/Projects/03_HAI/MBP_HAI_MIGRATION/03_SKRIPTE/bootstrap-mbp.sh verify` zeigt weiter die alten Setup-Fails (unrelated). Hai-mcp-Verifikation ist **`pytest tests/` und S6 Owner Gate**. Nächster Plan-acceptance-Gate nach S6.

## Beleg-Pfade (für `~/Projects/00_AKTUELL/EVIDENCE_*`)

- `~/Projects/03_HAI/hai-mcp/Projek-Managment/PLAN_close_reliability_2026-08-18.md` (dieses Dokument)
- `~/Projects/03_HAI/hai-mcp/Projek-Managment/EVIDENCE_POINTER_LIFECYCLE_2026-08-18.md` (S1-Output)
- Diff-Commits pro Slice: `git -C hai-mcp log --oneline -10`
- S6: `~/.hai/history/checkpoints/<ts>/`, `~/.hai/missions/<mid>/mission.json`, `~/.hai/audit.jsonl`
- Reviewer-Reports: `~/Projects/03_HAI/hai-mcp/Projek-Managment/REVIEW_<subagent>_2026-08-18.md`

---

## Sign-off (Owner Gate)

- [ ] S1–S5 grün in `pytest tests/`
- [ ] S6 Owner Gate bestätigt eine echte Close-Pipeline
- [ ] Keine Regress in den 139 vorhandenen Tests
- [ ] Plan-Acceptance-Gate Verdict: `ACCEPT` → nächste Promotion-Stufe