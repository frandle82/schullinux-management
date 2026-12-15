# SchulLinux – gemeinsame Agentenregeln

## Verbindlicher Sitzungsstart
Vor der ersten fachlichen Anfrage die Skill-Prüfung gemäß `docs/SKILL_PREFLIGHT.md` durchführen. REA ist für UI-Arbeit verbindlich; ohne verifizierten Original-Skill keine UI-Implementierung. Fehlende Skills und Installationsbedarf ausdrücklich melden.
Gilt für Claude Code, Codex, Gemini/Antigravity und Menschen. Kommunikation mit Andreas auf Deutsch.
- Vor Änderungen: git status --short --branch, git worktree list, git rev-parse HEAD; Repository frandle82/schullinux-management verifizieren. Fremde Änderungen erhalten; bei Konflikten stoppen. Separate Worktrees für parallele Agenten.
- Keine destruktiven Git-Befehle, keine ungefragten Commits, Pushes, Tags, Releases oder Produktionsinstallationen. Explizite Freigabe je Aktion; keine Sicherheitskontrollen umgehen.
- Lies docs/PROJECT_CONTEXT.md, CURRENT_STATE.md, HANDOVER.md, TESTING.md und betroffene Quellen. Kleinste vollständige Änderung, Regressionstest, Diff-Review, ehrlicher Testbericht. Conventional Commits. Nach wesentlichen Änderungen Status/Handover aktualisieren; Entscheidungen dokumentieren.
- Produktionsdaten, Passwörter, private Schlüssel, Sitzungen, Schülerdateien und personenbezogene Daten niemals ins Repository oder in Agentenlogs.
- Architekturgrenzen: Browser → Nginx HTTPS 8443 → WSGI localhost:8000 → zentrale Veyon-WebAPI localhost:11080/api/v1. Schlüsselname users. Keine WebAPI auf Clients voraussetzen. Bestehende TLS-Dateien, SQLite, IDs, Rollen und Konfiguration erhalten. Keine ungeprüften Feature-UUIDs.
- Schülerprofil-Reset vor LightDM; SFTP-Chroot und Dateisynchronisation sind getrennte Sicherheitsgrenzen. Keine privilegierten Kopien über schülerkontrollierte Symlinks; keine stillen Löschungen von Abgaben.
- Graphify: wenn offizieller allgemeiner Skill verfügbar, vor funktionalen Änderungen Graph/HEAD/Worktree prüfen, Abhängigkeiten und Tests analysieren, nach logischen Patches aktualisieren. Ergebnisse im Quellcode verifizieren. Ohne Graphify direkte Quellcodeanalyse und Hinweis. Keine globale Installation ohne Zustimmung.
- Releases nur stabile MAJOR.MINOR.PATCH, zweiphasig gemäß docs/RELEASING.md. Vorbereitung ist keine Veröffentlichung.

## Agentenkoordination
Verbindliche Aufgabenverteilung, Modellwahl, Dateiverantwortung, Parallelisierung und Review-Gates: `docs/AGENT_ROUTING.md`. Keine parallelen Schreibzugriffe auf dieselbe Datei.
