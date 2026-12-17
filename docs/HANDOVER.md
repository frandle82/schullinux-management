# Übergabe

## Verbindlicher Sitzungsstart
Vor der ersten fachlichen Anfrage die Skill-Prüfung gemäß `docs/SKILL_PREFLIGHT.md` durchführen. REA ist für UI-Arbeit verbindlich; ohne verifizierten Original-Skill keine UI-Implementierung. Fehlende Skills und Installationsbedarf ausdrücklich melden.
Start: Repository und Branch prüfen, AGENTS.md lesen, docs/CURRENT_STATE.md und ROADMAP.md abgleichen. Keine Installation oder Veröffentlichung ohne Freigabe.

## Nächster Schritt
0.11.0 (enthält 0.9.2 und 0.10.0, veröffentlicht als `v0.11.0` nur für den Testserver) nach docs/TESTPROZEDUR.md abnehmen (PRAXISABNAHME.md P1–P3; LASTTEST.md); Testserver-Update `sudo schullinux-update v0.11.0` ist eine eigene Freigabe: zuerst `setup.sh profil`, Transfer- und Agent-Installer erneut ausführen. Aufgabenstand in IMPLEMENTATION_PLAN.md.

Entscheidungen (Andreas, 2026-12-16): lokale Commits je Phase auf eigenem Branch, kein Push; gesicherte Abgaben werden nach 14 Tagen automatisch gelöscht.

## Stand Wartung
Der Wartungskanal ist an einem Testclient praktisch abgenommen (siehe docs/CURRENT_STATE.md). Offen: weitere Clients mit `deployment/server/maintenance-add-client.sh` einrichten (erst an einem Client erproben). Der Server-Checkout unter `/opt/schullinux-repository` ist veraltet (v0.2.0) und enthält die Wartungsskripte nicht; sie kommen aus dem Repository-Stand oder von `/opt/schullinux/client/`.
## Agentenkoordination
Verbindliche Aufgabenverteilung, Modellwahl, Dateiverantwortung, Parallelisierung und Review-Gates: `docs/AGENT_ROUTING.md`. Keine parallelen Schreibzugriffe auf dieselbe Datei.
