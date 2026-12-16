# Übergabe

## Verbindlicher Sitzungsstart
Vor der ersten fachlichen Anfrage die Skill-Prüfung gemäß `docs/SKILL_PREFLIGHT.md` durchführen. REA ist für UI-Arbeit verbindlich; ohne verifizierten Original-Skill keine UI-Implementierung. Fehlende Skills und Installationsbedarf ausdrücklich melden.
Start: Repository und Branch prüfen, AGENTS.md lesen, docs/CURRENT_STATE.md und ROADMAP.md abgleichen. Keine Installation oder Veröffentlichung ohne Freigabe.

## Nächster Schritt
Phase 1 und 2 an einem Testclient abnehmen (PRAXISABNAHME.md, Abschnitt „Agent“). Erst danach Phase 3 (Live-Ansicht).

Die unveröffentlichten Änderungen (CHANGELOG.md, „Unveröffentlicht“) in einer Testinstanz nach [PRAXISABNAHME.md](PRAXISABNAHME.md) prüfen, zuerst Live-Bild, Programm- und Webseitenstart. Erst danach Release vorbereiten.

## Stand SFTP-Absicherung
Umgesetzt, nicht committet. Am Test-Client abnehmen: `setup.sh profil`, Transfer-Installer, Verteilen und Einsammeln (PRAXISABNAHME.md 4.2-4.4), Link in `~/Abgabe` wird nicht übertragen. Danach die zwei Profilreset-Punkte aus CURRENT_STATE.md.

## Stand Wartung
Der Wartungskanal ist an einem Testclient praktisch abgenommen (siehe docs/CURRENT_STATE.md). Offen: weitere Clients mit `deployment/server/maintenance-add-client.sh` einrichten (erst an einem Client erproben). Der Server-Checkout unter `/opt/schullinux-repository` ist veraltet (v0.2.0) und enthält die Wartungsskripte nicht; sie kommen aus dem Repository-Stand oder von `/opt/schullinux/client/`.
## Agentenkoordination
Verbindliche Aufgabenverteilung, Modellwahl, Dateiverantwortung, Parallelisierung und Review-Gates: `docs/AGENT_ROUTING.md`. Keine parallelen Schreibzugriffe auf dieselbe Datei.
