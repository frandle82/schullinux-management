# Skill-Preflight beim Sitzungsstart

Vor der ersten fachlichen Aufgabe einer neuen Claude-Code-Sitzung:
1. Repository, Worktree und HEAD prüfen.
2. Tatsächlich verfügbare Skills über die Claude-Code-Skill-Liste ermitteln; Dateiexistenz allein ist kein Nachweis der Aktivierbarkeit.
3. Projekt-Skills schullinux-backend, veyon, deployment, dashboard und quality-assurance sowie alle neun Subagenten aus `.claude/agents/` prüfen (siehe docs/AGENT_ROUTING.md).
4. Externe Skills Graphify und REA prüfen: exakter registrierter Name, Herkunft, Installationsort und Aufrufbarkeit. Graphify zusätzlich mit CLI-Verfügbarkeit und Versionsprüfung, sofern vorhanden. REA ist für UI-Arbeit maßgeblich. Bestätigte Quelle (Andreas, 2026-12-15): https://github.com/smartworldarafath/REA_Skill, Commit 044cfbb. Projektlokal installierte Teilmenge unter .claude/skills/rea-*: rea-antislop, rea-antislop-code, rea-antislop-ui, rea-antislop-layoutmobile, rea-ui-craft, rea-ui-craft-dense-dashboard, rea-ui-craft-editorial, rea-ui-craft-minimal, rea-web-bundle-recovery. Bewusst nicht installiert: rea-universal-orchestrator (Zero-Restriction-Anweisungen), impeccable (lädt Binary per curl), design-taste-frontend (Node-Browser-Skripte), .mcp.json. Aufrufbarkeit nur durch Eintrag in der Skill-Liste einer neuen Sitzung verifiziert. Keine ähnlich benannten Skills als Ersatz annehmen.
5. Status je Skill melden: verfügbar, fehlt oder nicht verifizierbar. Passende Skills vor Implementierung tatsächlich aktivieren. Bei fehlenden externen Skills vertrauenswürdige Originalquelle und Installationsweg ermitteln; keine globale Installation oder Berechtigungserweiterung ohne Zustimmung.
6. Bei UI-Aufgaben ohne verifizierten REA-Skill keine UI-Implementierung beginnen. Bei fehlendem Graphify gilt die dokumentierte Quellcodeanalyse als Ersatz, mit ausdrücklichem Hinweis.
7. Keine wiederholte Vollprüfung innerhalb derselben Sitzung, außer nach Installation oder Konfigurationsänderung. Keine lokalen Geheimnisse oder Maschinenpfade committen.

Die Prüfung gilt auch für die erste reine Frage. Sie darf nicht als erfolgreiche Installation ausgegeben werden, solange nur Dateien gefunden wurden.

## Agentenkoordination
Verbindliche Aufgabenverteilung, Modellwahl, Dateiverantwortung, Parallelisierung und Review-Gates: `docs/AGENT_ROUTING.md`. Keine parallelen Schreibzugriffe auf dieselbe Datei.
