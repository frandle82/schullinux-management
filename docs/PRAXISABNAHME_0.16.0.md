# Praxisabnahme 0.16.0 (persistenter Agentenkanal, Stabilisierung, Dateiübertragung)

**Status: teilweise durchgeführt.** Die unten dokumentierten Ergebnisse stammen ausschließlich von nichtproduktiven Testsystemen am 18.12.2026. Bis zum Abschluss aller Szenarien gilt 0.16.0 als nicht praktisch erprobt; die Hardware-Mindestanforderungen (HARDWARE_REQUIREMENTS.md) bleiben unverändert. Ein Punkt gilt nur als bestanden, wenn das Ergebnis am echten Gerät beobachtet wurde. Simulierte Werte stehen in LASTTEST_0.16.0.md und ersetzen keinen dieser Punkte.

## Testumgebung (auszufüllen)
| Rolle | Gerät | Eintrag |
| --- | --- | --- |
| Server x86-64 | 4 Kerne, 4 GB RAM, SSD (Zielwert dieser Version) | CPU, RAM, Datenträger, Debian-Version, Commit |
| Server Raspberry Pi 5 | 4 GB oder 8 GB, SSD oder SD | Netzteil, Kühlung, Datenträger |
| Clients | mindestens 2 echte Xubuntu-Clients (Agent 0.7.2 und 0.8.0 gleichzeitig), für Last ein zweiter Rechner mit `tools/loadtest_tls.py` | |
| Verwaltung | iPad (Safari), PC-Browser | |

Tatsächlich verwendet: Debian 13 (x86-64, 1 CPU-Kern, 967 MiB RAM) als Managementserver und zwei registrierte Ubuntu-26.04.1-Testclients. Die Zielhardware und ein iPad waren nicht verfügbar. Der Server lief mit `engine: async`, `LimitNOFILE=524288`; das Update ergänzte `X-Real-IP` und sicherte die vorherige Nginx-Konfiguration.

Vorbereitung: Sicherung prüfen, `sqlite3 /var/lib/schullinux/db.sqlite ".backup /root/vor-0.16.0.sqlite"`, Version und Commit notieren, `"engine": "async"` in `/etc/schullinux/agent.json` setzen, `X-Real-IP` in der Nginx-Konfiguration ergänzen (`proxy_set_header X-Real-IP $remote_addr;`, danach `nginx -t` und Neuladen), `LimitNOFILE` des Dienstes prüfen (mindestens 4096).

## Szenarien (je Ergebnis: bestanden / nicht bestanden / nicht durchführbar, Beobachtung, Datum)
**Installation, Update, Rollback**
1. Neuinstallation auf leerem Debian 13 mit `scripts/install.sh`: Dienst startet, `agent_channel.py` ist installiert (Dateiliste), `/api/health` meldet die Version.
2. Serverupdate 0.15.0 → 0.16.0 mit `sudo schullinux-update vX.Y.Z`: Daten, Zertifikate, Geräte unverändert; Agenten 0.7.2 bleiben online (Langabfrage).
3. Rückkehr auf 0.15.0: Dienst startet, Agenten 0.8.0 fallen ohne Eingriff auf die Langabfrage zurück (Journal: kein Kanal, Gerät bleibt „verbunden“).
4. Agent-Update 0.7.2 → 0.8.0 über die zentrale Verteilung an einen Testclient; Gerät zeigt danach `channel: true` (`GET /api/agents`, Administrator) bzw. `agenten.kanaele` in `/api/system`; Rollback des Agent-Pakets auf 0.7.2 über „Wiederherstellen“.
5. `.deb` (Client-Paket, entsteht erst bei `/prepare-release`): Neuinstallation und Diagnose „Sitzungs-Agent“ und „update_keys“ (archiv/PRAXISABNAHME_0.14.0.md, Szenarien zur Diagnose).

