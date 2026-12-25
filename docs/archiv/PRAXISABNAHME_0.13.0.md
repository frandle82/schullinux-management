# Praxisabnahme 0.13.0 (Checkliste für Andreas)

Nur auf dem **Testserver** und **Testclient** (10.1.1.195). Nichts davon wurde auf echter Hardware oder am iPad geprüft; die Häkchen setzt ein Mensch. Fehlt ein Schritt, ist das ein Befund, kein Randfall.

## Test 1: Serverupdate (auf dem Testserver, Terminal)
- [ ] `sudo schullinux-update v0.13.0` meldet „erfolgreich“, `curl -s http://127.0.0.1:8000/api/health` zeigt `0.13.0`.
- [ ] Anmeldung im Browser, Geräte, Räume, Benutzer unverändert vorhanden. Nginx/TLS unverändert (Zertifikat-Warnung wie zuvor).
- [ ] Rollback prüfen (nur wenn ein Fehler auftritt): Skript stellt Sicherung unter `/var/backups/schullinux-*` wieder her.

## Test 2: Einmalige Übernahme des Testclients (am Testclient, Terminal)
- [ ] Anleitung CLIENT_INSTALLATION.md, Abschnitt „Bestehende Clients übernehmen“: `sudo schullinux-client-setup --migrate …` zeigt für jeden Schritt OK.
- [ ] Dashboard → Agent-Verwaltung: Gerät erscheint mit Agent 0.7.0, **ohne** neue Registrierung; vorhandene Konfiguration, Abgaben, Fernsteuerungsfreigabe unverändert.

## Test 3: Zentrales Update (Dashboard, Browser; dazu ein Client mit älterem Agenten 0.7.0-Stand oder ein später gebautes 0.7.1)
- [ ] Agent-Verwaltung → Pakete prüfen → neues Paket freigeben → „Alle veralteten aktualisieren“ (mit Pilotgerät).
- [ ] Zustände wechseln bis „Erfolgreich“; Agent-Version in der Liste neu. Beim Testclient kein Eingriff nötig.
- [ ] Fehlerfall: Client während des Updates vom Netz nehmen → Zustand „Offline (wartet)“, nach Rückkehr wird es fortgesetzt.
- [ ] „Vorherige Version wiederherstellen“ an einem Gerät.

## Test 4: Erstregistrierung (Dashboard + frischer Xubuntu-Client)
- [ ] Registrierungen → Neues Gerät registrieren: Code erscheint, 15 Minuten, einmal verwendbar. Client: Installation nach CLIENT_INSTALLATION.md, jeder Schritt OK.
- [ ] Falscher Fingerabdruck → es wird **nichts gesendet** (Meldung). Code ein zweites Mal → abgelehnt.

## Test 5: Betrieb ohne Veyon (Testclient, Veyon gestoppt oder deinstalliert)
- [ ] Dashboard → Steuerung → Betriebsart `agent-only`.
- [ ] Gerätekarte zeigt Benutzername nach Anmeldung, „Niemand angemeldet“ nach Abmeldung, „Offline“ bei ausgeschaltetem Gerät.
- [ ] Sperren, Nachricht, Screenshot einzeln, Screenshots als ZIP; Prüfung starten und beenden mit Nachricht.
- [ ] Präsentation: erwartet die Meldung, dass sie in `agent-only` noch nicht verfügbar ist.

## Test 6: Browser und iPad (Safari, iPadOS)
- [ ] Alle neuen Ansichten (Agent-Verwaltung, Registrierungen) bedienbar, kein Überlauf, Dialoge schließen; Live-Ansicht wie bisher.
- [ ] Bei jedem Befund: Gerät, iPadOS-Version, Schritt, Bildschirmfoto notieren.
