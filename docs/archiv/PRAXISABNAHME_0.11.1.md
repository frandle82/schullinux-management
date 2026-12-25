# Praxisabnahme 0.11.1

Checkliste für den Testserver. Für 0.11.1 wurde kein eigenes Release veröffentlicht; geprüft wird der 0.11.1-Funktionsumfang im Release v0.12.0. Jeder Schritt erhält genau einen Status: **BESTANDEN**, **FEHLGESCHLAGEN**, **NICHT GETESTET** oder **NICHT ANWENDBAR**, mit Datum, Prüfer und Gerät. Alle Einträge sind ausgeliefert als **NICHT GETESTET**; bis ein Mensch sie ausgefüllt hat, gibt es keine praktische Abnahme. Ergänzend gilt [TESTPROZEDUR.md](../TESTPROZEDUR.md); das iPad ist verbindlich (Chrome- oder WebKit-Simulation ersetzt es nicht).

| Nr | Prüfschritt | Erwartung | Status | Datum / Prüfer / Gerät |
| --- | --- | --- | --- | --- |
| A1 | Anmeldung am iPad (Safari) mit Lehrkraft-Konto; falsches Passwort fünfmal: Meldung „Zu viele fehlgeschlagene Anmeldungen“, nach 5 Minuten wieder möglich | Dashboard erreichbar, Sperre wirkt nur für diesen Benutzernamen | NICHT GETESTET | |
| A2 | Dashboard und Geräteauswahl: Raum wählen, Geräte markieren, in „Dateien“, „Internet“ und „Wartung“ wechseln | Auswahl bleibt, Empfänger werden angezeigt, „Auswahl löschen“ leert sie | NICHT GETESTET | |
| A3 | Gerätekarte: Raum, IP, Benutzer, Agent, Internet, Steuerung, Bildstand | Nicht ermittelbare Werte stehen als „unbekannt“ da, Bildstand zählt mit | NICHT GETESTET | |
| A4 | Live-Bild per Doppeltipp öffnen, Vollbild drücken | Vollbild oder Ersatzansicht (Dialog füllt das Fenster), Schließen gibt die Verbindung frei | NICHT GETESTET | |
| A5 | Bewegte Vorschauen (höchstens vier), Scrollen, Tab wechseln und zurück | Nur sichtbare Karten bewegen sich, nach Rückkehr wieder Bild | NICHT GETESTET | |
| A6 | Live-Ansicht: WLAN am iPad 10 s aus und wieder an; iPad sperren und entsperren | Bild kehrt ohne Neuöffnen zurück oder zeigt klare Meldung | NICHT GETESTET | |
| A7 | Fernsteuerung per Touch (Client mit `FERNSTEUERUNG=1`) | Tippen, Doppeltipp, Scrollen, Bildschirmtastatur, sichtbarer Hinweis am Client, Ende beim Schließen | NICHT GETESTET | |
| A8 | Fernsteuerung per Maus und Tastatur, Umlaute und Sonderzeichen | Eingaben kommen an, keine hängenden Tasten nach Abbruch | NICHT GETESTET | |
| A9 | Internetsperre und Freigabe mit Domain-Freigabe | Zustand wird auf der Karte angezeigt | NICHT GETESTET | |
| A10 | Dateien verteilen (auch Umlaute im Namen) und Abgaben einsammeln, ZIP laden | Alle Dateien oder klare Meldung je Gerät | NICHT GETESTET | |
| A11 | Profilreset: Neustart, vorher Datei in `~/Abgabe` | Profil neu, Abgabe gesichert und zurückholbar | NICHT GETESTET | |
| A12 | Prüfungsablauf mit automatischem Ende | Einsammeln und Sperren wie eingestellt | NICHT GETESTET | |
| A13 | Client-Neustart und Wiederverbindung des Agenten | Gerät wird wieder „verbunden“ | NICHT GETESTET | |
| A14 | Server-Update `sudo schullinux-update v0.12.0` auf dem Testserver (0.11.1 hat keinen eigenen Tag; der Stand ist in v0.12.0 enthalten), danach Rollback-Probe laut RELEASING/TESTPROZEDUR | Version 0.11.1, Daten unverändert | NICHT GETESTET | |
