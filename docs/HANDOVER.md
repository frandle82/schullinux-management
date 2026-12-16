# Übergabe

## Verbindlicher Sitzungsstart
Vor der ersten fachlichen Anfrage die Skill-Prüfung gemäß `docs/SKILL_PREFLIGHT.md` durchführen. REA ist für UI-Arbeit verbindlich; ohne verifizierten Original-Skill keine UI-Implementierung. Fehlende Skills und Installationsbedarf ausdrücklich melden.
Start: Repository und Branch prüfen, AGENTS.md lesen, docs/CURRENT_STATE.md und ROADMAP.md abgleichen. Für 0.4.1 zuerst vorhandenen Zweig stabilisierung-0.4.1 und dessen Diff zu main prüfen; neue Agentenregeln gezielt übernehmen, keine fremden Änderungen überschreiben. Noch offene Stabilisierung: Installer, sichere SFTP-Synchronisation, Profilreset, echte Statusanzeige/Raumfilter verifizieren, Regressionstests. Keine Installation oder Veröffentlichung ohne Freigabe.
## Stand Wartung
Der Wartungskanal ist an einem Testclient praktisch abgenommen (siehe docs/CURRENT_STATE.md). Offen: weitere Clients mit `deployment/server/maintenance-add-client.sh` einrichten (erst an einem Client erproben). 0.6.1 ist veröffentlicht und auf dem Server; die breitere Praxisabnahme aus TESTING.md (Anmeldung über HTTPS, Veyon-Funktionen, Dateiübertragung) war nicht Teil der Abnahme. Der Server-Checkout unter `/opt/schullinux-repository` ist veraltet (v0.2.0) und enthält die Wartungsskripte nicht; sie kommen aus dem Repository-Stand oder von `/opt/schullinux/client/`.
## Agentenkoordination
Verbindliche Aufgabenverteilung, Modellwahl, Dateiverantwortung, Parallelisierung und Review-Gates: `docs/AGENT_ROUTING.md`. Keine parallelen Schreibzugriffe auf dieselbe Datei.
