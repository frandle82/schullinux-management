# Praxisabnahme 0.12.0

Zusätzlich zu [PRAXISABNAHME_0.11.1.md](PRAXISABNAHME_0.11.1.md). Pflicht: ein eigenständiger Testclient **ohne aktiven Veyon-Dienst**. Status je Schritt: **BESTANDEN**, **FEHLGESCHLAGEN**, **NICHT GETESTET**, **NICHT ANWENDBAR**, mit Datum, Prüfer, Gerät. Ausgeliefert ist alles **NICHT GETESTET**; die automatischen Tests (Attrappen für X11, systemd, GTK) ersetzen keinen Schritt. Notfall: am Client `sudo schullinux-unlock`.

| Nr | Prüfschritt | Erwartung | Status | Datum / Prüfer / Gerät |
| --- | --- | --- | --- | --- |
| B1 | Testclient OHNE aktiven Veyon-Dienst (`systemctl is-active veyon` ist nicht active): Agent 0.6.0 installieren und registrieren | Gerät `verbunden`, Fähigkeiten `screen-lock input-lock message launch open-url user-info logout reboot shutdown` | NICHT GETESTET | |
| B2 | Gerätestatus: Karte zeigt Benutzer, Sitzung, Sperre, Internet, Steuerung | Werte stimmen, fehlende als „unbekannt“ | NICHT GETESTET | |
| B3 | Bildschirm sperren (mit Text), auf zwei Monitoren, danach entsperren | Vollflächige Sperre mit Hinweis „Unterrichtssperre“, Entsperren stellt Bedienbarkeit her | NICHT GETESTET | |
| B4 | Sperre: Agent beenden (`pkill -f schullinux-session-agent`) und Netzwerk trennen; `sudo schullinux-unlock`; Höchstdauer | Sperre endet bei Absturz, Notfallfreigabe wirkt, Höchstdauer greift | NICHT GETESTET | |
| B5 | Eingabesperre setzen und aufheben; Fernsteuerung währenddessen | Maus und Tastatur gesperrt, Bild sichtbar; Fernsteuerung wird mit Hinweis abgelehnt | NICHT GETESTET | |
| B6 | Nachricht mit Umlauten, mehrzeilig, ohne und mit Bestätigung | Anzeige, Status „angezeigt“ bzw. „bestätigt“ im Dashboard, kein Markup wirksam | NICHT GETESTET | |
| B7 | Programm starten aus dem Katalog (Firefox, LibreOffice Writer, Thunar); ein nicht installiertes Programm | Start als Schüler, Fehlermeldung bei fehlendem Programm | NICHT GETESTET | |
| B8 | Webseite öffnen (https); `javascript:`/`file:` versuchen; mit aktiver Internetsperre | Nur http(s), Sperre wird respektiert | NICHT GETESTET | |
| B9 | Benutzer anzeigen | Angemeldetes Schülerkonto korrekt | NICHT GETESTET | |
| B10 | Benutzer abmelden (Bestätigungsdialog) | Sitzung endet, Status „bestätigt“, Anmeldebild erscheint | NICHT GETESTET | |
| B11 | Neustart (Administrator), währenddessen Dashboard beobachten | Status geht über „offline“ zu „wieder erreichbar“, Profilreset läuft vor LightDM | NICHT GETESTET | |
| B12 | Herunterfahren | Gerät aus, Status „abgeschaltet“ | NICHT GETESTET | |
| B13 | Internetsperre und Freigabe über den Agenten | unverändert funktionsfähig | NICHT GETESTET | |
| B14 | WebRTC-Live-Ansicht und Vorschauen am iPad | unverändert funktionsfähig | NICHT GETESTET | |
| B15 | Fernsteuerung (je Client freigeschaltet) | unverändert funktionsfähig, bei Eingabesperre `busy` | NICHT GETESTET | |
| B16 | Verbindungsabbruch während Sperre und während Nachricht (WLAN aus, 30 s, an) | Kein hängender Zustand, Aufträge werden `unknown` oder `expired`, nichts doppelt ausgeführt | NICHT GETESTET | |
| B17 | Betriebsarten `agent-first`, `agent-only`, `legacy` mit Client ohne neue Agent-Version | agent-first: Veyon-Weg, agent-only: Fehler „Agent nicht verfügbar“, legacy: Veyon | NICHT GETESTET | |
| B18 | Update 0.11.0 → 0.12.0 und 0.11.1 → 0.12.0 mit Rollback-Probe, Client-Update nach CLIENT_UPDATE.md | Daten und Zertifikate erhalten, keine Neuregistrierung, Fernsteuerung bleibt aus, falls aus | NICHT GETESTET | |
| B19 | Zwei Lehrkräfte lösen gleichzeitig Sperren/Entsperren aus | Letzte Absicht gilt, kein undefinierter Zustand | NICHT GETESTET | |
