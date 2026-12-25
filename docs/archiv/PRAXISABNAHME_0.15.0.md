# Praxisabnahme 0.15.0 (Server-Leistung und Systemzustand)

Diese Liste ist **teilweise durchgeführt**. Die unten dokumentierten Ergebnisse stammen ausschließlich von nichtproduktiven Testsystemen am 18.12.2026. Erst nach Abschluss aller Szenarien darf 0.15.0 als praktisch erprobt bezeichnet werden und dürfen Hardware-Mindestanforderungen gesenkt werden. Ein Punkt gilt nur als bestanden, wenn das Ergebnis am echten Gerät beobachtet wurde.

## Testumgebung

| Gerät | Hinweis |
| --- | --- |
| Managementserver | Testserver (nicht produktiv). Vorgesehen: x86-64 mit 4 Kernen und 4 GB RAM (Zielwert dieser Version); zusätzlich Raspberry Pi 5, falls als Server vorgesehen. Typ, CPU, RAM, Datenträger (SSD, SD, eMMC) und Betriebssystem im Protokoll festhalten. |
| Clients | mindestens ein echter Xubuntu-Client (Terra) bereits registriert; für Lasttests zusätzlich die simulierten Clients aus `tools/loadtest_tls.py` auf einem **zweiten** Rechner (nicht auf dem Server). |
| Administrationsgerät | iPad, Safari, Hoch- und Querformat, Touchbedienung |

Tatsächlich verwendet: Debian 13 (x86-64, 1 CPU-Kern, 967 MiB RAM) als Managementserver und zwei registrierte Ubuntu-26.04.1-Testclients. Diese Hardware liegt deutlich unter dem Zielwert; die Ergebnisse belegen keine Kapazität für 50 Clients.

Vorbereitung: Sicherung des Servers prüfen (`ls /var/backups`), `sqlite3 /var/lib/schullinux/db.sqlite ".backup /root/vor-0.15.0.sqlite"`, Version und Commit des Tests notieren.

## Szenarien

Je Szenario: Ergebnis (bestanden / nicht bestanden / nicht durchführbar), Beobachtung, Datum.

1. **Neuinstallation** auf einem leeren Debian 13 mit `scripts/install.sh`: Dienst startet, `/api/health` meldet die Version, `/setup` und `/client/…` liefern das Client-Paket, `create-admin` funktioniert. (Erstmals mit allen Modulen und `client/`; automatisch nur im Testmodus geprüft.)
2. **Serverupdate** 0.14.1 → 0.15.0 mit `sudo schullinux-update v0.15.0`: Daten, Benutzer, Geräte, Zertifikate unverändert; `PRAGMA journal_mode` meldet `wal`; bestehende Clients bleiben ohne Neuregistrierung online.
3. **Rollback:** Update mit erzwungenem Fehler oder manuelle Rückkehr auf 0.14.1 (Anleitung PERFORMANCE_OPTIMIZATION.md, Abschnitt 4): Dienst startet, alle Daten vorhanden, `db.sqlite-wal`/`-shm` stimmen zur Datei.
4. **Agent-Update über die zentrale Verteilung** (unverändertes Paket 0.7.2 genügt; Wiederholung des Ablaufs aus PRAXISABNAHME_0.14.0.md Szenario 3), danach Rollback des Agent-Pakets.
5. **Systemzustand am Desktop:** Dienste `active`, CPU, Arbeitsspeicher, Speicherplatz, Netzraten plausibel gegen `top`, `free -m`, `df -h`, `ip -s link` (Abweichung höchstens wenige Prozent). Offene Aufträge, Livesitzungen, Agentenzahlen stimmen mit der Geräteübersicht überein. Ein beendeter Dienst (z. B. `systemctl stop nginx` am Testserver) erscheint als „Aufmerksamkeit nötig“.
6. **Systemzustand am iPad (Safari):** Hoch- und Querformat, Tippflächen, keine abgeschnittenen Zahlen, Verlauf lesbar, Ansicht stoppt den Abruf beim Wechsel der Ansicht und im Hintergrund-Tab. Lehrkraft-Konto sieht den Bereich nicht.
7. **Zustellzeit:** Eine Sammelaktion (Nachricht) an 25 bzw. 50 echte oder simulierte Clients: Zeit bis zur Zustellung am letzten Gerät und bis zur Rückmeldung am Dashboard. Vorher (0.14.1) und nachher (0.15.0) auf derselben Hardware, drei Lehrkräfte parallel.
8. **Ressourcenmessung 50 Clients, drei Lehrkräfte, 30 Minuten Mischlast** (Livevorschau, Sperren, Datei verteilen und einsammeln): CPU, RSS, Threads, Datenbankgröße, WAL-Größe, p95 der Bedienaktionen (HARDWARE_REQUIREMENTS.md, Freigabeschwellen). Messwerkzeuge: `top`, `systemd-cgtop`, das Dashboard „Systemzustand“.
9. **100 und 200 Clients** (nur simuliert, Last von einem zweiten Rechner): `tools/loadtest_tls.py --clients 100,200` gegen den Testserver; Ergebnis getrennt als Simulation kennzeichnen.
10. **Asynchroner Agentenserver:** `"engine": "async"` in `/etc/schullinux/agent.json`, `systemctl restart schullinux`, **echte Clients** melden sich ohne Neuregistrierung; Wiederverbindung nach `systemctl restart schullinux` und nach 60 s Netztrennung; Widerruf eines Agenten wirkt innerhalb weniger Sekunden; Live-Ansicht, Screenshot, Agent-Update über die Engine. Danach Rückkehr zu `threads` prüfen.
11. **Dateiübertragung unter Last:** Eine große Verteilung (z. B. 1 GB an 10 Geräte) läuft; währenddessen Sperren, Nachricht und Livevorschau über einen zweiten Browser: keine Verzögerung über 2 s; ein fünfter gleichzeitiger Upload erhält die Meldung „Es laufen bereits 4 Dateiübertragungen“. Prüfungsende mit Einsammeln während laufender Übertragungen.
12. **Nginx-Weiterleitung (nur falls entschieden):** Konfiguration wie in PERFORMANCE_OPTIMIZATION.md, 3.5, `SCHULLINUX_NGINX_ACCEL=1`; ZIP-Download funktioniert, Berechtigung wird weiter geprüft, `www-data` kann **nichts anderes** lesen als `collections/`.
13. **Raspberry Pi 5 (falls Server):** Szenarien 7, 8 und 10 wiederholen; zusätzlich Datenträger (SD oder SSD) und Temperatur nach 30 Minuten Last; `synchronous=FULL` (Standard) gegen `SCHULLINUX_SQLITE_SYNCHRONOUS=NORMAL` nur vergleichen, nicht ohne Entscheidung umstellen.
14. **Ausfall:** Server hart stoppen (`kill -9`, später Stromtrennung am Testserver), neu starten: keine Aufträge im Zustand `delivered` werden erneut zugestellt (sie werden `unknown`), keine Datenbankbeschädigung (`PRAGMA integrity_check`).

