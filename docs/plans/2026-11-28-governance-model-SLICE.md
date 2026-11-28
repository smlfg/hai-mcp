# Build-Plan: Governance-Model (Slice — Issue #38)

> Erstellt 2026-11-28. Status: umgesetzt in diesem Slice, offen für Samuel:
> die Validierungsfragen selbst (siehe "Offene Fragen").

## Ausgangslage

Issue #38 stellt drei Fragen an das Projekt:

1. **Governance Overhead** — Warum genau eine Mission? Warum 80 Zeilen? Sind die Schwellen
   empirisch begründet oder subjektive Regeln des Entwicklers?
2. **Enforcement Gap** — Was passiert, wenn der Agent HAI-MCP einfach nicht aufruft?
3. **Empirical Validation** — Die laut README 203 bestandenen Tests beweisen technische
   Eigenschaften, nicht menschliche Outcomes.

Antworten gab es nur implizit (README-Limitierungen, TOOL_CONTRACT). Die Schwellen waren im
Code verstreut, ihre Begründung nirgends dokumentiert, und die README nannte eine
Testanzahl (203), die längst überholt war.

## Ziel

Eine ehrliche, prüfbare Antwort, die nicht mehr behauptet als belegt:

- Die Schwellen sind als Design-Heuristiken ausgewiesen, nicht als gemessene Optima.
- Der Enforcement-Gap ist explizit benannt: HAI-MCP ist ein *advisory control plane*,
  keine Sandbox.
- Der Evidenzstand ist offengelegt: Tests zeigen Implementierungseigenschaften, keine
  menschlichen Outcomes.

## Betroffene Dateien

- `src/hai_mcp/governance.py` (neu): Schwellen, Enforcement-Grenze, Overhead, Evidenzstand.
  Rein deskriptiv — kein I/O, kein State, keine Modellaufrufe.
- `src/hai_mcp/mission.py`: `MAX_LEASE_MINUTES` und `DEFAULT_MAX_PARALLEL_SESSIONS` als
  benannte Konstanten (bisher Inline-Literale), damit Doku und Code dieselbe Quelle nennen.
- `src/hai_mcp/state.py`: `hai_health` veröffentlicht `governance` (additiv; bestehende
  Felder unverändert).
- `src/hai_mcp/server.py`: `hai_health`-Docstring nennt den Governance-Block.
- `docs/GOVERNANCE_MODEL.md` (neu): die drei Antworten im Detail.
- `tests/test_governance_model.py` (neu): Vertrag zwischen Modell, Code und Doku.
- `README.md`: Link auf das Governance-Model, Qualifizierung der Test-Claims,
  Wegfall der veralteten Testanzahl, neue Limitation "Advisory, not a sandbox".

## Nicht im Scope (bewusst offen gelassen)

- **Kein Diff-Size-Gate.** "80 Zeilen" ist derzeit kein Feld im Contract und der Server
  misst keinen Diff. Ein Server-Gate dafür wäre ein Contract-Slice (neues Feld, fail-closed
  Check, Plan) — nicht Teil dieses Slices.
- **Keine Change-Control-Policy** (MCP-Client-Allowlist, Sandbox, CI-Gate). Das Repo
  dokumentiert sie als das, was Enforcement wirklich erzeugt; es implementiert sie nicht.
- **Keine Human-Studie.** Der Validierungsbedarf (präregistrierte A/B-Studie, Outcome-Metriken
  wie Time-to-detect-drift) ist beschrieben, aber nicht durchführbar im Repo.

## Verifikation

```bash
uv run python -m pytest -q tests/test_governance_model.py
uv run python -m pytest -q
uv run python -m compileall -q src tests
```

## Akzeptanzkriterien

- Jede dokumentierte Schwelle ist im Code referenziert und im Test verhaltensgeprüft
  (eine Mission, Lane-Cap, Parallel-Sessions, Lease-Cap, Distill-Kardinalität).
- `hai_health` nennt `mode: advisory_control_plane` und
  `enforced_without_server_calls: false`.
- `docs/GOVERNANCE_MODEL.md` nennt exakt die Schwellen des Modells (Test schlägt fehl,
  wenn sich eine Schwelle im Code ändert und die Doku nicht nachzieht).
- README verlinkt das Governance-Model und nennt keine veraltete Testanzahl mehr.
- Alle bisherigen Happy Paths und Owner-Gates bleiben grün; keine Toolnamen, Schemata,
  Config-Keys oder Gates geändert.

## Offene Fragen für Samuel

1. Soll "80 Zeilen pro Schritt" überhaupt serverseitig werden? Falls ja: neues
   Contract-Feld plus fail-closed Check — neuer Slice.
2. Welche Overhead-Metrik soll künftig gemessen werden (Tool-Calls pro Mission,
   Owner-Interaktionen pro Mission), damit die Governance-Kosten sichtbar werden?
3. Welche Outcome-Metriken zählen für die Validierung: Time-to-detect-drift,
   Owner-Interventionen, Evidence-Quote, Trust-Kalibrierung?
