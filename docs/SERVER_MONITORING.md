# Systemzustand (Servermonitoring)

Ab 0.15.0. Dashboard-Bereich **Systemzustand**, nur für Administratoren. Er zeigt, ob der Server für den laufenden Unterricht genug Reserven hat, ohne dass ein Monitoring-Dienst läuft.

## Grundsätze
- **Keine zusätzlichen Dienste.** Kein Prometheus, kein Agent, kein Hintergrund-Sammler. Ein Abruf liest `/proc`, `statvfs`, die eigene Datenbank und höchstens alle 15 Sekunden `systemctl is-active`. Solange niemand die Ansicht öffnet, kostet das Monitoring nichts.
- **Keine erfundenen Werte.** Fehlt eine Quelle (zum Beispiel `/proc` auf einem Entwicklungs-Mac), meldet das Feld `null`, die Oberfläche zeigt „–“.
- **Keine personenbezogenen Daten.** Die Antwort enthält Zählwerte und Zustände, keine Benutzernamen, Gerätenamen, Adressen, Fingerabdrücke oder Sitzungsdaten (`tests/test_system.py`, `test_no_secrets_or_personal_data_in_the_state`).
- **Raten aus zwei Abrufen.** CPU-Auslastung und Netzraten ergeben sich aus dem Abstand zweier Abrufe (mindestens 1 s). Der erste Abruf nach dem Start misst kurz (0,25 s) selbst. Die Oberfläche ruft alle 5 s ab, solange die Ansicht sichtbar ist.

## Schnittstelle
`GET /api/system`, Rolle `administrator` (Lehrkräfte: 403, nicht angemeldet: 403). Implementierung `sysmon.py`, Aufruf in `app.py`. Felder (Zahlen in Bytes bzw. Sekunden):

| Gruppe | Felder | Quelle |
| --- | --- | --- |
| `cpu` | `percent`, `cores`, `load` (1/5/15 min) | `/proc/stat`, `os.getloadavg` |
| `arbeitsspeicher` | `total`, `available`, `used`, `percent`, `swap_total`, `swap_used` | `/proc/meminfo` (Belegung = Gesamt − `MemAvailable`) |
| `prozess` | `rss`, `threads`, `open_files` des Dienstes | `/proc/self` |
| `speicherplatz` | `data`, `root` (gesamt/belegt/frei/Prozent), `database` (Datei, WAL, Uploads) | `statvfs`, Dateigrößen; Uploads: höchstens 20 000 Einträge, sonst `null` |
| `netzwerk` | `rx_bytes`, `tx_bytes`, `rx_rate`, `tx_rate`, `interfaces` (ohne `lo`) | `/proc/net/dev` |
| `agenten` | `verbunden`, `getrennt`, `gesperrt`, `gesamt`, `versionen`, `letzte_meldung_vor_s` | Tabelle `agents` |
| `auftraege` | offene Aufträge je Zustand, ältester offener (s), letzte Stunde je Ergebnis, offene Agent-Updates | `agent_jobs`, `agent_update_jobs` |
| `live` | Einzelansichten, Vorschauen, Steuerungen (nur erneuerte Sitzungen der letzten Minute) | `live_sessions` |
| `dateiuebertragungen` | laufende Uploads, Downloads, ZIP-Erstellungen, Verteilungen; Übertragungen der letzten 24 h | Zähler im Dienst (`sysmon.activity`), Tabelle `transfers` |
| `anfragen_aktiv` | gleichzeitig bearbeitete Web-Anfragen (Obergrenze `MAX_REQUESTS` = 32) | Zähler im Dienst |
| `datenbank` | `journal_mode`, Seitenzahl, Seitengröße | `PRAGMA` |
| `dienste` | `schullinux`, `nginx`, bei Betriebsart ≠ `agent-only` zusätzlich `veyon`: `active`, `inactive`, `failed`, `activating`, `deactivating`, `unbekannt` | `systemctl is-active` (ohne Rechte, 3 s Frist, 15 s zwischengespeichert) |
| `version` | Server, Python, SQLite, Betriebssystem, Kernel, Architektur, Laufzeit des Rechners | `VERSION`, `platform`, `/etc/os-release`, `/proc/uptime` |

## Bewertung in der Oberfläche
Die Kopfzeile fasst zusammen und nennt den Grund. Schwellen (Konstanten oben in `static/system.js`): Dienst nicht `active`, CPU, Arbeitsspeicher oder Speicherplatz über 90 %, ältester offener Auftrag über 120 s. Zustände sind nie nur durch Farbe erkennbar. Die Schwellen sind Anzeigehilfen, keine Alarmierung; es werden keine Benachrichtigungen versendet.

## Grenzen
- Die Anzeige zeigt den Zustand des **Servers**, nicht der Clients (dafür Geräteübersicht und Diagnose).
- CPU-Prozent gilt für den ganzen Rechner, nicht nur für SchulLinux. Auf einem dedizierten Server ist das gewollt.
- Netzraten summieren alle Schnittstellen außer `lo`; auf einem Rechner mit mehreren Schnittstellen zählt Durchgangsverkehr doppelt.
- Kein Verlauf über den Seitenaufruf hinaus (nur ein kurzer Verlauf im Browser). Langzeitwerte liefern `journalctl`, `sar` oder ein vorhandenes Monitoring der Schule.
- Prüfung am echten Debian 13 und am iPad steht aus (PRAXISABNAHME_0.15.0.md). Getestet ist die Auswertung gegen ein nachgebautes `/proc`.