## Abnahmeentscheidung
Nach Abschluss: Ergebnisse in diese Datei, Zustandsmatrix in CURRENT_STATE.md und, falls die Messungen es tragen, die Mindestanforderungen in HARDWARE_REQUIREMENTS.md anpassen (Hardware, Version/SHA, Clientzahl, Lehrkräftezahl, Netz und Messwerte angeben). Entscheidung Andreas.

| Nr | Ergebnis | Beobachtung | Datum |
| --- | --- | --- | --- |
| 1 | offen | Neuinstallation auf leerem Debian-13-System nicht ausgeführt. | |
| 2 | offen | Update 0.14.1 → 0.15.0 mit `schullinux-update` nicht auf diesem Stand wiederholt; der Server lief bereits auf 0.15.0. | |
| 3 | bestanden | Vollständige Rückstufung auf `v0.14.1` aus lokalem Release-Checkout: Health, 2 Benutzer, 2 Geräte und beide bestehenden Clients funktionierten; danach vollständige Wiederherstellung des gesicherten 0.15.0-Zustands. SQLite-Integrität vor und nachher `ok`. | 2026-12-18 |
| 4 | nicht durchführbar | Beide Clients nutzen bereits Agent 0.7.2; es gab kein neueres freigegebenes Paket und keinen vorherigen erfolgreichen Update-Lauf für einen Restore. | 2026-12-18 |
| 5 | teilweise | `/api/system` gegen `free`, `df`, Prozessdaten und Netzwerkzähler geprüft; Dienste aktiv, WAL und Integrität `ok`, 2 Agenten verbunden. Desktop-Ansicht und Warnanzeige für einen absichtlich beendeten Dienst nicht manuell geprüft. RX-Fehlerzähler der Server-Schnittstelle: 1.528. | 2026-12-18 |
| 6 | nicht durchführbar | Kein iPad/Safari verfügbar. | |
| 7 | teilweise | Nachricht an 2 echte Clients mit Async: beide bestätigt nach 0,64 s. Kein Lauf mit 25 oder 50 Clients und drei Lehrkräften. | 2026-12-18 |
| 8 | offen | Zielhardware und 50 Clients für 30 Minuten Mischlast nicht vorhanden. | |
| 9 | offen | Kein zweiter Rechner und keine 100/200 simulierten Clients gegen den Testserver eingesetzt. | |
| 10 | teilweise | Async aktiviert; beide Clients ohne Neuregistrierung verbunden. Nachricht, Sperren/Entsperren, Livevorschau und Screenshot erfolgreich. Dienstneustart und 60-s-Ausfall eines Agenten mit Wiederverbindung geprüft. Zertifikatswiderruf wirkte sofort; kontrollierte Wiederregistrierung von Client1 und anschließende Nachricht erfolgreich. Zentraler Agent-Update/Restore nicht möglich (siehe Nr. 4); Rückkehr zu `threads` nicht ausgeführt, da Async auf Wunsch für Beobachtung aktiv bleibt. | 2026-12-18 |
| 11 | nicht durchführbar | Nur 2 Clients verfügbar; Client1 meldet bei der Einrichtung, dass das Profilwerkzeug für Dateiübertragung aktualisiert werden muss. Keine Profil- oder Transferänderung vorgenommen. | 2026-12-18 |
| 12 | offen | `X-Accel-Redirect` bleibt ohne Sicherheitsentscheidung deaktiviert. | |
| 13 | nicht durchführbar | Kein Raspberry Pi 5 vorhanden. | |
| 14 | teilweise | Hauptprozess des Dienstes mit `SIGKILL` beendet; systemd startete ihn automatisch neu, Datenbankintegrität `ok`, beide Agenten wieder verbunden. Kein Auftrag im Zustand `delivered` während des Abbruchs erzeugt; Stromtrennung nicht geprüft. | 2026-12-18 |