**Kanal und Zustellung**
6. Auftragszustellung: Nachricht, Sperren/Entsperren, Screenshot an einen Client mit Kanal: Zustellzeit unter 1 s ohne Abfragetakt; Ergebnis im Dashboard.
7. Verbindungsabbruch: Kabel/WLAN am Client 20 s trennen, wieder verbinden: Gerät wird wieder „verbunden“, Kanal neu; **ein während der Trennung gesendeter Auftrag** bleibt `pending` und wird einmal zugestellt oder verfällt nach 120 s (nie doppelt).
8. WLAN-Wechsel (Roaming, zweiter Access Point oder anderes Netz): Kanal baut sich neu auf, höchstens ein Auftrag `unknown`, keine Doppelausführung.
9. Serverneustart mit laufendem Auftrag (`systemctl restart schullinux` kurz nach dem Senden): Auftrag wird `unknown` und sichtbar, nie wiederholt; Agenten verbinden sich innerhalb von 5–10 s neu.
10. Client-Absturz: Agent-Dienst während eines Auftrags beenden (`kill -9`), neu starten: Auftrag bleibt `unknown`, wird nicht erneut ausgeführt (`/var/lib/schullinux-agent/seen.json` enthält die ID).
11. Zertifikatswiderruf im Dashboard: Kanal wird binnen weniger Sekunden getrennt, erneutes Verbinden liefert 403; Neuregistrierung mit Code funktioniert.
12. Hartes Abschalten des Servers (Stromtrennung am Testserver) mit zugestelltem Auftrag: nach Neustart `PRAGMA integrity_check` = ok, Auftrag `unknown`.
13. Zwei Agenten mit derselben Identität (Image-Klon): Kanäle lösen sich gegenseitig ab, das Dashboard zeigt „doppelte Identität vermutet“, kein Auftrag wird doppelt ausgeführt.
14. `"channel": false`: alle Agenten arbeiten per Langabfrage weiter.

**Last und Hardware**
15. 25, 50 echte oder simulierte Clients, drei Lehrkräfte, 30 Minuten Mischlast (Vorschau, Sperren, Nachricht, Verteilen, Einsammeln) auf dem x86-64-Server mit 4 Kernen/4 GB: CPU (Mittel und Spitze), RSS, Threads, Dateideskriptoren, WAL-Größe, p95 der Bedienaktionen; Freigabeschwellen aus HARDWARE_REQUIREMENTS.md.
16. Dasselbe auf dem Raspberry Pi 5 (SD und SSD getrennt), Temperatur nach 30 Minuten, `synchronous=FULL` unverändert.
17. 100 und 200 simulierte Clients von einem zweiten Rechner (`tools/loadtest_tls.py --transport channel`); als Simulation kennzeichnen.
18. Vergleich gegen 0.15.0 auf derselben Hardware (Leerlauf-CPU, Zustellzeit, RSS).

**Dateien**
19. Prüfungsende mit Einsammeln bei blockierten Übertragungsplätzen (vier lange Uploads): Sperre erfolgt, Meldung „nicht eingesammelt“, erneutes Einsammeln danach möglich.
20. Verteilen einer großen Datei, Netz am Client unterbrechen: keine abgeschnittene Datei im Schülerordner; `.part-*` im Chroot bleibt ggf. liegen (bekannt).
21. ZIP-Download mit Unterbrechung und Fortsetzung (Browser, `curl -C -`, iPad/Safari): Datei vollständig, Prüfsumme gleich.
22. Einsammeln unter Last (fremde Übertragung läuft) und Zeitmessung ZIP-Erstellung (Stufe 1) für 25 Abgaben à 50 MB.

**Oberfläche**
23. iPad/Safari: Systemzustand, Geräteübersicht, Nachricht, Livevorschau unverändert bedienbar (keine Oberflächenänderung in dieser Version).

