# INTENT — hai-mcp

## Wofür hai-mcp da ist

Control Plane für Agenten-Arbeit in diesem Stack. Ein Server, der dafür sorgt, dass jeder Chat — egal welcher Host — mit demselben kanonischen Stand arbeitet statt blind zu starten.

Konkret:

- Missionen mit versioniertem Contract (objective, artifact, done_criteria, non_goals, constraints). Eine aktive Mission global.
- Session-Leases mit Rolle, Capabilities, Write-Scope und Ablaufzeit (`hai_authorize_session`).
- Writer-Lock / Worker-Kapazität, damit parallele Sessions sich nicht überschreiben.
- Kanonischer nächster Schritt pro Projekt (`Projek-Managment/NEXT_STEP.md`), lesbar über `hai_get_next_step`.
- Checkpoints, Parken (Inbox / Park-Items), Drift-Check (`hai_check_activity`), Recovery-Hinweis (`hai_recover`).
- Abschluss nur gegen verifizierte Evidenz je Kriterium (`hai_close_mission`, `hai_proof`) — keine Chat-Behauptungen.

## Was ausdrücklich nicht dazugehört

- Kein UI, kein Scheduler, keine neue Architektur-Ebene.
- Keine Modell-/LLM-Aufrufe im Server (`model_calls: false` ist Teil des Designs).
- Keine Fachlogik der gesteuerten Projekte — hai-mcp steuert den Prozess, nicht den Inhalt.
- Kein genereller Task-Tracker: was nicht Mission, Lease, Checkpoint oder Park-Item ist, gehört nicht hierhin.
- Kein Deploy-/Release-Werkzeug.
