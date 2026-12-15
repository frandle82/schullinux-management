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

## T3 Code – verbindliche Entwicklungsumgebung
T3 Code ist die bevorzugte Oberfläche für dieses Projekt. Wenn das Repository noch nicht lokal vorhanden ist, zuerst GitHub-Authentifizierung und Zielverzeichnis prüfen und `git clone https://github.com/frandle82/schullinux-management.git` ausführen. Bestehende Arbeitsverzeichnisse nicht überschreiben. Danach im Repository arbeiten und CLAUDE.md sowie docs/ lesen. Diese Datei kann erst nach dem Klonen automatisch gelesen werden.

### Laufzeit und Agentensteuerung
- Bevorzugter Provider: Claude Code; Hauptagent Sonnet Medium, überwachte Berechtigungen. Tatsächliche Provider-, Modell-, Effort- und Delegationsunterstützung in T3 Code prüfen, nicht voraussetzen.
- Vor der ersten Aufgabe Skill-Preflight gemäß docs/SKILL_PREFLIGHT.md durchführen: REA, Graphify, Projekt-Skills und alle neun Subagenten auf tatsächliche Aktivierbarkeit prüfen. Fehlende Skills aus verifizierten Originalquellen vorbereiten; Installationsfreigaben beachten.
- Native Claude-Code-Subagenten gemäß docs/AGENT_ROUTING.md bevorzugen. Haiku Low für begrenzte Recherche, Opus High für komplexe Architektur und unabhängige Sicherheitsprüfung, Sonnet High für Frontend und Deployment, Sonnet Medium für Backend, Veyon, QA und Release-Prüfung.
- Native T3-Code-Delegation an andere Modelle oder Provider nur bei nachgewiesener Unterstützung und konkretem Nutzen verwenden. Optional unabhängiger Codex-Review. Keine Modellwechsel vortäuschen; bei fehlender Delegation Aufgaben sequenziell bearbeiten und Einschränkung melden.
- REA vor jeder UI-Implementierung verbindlich aktivieren; ohne verifizierten Original-Skill keine UI-Implementierung. Graphify für Architektur und Abhängigkeiten verwenden, sofern verfügbar; sonst dokumentierte Quellcodeanalyse.
- Maximal drei gleichzeitig arbeitende Subagenten; nur unabhängige Aufgaben parallelisieren. Keine parallelen Schreibzugriffe auf dieselbe Datei. Separate Git-Worktrees für parallele Implementierungen nur nach Freigabe. Hauptagent verantwortet Integration, Tests und Dokumentation.

### Entwicklungsauftrag
Aktuellen Entwicklungsstand, Branches, docs/CURRENT_STATE.md, docs/HANDOVER.md und docs/ROADMAP.md prüfen. Offene Aufgaben versionsbezogen abarbeiten, beginnend mit der ersten tatsächlich noch offenen Entwicklungsphase. Abnahmekriterien, API-Verträge, Dateiverantwortung und Regressionstests vor Implementierung festlegen. Unabhängige Qualitäts- und Sicherheitsprüfung entsprechend Risiko durchführen. Eigenständig und zielgerichtet arbeiten, unnötige Zwischenberichte und doppelte Analysen vermeiden; tatsächliche Blocker und Freigabebedarf melden. Bestehende Daten und Produktionskonfiguration erhalten. Keine Veröffentlichung, produktive Installation oder nicht freigegebene Git-Schreiboperation.