## Ergebnisse
| Nr | Ergebnis | Beobachtung | Datum |
| --- | --- | --- | --- |
| 1 | offen | Neuinstallation auf leerem Debian-13-System nicht durchgeführt. | |
| 2 | bestanden | Update 0.15.0 → 0.16.0 über `schullinux-update v0.16.0`; Health 0.16.0, beide Dienste aktiv, Datenbankintegrität `ok`, zwei bestehende 0.7.2-Agenten wieder verbunden und Nachricht an beide erfolgreich. | 2026-12-18 |
| 3 | offen | Rückkehr des Servers auf 0.15.0 mit einem 0.8.0-Agenten nicht wiederholt. | |
| 4 | bestanden | Client1 0.7.2 → 0.8.0 zentral aktualisiert; `channel: true` und `agenten.kanaele: 1`. Danach zentral auf 0.7.2 wiederhergestellt; verbunden, `channel: false`. | 2026-12-18 |
| 5 | nicht durchführbar | Das 0.16.0-Clientpaket wurde auf dem Testserver nicht erzeugt; keine Neuinstallation mit `.deb`. | |
| 6 | bestanden | Mit Agent 0.8.0/Kanal: Nachricht bestätigt; Sperren 0,528 s, Entsperren 0,408 s, Screenshot als JPEG (13.842 Byte). | 2026-12-18 |
| 7 | teilweise | Agentendienst statt WLAN für den Ausfall gestoppt. Auftrag blieb `pending` und wurde nach der Wiederverbindung genau einmal erfolgreich ausgeführt; die tatsächliche Zustellung erfolgte nach 107 s und ist damit auffällig langsam. Kabel-/WLAN-Trennung nach exakt 20 s noch offen. | 2026-12-18 |
| 8 | offen | Kein zweites Netz bzw. Access Point für Roaming-Test. | |
| 9 | offen | Serverneustart mit laufendem Kanalauftrag nicht geprüft. | |
| 10 | offen | `kill -9` des Client-Agenten mit `seen.json`-Prüfung nicht durchgeführt. | |
| 11 | offen | Widerruf und Wiederregistrierung wurden für 0.15.0 geprüft, nicht mit offenem 0.16.0-Kanal. | |
| 12 | offen | Stromtrennung mit zugestelltem Auftrag nicht durchgeführt. | |
| 13 | nicht durchführbar | Kein Image-Klon bzw. kein zweiter Agent mit derselben Identität vorbereitet. | |
| 14 | teilweise | Zwei 0.7.2-Agenten blieben nach dem Serverupdate per Langabfrage verbunden. Die explizite Servereinstellung `channel: false` wurde nicht gesetzt. | 2026-12-18 |
| 15–18 | offen | Zielhardware (4 Kerne/4 GB), Raspberry Pi 5 und Lastgenerator auf zweitem Rechner nicht vorhanden. | |
| 19–22 | offen | Transfer- und Prüfungsabschluss-Lasttests nicht durchgeführt; nur zwei Clients verfügbar. | |
| 23 | nicht durchführbar | Kein iPad/Safari verfügbar. | |

## Zusätzliche Prüfpunkte (Entscheidungen vom 18.12.2026)
- **Verzeichniskonzept:** Migration auf einem Bestandsclient; bearbeitete Datei in `~/Unterricht` bleibt bei neuerem Original erhalten und die neue Fassung erscheint als „Name (neu von Lehrkraft).ext“; `~/Arbeitsdateien` überlebt den Profilreset (Sicherung `arbeit/`); Path-Unit löst nach Reset und Änderung in `~/Abgabe` aus; LibreOffice mit Ordner 0555.
- **Prüfungsabschluss:** automatisches und manuelles Ende mit 25 Geräten: Manifest `complete=true` innerhalb von 90 s, Ergebnis je Gerät `ok`; Gerät mit fehlendem Manifest (Profilreset) zeigt „unverifiziert“; Teilergebnis bleibt als Archiv erhalten; Sperre auch bei Fehler; `sftp ls -1` mit Punktdateien und `rename` nach `-rm` im Chroot.
- **Aufbewahrung:** `manage.py retention-run --dry-run` gegen Testdaten; Fristen ändern; Archive abgelaufen, aber nicht heruntergeladen, bleiben (Meldung „ungesichert“); Export-Liste `/api/retention/expiring`.
- **Nginx-Ergänzung:** `bash deployment/server/nginx-real-ip.sh --check` auf dem Testserver, dann Update über `schullinux-update`; Rollback mit absichtlich defekter Konfiguration prüfen; danach fehlgeschlagene Registrierungen von zwei Adressen getrennt gezählt.
- **Release-Schlüssel:** `agentpkg.py check --release` schlägt mit Entwicklungsschlüssel fehl (erwartet).
- **Hardware-Mindestanforderungen** bleiben unverändert, bis die praktischen Lasttests (50 Clients, 3 Lehrkräfte, x86-64 und Raspberry Pi 5) erfolgreich sind.
