# Claude Code – SchulLinux

## Verbindlicher Sitzungsstart
Vor der ersten fachlichen Anfrage die Skill-Prüfung gemäß `docs/SKILL_PREFLIGHT.md` durchführen. REA ist für UI-Arbeit verbindlich; ohne verifizierten Original-Skill keine UI-Implementierung. Fehlende Skills und Installationsbedarf ausdrücklich melden.

### Lokal verfügbare Token-sparende Skills
**find-skills aufrufen:** `/find-skills` vor neuen Aufgaben (lokale Skill-Erkennung).

| Aufgabe | Skill |
| --- | --- |
| Architektur/Abhängigkeiten | allgemeiner graphify (falls installiert) |
| Backend, SQLite, Authentifizierung | schullinux-backend |
| Veyon, Livebild, Steuerung | veyon |
| Xubuntu, SFTP, Reset, Deployment | deployment |
| Browser, Dashboard, Bedienung | dashboard |
| Tests, CI, Review | quality-assurance |
| Skill-Erkennung vor Task-Start | find-skills |
| Token-sparende Kommunikation | caveman |

**Token-Einsparung durch Caveman:**  
Bei langen Beschreibungen, Reviews, Agent-Auslastungsberichten und Zusammenfassungen **caveman aktivieren**. Trigger: "/caveman", "/caveman-stats", "weniger Tokens". Intensitäten: lite (leicht), full (Standart, ≈75% weniger), ultra/wenyan (maximal).

**Ponytail:** Kontext für Subagenten und Folgeaufgaben speichern. Bei wiederholten Themen ponytail aktivieren.

Keine dangerously-skip-permissions-Option oder breite Allowlist. Lade passende Skills über das Skill-Werkzeug vor der Arbeit.
| Aufgabe | Skill |
| --- | --- |
| Architektur/Abhängigkeiten | allgemeiner graphify (falls installiert) |
| Backend, SQLite, Authentifizierung | schullinux-backend |
| Veyon, Livebild, Steuerung | veyon |
| Xubuntu, SFTP, Reset, Deployment | deployment |
| Browser, Dashboard, Bedienung | dashboard |
| Tests, CI, Review | quality-assurance |

Sonnet medium koordiniert und implementiert Routineaufgaben. Delegiere spezialisierte Aufgaben gemäß `docs/AGENT_ROUTING.md` an die neun definierten Subagenten. REA ist für frontend-engineer zwingend. Keine experimentellen Agent Teams erforderlich. Übergabe mit HEAD, konkreter Frage, Pfaden, Graphify-Evidenz, maximal vier Risiken und Tests. Keine Modellwahl als Ersatz für Tests.
Graphify nur im richtigen Worktree; prüfe Aktualität gegen HEAD und Diff, analysiere direkte/indirekte Aufrufer, verifiziere in Quellen, aktualisiere nach logischen Patches. Keine fremden Graphen oder lokalen Caches committen. Ohne Skill Quellcodeanalyse dokumentieren.
Release: /prepare-release und /publish-release gemäß docs/RELEASING.md.

## Agentenkoordination
Verbindliche Aufgabenverteilung, Modellwahl, Dateiverantwortung, Parallelisierung und Review-Gates: `docs/AGENT_ROUTING.md`. Keine parallelen Schreibzugriffe auf dieselbe Datei.
