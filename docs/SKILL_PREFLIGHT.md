# Skill-Preflight beim Sitzungsstart

Vor der ersten fachlichen Aufgabe einer neuen Claude-Code-Sitzung:
1. Repository, Worktree und HEAD prüfen.
2. Tatsächlich verfügbare Skills über die Claude-Code-Skill-Liste ermitteln; Dateiexistenz allein ist kein Nachweis der Aktivierbarkeit.
3. Projekt-Skills schullinux-backend, veyon, deployment, dashboard und quality-assurance sowie alle neun Subagenten aus `.claude/agents/` prüfen (siehe docs/AGENT_ROUTING.md).
4. Externe Skills Graphify und REA prüfen: exakter registrierter Name, Herkunft, Installationsort und Aufrufbarkeit. Graphify zusätzlich mit CLI-Verfügbarkeit und Versionsprüfung, sofern vorhanden. REA ist für UI-Arbeit maßgeblich; seine genaue Originalquelle ist noch nicht bestätigt. Keine ähnlich benannten Skills als Ersatz annehmen.
5. Status je Skill melden: verfügbar, fehlt oder nicht verifizierbar. Passende Skills vor Implementierung tatsächlich aktivieren. Bei fehlenden externen Skills vertrauenswürdige Originalquelle und Installationsweg ermitteln; keine globale Installation oder Berechtigungserweiterung ohne Zustimmung.
6. Bei UI-Aufgaben ohne verifizierten REA-Skill keine UI-Implementierung beginnen. Bei fehlendem Graphify gilt die dokumentierte Quellcodeanalyse als Ersatz, mit ausdrücklichem Hinweis.
7. Keine wiederholte Vollprüfung innerhalb derselben Sitzung, außer nach Installation oder Konfigurationsänderung. Keine lokalen Geheimnisse oder Maschinenpfade committen.

Die Prüfung gilt auch für die erste reine Frage. Sie darf nicht als erfolgreiche Installation ausgegeben werden, solange nur Dateien gefunden wurden.

## Agentenkoordination
Verbindliche Aufgabenverteilung, Modellwahl, Dateiverantwortung, Parallelisierung und Review-Gates: `docs/AGENT_ROUTING.md`. Keine parallelen Schreibzugriffe auf dieselbe Datei.
