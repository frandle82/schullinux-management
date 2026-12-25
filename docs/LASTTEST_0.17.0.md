# Lasttest 0.17.0 (SIMULIERT)

**SIMULATION, keine Hardwareabnahme, keine Praxisabnahme.** Alle Werte stammen von einem Entwicklungs-Mac über Loopback; Lasterzeuger (ein Python-Prozess) und Serverprozess laufen auf demselben Rechner. Es gibt keine Messung mit Nginx, mit echtem SFTP, auf Zielhardware (x86-64-Server, Raspberry Pi 5) oder mit echten Clients. Die Hardware-Mindestanforderungen bleiben unverändert; aus diesen Zahlen folgt keine Freigabe. Der **SFTP-Ausführer ist durch eine Attrappe ersetzt** (siehe Methode): die Verteil- und Einsammelzeiten sind festgelegte Parameter, keine Messwerte.

## Meta
| Angabe | Wert |
| Betriebssystem | macOS-27.2.1-arm64-arm-64bit-Mach-O |
| CPU | Apple M4 |
| Kerne | 10 |
| RAM (GiB) | 16.0 |
| Python | 3.14.4 |
| openssl | LibreSSL 3.3.6 |
| Datum | 2026-12-19 |
| VERSION-Datei | 0.16.0 |
| Git HEAD (Stand der Messung) | 85aaeb5 |
| Dateideskriptor-Limit | Lasterzeuger und Serverprozess werden im Werkzeug auf 10240 angehoben (macOS-Standard 256; der Server hielt bei 200 Geräten bis zu 280 Deskriptoren, ohne Anhebung wäre die Stufe 200 nicht durchführbar) |
| Attrappe SFTP | 50.0 MiB/s je Gerät, 0.25 s feste Latenz je Gerät, Einsammeln 2.0 MiB je Gerät, vier parallele Geräte je Auftrag (wie der echte Ausführer) |
| Vierter Übertragungsplatz | im Serverprozess dauernd belegt (simuliert einen laufenden Prüfungsabschluss, `transfers.acquire(exam=True)`); normale Aufträge und Uploads haben damit höchstens 3 Plätze |
| Prüfungsabschluss (e) | nicht gemessen (exams_close.py fehlt im Stand): nicht gemessen |

Rohdaten: `docs/lasttest-0.17.0-simuliert.json`. Wiederholung: `python3 tools/loadtest_files.py --clients 10,25,50,100,200 --json docs/lasttest-0.17.0-simuliert.json` (Dauer rund 5 Minuten; temporäre Datenbank, keine Produktionsdaten, keine Geheimnisse). Selbsttests des Werkzeugs: `python3 -m unittest tests/test_loadtest_files.py`.

## Methode
Je Stufe (10, 25, 50, 100, 200 simulierte Geräte) ein eigener Serverprozess (`manage.py serve` über `tools/loadtest_files.py --serve`, Engine async, echtes mTLS, ein Zertifikat je Gerät, Aufbau über `tools/loadtest_tls.py`). Der Basisverkehr ist der WebSocket-Kanal von 0.16.0 (`ChannelAgent` aus `loadtest_tls.py`, Meldung alle 25 s). Phasen nacheinander:
1. **Leerlauf** (20 s, wie 0.16.0; ein 25-s-Meldetakt ist damit zu rund vier Fünfteln abgedeckt).
2. **Ohne Dateilast** (6 s): alle 2 s eine Sammelnachricht (Aktion `nachricht`) durch die Administration an *alle* Geräte (der Server erlaubt höchstens 100 Empfänger je Anfrage; bei 200 Geräten sind es zwei Anfragen hintereinander). Gemessen: Zustellzeit je Gerät (p50/p95 über alle Geräte und Runden), Zustellzeit bis zum letzten Gerät je Runde und HTTP-Dauer der Bedienaktion.
3. **Upload in Stücken**: drei Lehrkräfte, je zwei parallele Schleifen, je Schleife vier Uploads von 24 MiB (3 Stücke à 8 MiB, Reservierung, `fsync`, SHA-256-Prüfung beim Abschluss, Übernahme). Der erste Upload je Lehrkraft wird im zweiten Stück nach der Hälfte der Bytes hart abgebrochen und über den Statusabruf (`GET /api/uploads/<id>`) ab dem bestätigten Offset wieder aufgenommen.
4. **Mit Dateilast** (14 s, davon 12,5 s Nachrichtenrunden alle 2 s): zwei Lehrkräfte laden fortlaufend hoch und verteilen jede Datei an alle Geräte (Aufträge zu je höchstens 100 Geräten), die dritte reicht alle 3 s ein Einsammeln gegen alle Geräte ein. Damit sind die Plätze (3 normale und der gehaltene vierte) belegt, während die Nachrichten laufen. Am Ende werden offene Aufträge abgebrochen.
5. **Zertifikatserneuerung**: alle Geräte gleichzeitig. Die Agentenkanäle sind dabei beendet. Die Client-Zertifikate sind für den Test auf 30 Tage ausgestellt (Fenster 60 Tage), damit die Erneuerung fällig ist. Echter Weg: `POST /v1/renew` über mTLS mit dem alten Zertifikat, dann `POST /v1/renew/confirm` auf neuer Verbindung mit dem neuen Zertifikat; der Server signiert mit echtem `openssl` (nicht die Serverfunktionen direkt aufgerufen).

Metriken des Serverprozesses im 1-Hz-Takt (`ps`/`lsof`, nur lesender Zugriff auf die Datenbank für die Auftragswarteschlange): CPU in Prozent eines Kerns (Mittel aus CPU-Sekunden, Spitze aus dem Sekundentakt; Werte über 100 % sind mehrere Kerne), RSS, Threads, Dateideskriptoren, WAL-Größe. Die Probenzahl der Upload-Phase ist wegen ihrer Dauer von 0,7 bis 1,2 s zu klein für CPU-Angaben; dort sind Durchsatz und Fehler maßgeblich.

## Ergebnisse je Stufe
### Leerlauf, ohne und mit Dateilast (Serverprozess)
| Geräte | Leerlauf CPU Mittel/Spitze % | Leerlauf RSS MB | ohne Last CPU Mittel/Spitze % | mit Last CPU Mittel/Spitze % | RSS Spitze MB (mit Last) | Threads (Leerlauf/mit Last) | Deskriptoren (Leerlauf/mit Last) | WAL Spitze MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 0,1 / 1,0 | 48,0 | 7,1 / 12,3 | 16,4 / 28,9 | 56,4 | 15 / 31 | 56 / 75 | 0,24 |
| 25 | 0,1 / 1,0 | 54,6 | 8,8 / 16,4 | 19,3 / 32,4 | 63,2 | 16 / 32 | 71 / 97 | 0,79 |
| 50 | 3,3 / 56,5 | 64,2 | 13,2 / 25,5 | 24,0 / 44,4 | 73,5 | 16 / 32 | 96 / 128 | 1,32 |
| 100 | 5,7 / 102,1 | 83,7 | 30,1 / 65,8 | 33,2 / 86,4 | 91,8 | 16 / 32 | 146 / 152 | 2,35 |
| 200 | 10,0 / 181,9 | 121,0 | 65,0 / 167,2 | 60,6 / 124,0 | 130,9 | 16 / 31 | 246 / 280 | 3,96 |

### Zeitkritische Aktion (Sammelnachricht an alle Geräte) mit und ohne Dateilast
| Geräte | Zustellung je Gerät p50 / p95 s ohne Last | dito mit Last (Plätze belegt) | letztes Gerät p50 / p95 s ohne Last | dito mit Last | HTTP-Dauer Bedienaktion p95 s ohne / mit Last | Runden ohne / mit | nicht zugestellt |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 0,034 / 0,105 | 0,029 / 0,098 | 0,104 / 0,142 | 0,069 / 0,137 | 0,028 / 0,021 | 3 / 7 | 0 |
| 25 | 0,035 / 0,086 | 0,041 / 0,096 | 0,061 / 0,151 | 0,118 / 0,148 | 0,016 / 0,019 | 3 / 7 | 0 |
| 50 | 0,054 / 0,115 | 0,063 / 0,114 | 0,151 / 0,16 | 0,147 / 0,194 | 0,019 / 0,019 | 3 / 7 | 0 |
| 100 | 0,093 / 0,158 | 0,078 / 0,177 | 0,188 / 0,241 | 0,213 / 0,251 | 0,029 / 0,026 | 3 / 7 | 0 |
| 200 | 0,142 / 0,259 | 0,169 / 0,339 | 0,324 / 0,41 | 0,536 / 0,634 | 0,118 / 0,08 | 3 / 7 | 0 |

### Upload in Stücken (6 parallele Uploads à 24 MiB, 4 je Schleife)
| Geräte | Uploads fertig | Dauer s | Durchsatz MiB/s | erzwungene Abbrüche / Wiederaufnahme ok | Antworten | Fehler |
| --- | --- | --- | --- | --- | --- | --- |
| 10 | 24 von 24 | 1,19 | 483,4 | 3 / 3 | 200: 75, 201: 24, Verbindungsabbruch: 2 | 0 |
| 25 | 24 von 24 | 1,17 | 491,8 | 3 / 3 | 200: 75, 201: 24, Verbindungsabbruch: 2 | 0 |
| 50 | 24 von 24 | 0,69 | 838,7 | 3 / 3 | 200: 75, 201: 24 | 0 |
| 100 | 24 von 24 | 1,19 | 484,3 | 3 / 3 | 200: 75, 201: 24, Verbindungsabbruch: 1 | 0 |
| 200 | 24 von 24 | 0,67 | 856,5 | 3 / 3 | 200: 75, 201: 24 | 0 |

### Dateilast bei belegten Plätzen (15,5 s)
| Geräte | Aufträge eingereicht (Verteilen / Einsammeln) | Warteschlange max / laufend max | Uploads fertig während der Last | Verbindungsabbrüche (Antwort 429 vor dem Lesen des Stücks) + 429-Wiederholungen | Einreichung abgewiesen (429) | 507 | Verteildurchsatz simuliert MB/s | Fehler der Lehrkräfte |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 19 / 5 | 1 / 3 | 19 | 60 | 0 | 0 | 259,8 | 0 |
| 25 | 8 / 5 | 3 / 3 | 8 | 57 | 0 | 0 | 255,2 | 1 (Upload-Zeitlimit) |
| 50 | 4 / 5 | 1 / 3 | 4 | 62 | 0 | 0 | 247,4 | 2 (Upload-Zeitlimit) |
| 100 | 3 / 5 | 4 / 3 | 3 | 56 | 0 | 0 | 247,5 | 2 (Upload-Zeitlimit) |
| 200 | 4 / 9 | 8 / 3 | 2 | 57 | 1 | 0 | 123,7 | 2 (Upload-Zeitlimit) |

### Zertifikatserneuerung (alle Geräte gleichzeitig, echtes mTLS)
| Geräte | erfolgreich | Dauer gesamt s | je Gerät p95 s | Signaturen (Datenbank) | openssl-Aufrufe Server / gleichzeitig max | Server-CPU Mittel % | RSS danach MB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 10 von 10 | 0,24 | 0,233 | 10 | 100 / 4 | 89,5 | 57,6 |
| 25 | 25 von 25 | 0,524 | 0,49 | 25 | 250 / 4 | 90,3 | 64,5 |
| 50 | 50 von 50 | 1,05 | 0,998 | 50 | 500 / 4 | 97,4 | 81,9 |
| 100 | 100 von 100 | 2,308 | 2,243 | 100 | 1000 / 4 | 106,2 | 117,0 |
| 200 | 200 von 200 | 5,486 | 5,35 | 200 | 2000 / 4 | 107,3 | 187,5 |

Fehler im Agentenverkehr (Kanal): 0 in allen Stufen; Meldungen beantwortet: 110, 300, 600, 1200, 2400. Ausgefallene oder abgebrochene Stufen: keine; Stufe 200 war durchführbar (Deskriptor-Limit angehoben).

## Vergleich mit 0.16.0 (Kanal, gleiche Methodik des Basisverkehrs, anderer Zeitpunkt)
Quelle 0.16.0: `docs/lasttest-0.16.0-transport.json` (Verbindung „channel“, nur dokumentierte Zahlen; der Stand 0.16.0 wurde nicht erneut gestartet). Die Werte stammen von verschiedenen Läufen auf demselben Rechner; Streuung von einigen Prozent bis zu mehreren Punkten CPU ist normal, vor allem bei kurzen Fenstern.

### Basiszahlen
| Geräte | Leerlauf CPU 0.16.0 → 0.17.0 % | Leerlauf RSS MB 0.16.0 → 0.17.0 | Betrieb CPU 0.16.0 → 0.17.0 (ohne Dateilast) % | Betrieb RSS MB 0.16.0 → 0.17.0 | Zustellung letztes Gerät 0.16.0 Median / max s | Zustellung letztes Gerät 0.17.0 p50 / max s (alle Geräte, ohne Dateilast) |
| --- | --- | --- | --- | --- | --- | --- |
| 10 | 0,1 → 0,1 | 44,9 → 48,0 | 3,7 → 7,1 | 47,0 → 49,3 | 0,1 / 0,13 | 0,104 / 0,142 |
| 25 | 0,8 → 0,1 | 49,7 → 54,6 | 5,8 → 8,8 | 51,2 → 55,4 | 0,16 / 0,2 | 0,061 / 0,151 |
| 50 | 1,6 → 3,3 | 59,6 → 64,2 | 8,6 → 13,2 | 61,7 → 65,4 | 0,25 / 0,29 | 0,151 / 0,16 |
| 100 | 3,3 → 5,7 | 78,8 → 83,7 | 9,1 → 30,1 | 80,4 → 84,4 | 0,25 / 0,27 | 0,188 / 0,241 |
| 200 | 5,0 → 10,0 | 116,4 → 121,0 | 12,1 → 65,0 | 117,9 → 122,1 | 0,25 / 0,29 | 0,324 / 0,41 |


**Einschränkungen des Vergleichs:** (1) Die Last der Betriebsphase ist nicht gleich: 0.16.0 schickte alle 4 s drei Sammelaktionen an je höchstens 50 Geräte (höchstens 150 Zustellungen), 0.17.0 schickt alle 2 s eine Nachricht an *alle* N Geräte (bei 200 Geräten also rund 2,7-mal so viele Zustellungen je Sekunde). Der Anstieg der Betriebs-CPU ist damit vor allem eine andere Last und kein Regressionsnachweis; die Zeit bis zum letzten Gerät ist wegen der höheren Gerätezahl je Runde ebenfalls nur eingeschränkt vergleichbar (bei 200 Geräten zwei Anfragen hintereinander). (2) Das Betriebsfenster ist mit 6 s (drei Runden) kurz. (3) Der Leerlauf beider Läufe ist mit 20 s angesetzt, enthält aber je nach Phase des 25-s-Meldetakts einen Schub oder keinen; die Spitzenwerte (bis 182 % bei 200 Geräten) sind solche Schübe. (4) Ein erster Lauf mit nur 4 s Leerlauf (Meldetakt verfehlt, CPU 0,0 %) wurde verworfen und mit 20 s wiederholt.

**Lesart:** Der Leerlauf liegt bei 50 bis 200 Geräten etwa beim Eineinhalb- bis Zweifachen der 0.16.0-Zahlen (200 Geräte: 5,0 → 10,0 % eines Kerns), der Speicher im Leerlauf um 4 bis 6 MB höher (200 Geräte: 116 → 121 MB), die Threadzahl unverändert bei 16. Ob das Streuung oder eine echte Mehrlast (z. B. Zertifikatsprüfung je Verbindung, neue Tabellen) ist, wurde **nicht untersucht**; zur Klärung wäre ein Wiederholungslauf beider Stände direkt nacheinander nötig (hier bewusst nicht gestartet). Die Zustellzeit im Betrieb bleibt in derselben Größenordnung (unter 0,5 s bis zum letzten Gerät bei 200 Geräten, ohne Dateilast).

## Auffälligkeiten
1. **Uploads verhungern, solange Verteilungen die normalen Plätze halten (Risiko 8 des Konzepts bestätigt).** Jeder Upload-Abschnitt belegt einen Platz ohne Wartezeit (`transfer_lane("upload")`); drei laufende Verteilungen/Einsammelaufträge halten alle drei normalen Plätze minutenlang. Der Server antwortet mit 429 und schließt die Verbindung, **bevor er den Abschnitt liest**; der Client sieht je nach Zeitpunkt einen Verbindungsabbruch („Broken pipe“/„Connection reset“) statt der 429-Antwort. In den 14 s mit Dateilast kamen nur noch 19 (10 Geräte), 8, 4, 3 und 2 (200 Geräte) von zwei Lehrkräften angestoßene Uploads durch; ab 25 Geräten lief mindestens ein Upload in das 14-s-Zeitlimit des Werkzeugs. Das Werkzeug wiederholt nach 0,5 s (die echte Oberfläche sollte `Retry-After: 5` beachten, das Werkzeug tut das bewusst nicht; die Zahl der Wiederholungen ist daher eine Obergrenze). Empfehlung (nicht Teil dieses Auftrags): kurze Wartezeit für Upload-Abschnitte, Platzanteil für Uploads oder Antwort mit Lesen/Verwerfen des Abschnitts.
2. **Empfängergrenze 100 je Anfrage** (`app.device_ids`): „alle 200 Geräte“ braucht zwei Anfragen; das gilt für Aktionen, Verteilen und Einsammeln. Bei der Oberfläche prüfen, dass die Auswahl über 100 Geräte aufgeteilt wird.
3. **Zustellzeit unter Dateilast** steigt moderat (200 Geräte, Zustellung je Gerät p95: 0,26 → 0,34 s; bis zum letzten Gerät p95: 0,41 → 0,63 s; HTTP-Dauer der Aktion p95 0,12 → 0,08 s, also im Rahmen der Streuung). Nachrichten belegen keinen Platz (`POOL_ACT`); der Befund P0 (107 s Zustellverzug aus der Praxisabnahme 0.16.0, Konzept Abschnitt 9) ist hier **nicht reproduziert und nicht widerlegt**, weil der Verzug dort an echten Geräten und echtem SFTP auftrat.
4. **Warteschlange:** bei 100 und 200 Geräten staut sie sich (max. 4 bzw. 8 wartend); bei 200 Geräten wurde ein Einsammeln mit 429 abgewiesen (Grenze je Lehrkraft 5 oder insgesamt 20 wartende Aufträge). 507 trat nicht auf (die Platte war frei; Reservierungs- und Quotenfälle wurden nicht erzwungen).
5. **Zertifikatserneuerung:** alle Erneuerungen gelingen (bis 200 Geräte gleichzeitig, keine Fehler, je Gerät Zustand `active`/Vorgänger `retiring`), aber die Signatur ist serialisiert: die Gesamtdauer wächst linear (rund 27 ms je Gerät: 0,24 s bei 10, 5,5 s bei 200 Geräten); der Server liegt dabei bei rund 100 % eines Kerns. Je Erneuerung entstehen zehn `openssl`-Aufrufe (2000 bei 200 Geräten, bis zu vier gleichzeitig; Zählung im Serverprozess, Verhalten unverändert). Bei 200 Geräten sind rund 5 s Wartezeit je Gerät unkritisch, weil Agenten die Erneuerung mit Zufallsverzögerung über Tage verteilen.
6. **Ressourcen:** Dateideskriptoren des Servers 56 bis 280 (200 Geräte), das Limit der Unit `systemd/schullinux.service` ist `LimitNOFILE=4096` und reicht für 200 Geräte mit großem Abstand; ohne Anhebung auf einem macOS-Standardlimit von 256 wäre Stufe 200 gescheitert. Threads: 16 im Leerlauf, 31 bis 32 mit Dateilast (je Platz ein Ausführer plus Auftragsthreads). WAL höchstens rund 4 MB. RSS 121 MB (Leerlauf) bis 131 MB (Dateilast) bei 200 Geräten, 188 MB nach der Erneuerung (Zertifikatsverwaltung, keine Freigabe geprüft).
7. **Upload-Durchsatz** 480 bis 860 MiB/s bei 6 parallelen Uploads auf dem lokalen SSD-Volume: **nicht auf Zielhardware übertragbar**. `fsync` kehrt auf macOS früher zurück als auf Linux (der Gerätepuffer wird nicht geleert), und Loopback hat keine Netzgrenze. Die Wiederaufnahme nach erzwungenem Abbruch funktionierte in allen 15 Fällen (Offset gleich bestätigtem Stand, anschließende SHA-256-Prüfung des Servers erfolgreich).
8. `manage.py serve` startet den Taktgeber der Warteschlange (`transfers.start()`) nicht; im Test arbeiteten die Aufträge sich über den Anstoß bei jeder Einreichung und am Ende jedes Auftrags ab. Ob der Takt für Ablauf wartender Aufträge (30 min) und Neustart anderer Prozesse im Betrieb anderswo gestartet wird, ist im Quelltext zu prüfen (nur `app.py` im `__main__`-Zweig ruft ihn auf); keine Messung, nur Hinweis.

## Grenzen und nicht Durchgeführtes
- **Simulation:** ein Rechner (Apple M4, 10 Kerne, 16 GB), Loopback; Lasterzeuger und Server konkurrieren um dieselben Kerne (die Lasterzeugung verfälscht besonders bei 200 Geräten und beim Upload die Spitzenwerte). Es gilt weder für x86-64-Server noch Raspberry Pi 5 noch für Linux/systemd.
- **Nginx nicht erfasst** (Pufferung großer Uploads, `client_max_body_size`, Zeitlimits; dazu `tests/test_nginx_uploads.sh`), **kein echtes SFTP** (Verbindungsaufbau, Chroot, Rücklesen, Geräte-Ausfälle, Verteilzeit je Gerät sind Annahmen der Attrappe), **keine echten Clients** (Agentenverhalten bei 429, Wiederaufnahme im Browser, WLAN).
- **(e) Prüfungsabschluss nicht durchgeführt:** `exams_close.py` fehlt im Stand (Git HEAD der Messung). Damit fehlen auch die Prioritätsregeln unter Last (Abschluss wartet höchstens 120 s auf einen Platz, bevorzugter reservierter Platz); der vierte Platz wurde nur als dauernd belegt simuliert.
- Nicht gemessen: Sperre (nur Nachricht als zeitkritische Aktion), Dateigrößen über 24 MiB und der Höchstwert 100 MiB, Quoten- und Reservierungsablehnung (507), Abbruch laufender Aufträge unter Last (nur Abbruch am Ende ohne Auswertung), Neustart des Servers mit offenen Aufträgen/Uploads (`unknown`-Übergänge, nur funktional in `tests/test_transfers.py`), Wiederverbindungsschwall, Dauerlast über 30 Minuten, Erneuerung bei gleichzeitigem Kanalverkehr (Kanäle waren beendet), `Retry-After`-Verhalten, Bibliothek (`library.py`), Einsammeln mit echten Bytes und ZIP/Archiv.
- Zeit je Stufe: 20 s Leerlauf + 6 s ohne + etwa 1 s Upload + 14 s mit Dateilast = rund 41 s Messzeit, dazu Aufbau (Zertifikate), Erneuerung und Abbau; Gesamtdauer je Stufe 49 bis 67 s.

## Nachlauf C17-003 (Abnahmekandidat, 19.12.2026)
Die unabhängige Prüfung (C17-003) reproduzierte bei 100 und 200 Clients je zwei Upload-Zeitlimits der Lehrkräfte bei belegten Plätzen. **Reproduktion auf dem unveränderten Stand** (`d53df43`, gleiche Attrappe, `python3 tools/loadtest_files.py --clients 100,200`): bei 100 Clients zwei Zeitlimits, bei 200 Clients zwei Zeitlimits und zwei abgewiesene Einreichungen (HTTP 429). **Ursache** laut Quellcode und Messung: Verteil- und Einsammelaufträge für 100 Geräte laufen Sekunden bis Minuten und hielten alle drei normalen Plätze; jeder Upload-Abschnitt braucht für wenige Sekunden einen Platz, wartet höchstens 8 s und erhält dann 429, bis der Auftragsstau einen Platz freigibt. **Korrektur:** normale Aufträge belegen höchstens `lanes − lanes_exam_reserved − 1` Plätze (Standard 2); der letzte normale Platz bleibt Upload-Abschnitten und anderen kurzen synchronen Aufrufen (`transfers.job_lanes`, `docs/FILE_TRANSFER.md`). Der reservierte Abschlussplatz ist unverändert. Ein zunächst erwogener Vorrang wartender Abschnitte vor neuen Aufträgen änderte das Ergebnis nicht und wurde verworfen.

**Messung auf dem Kandidaten** (Inhaltscommit `c51f7ea`, Rohdaten `docs/lasttest-0.17.0-kandidat-simuliert.json`, Wiederholung: `python3 tools/loadtest_files.py --clients 10,25,50,100,200 --json <Datei>`, rund 5 Minuten): in allen Stufen **0 Upload-Zeitlimits der Lehrkräfte**, 0 Agentenfehler, Erneuerung 10/10 bis 200/200, Wiederaufnahme der Abbrüche 3/3 je Stufe; gleichzeitig laufende Aufträge höchstens 2. Zustellung je Gerät p95 (mit Dateilast) 0,11 bis 0,42 s, bis zum letzten Gerät p95 0,17 bis 0,65 s, HTTP-Dauer der Bedienaktion p95 0,06 bis 0,30 s (Streuung groß, ein Rechner).

**Kosten und Grenzen (ehrlich):** (1) Weniger parallele Aufträge: im 14-s-Fenster fertige Teilaufträge bei 100 Clients 266 statt 360, bei 200 Clients 378 statt 478 (vorher/nachher, ein Lauf je Stufe, Streuung unbekannt). (2) Bei 200 Clients wurde im Fenster kein Verteilauftrag fertig: Einsammeln (P1) hat Vorrang vor Verteilen (P2) und die dritte Lehrkraft reicht alle 3 s ein; das ist die bestehende Prioritätsregel, kein Ergebnis dieser Korrektur, und `Verteildurchsatz 0,0` ist dort kein Messwert. (3) Die HTTP-429-Antworten „Einreichung abgewiesen“ (`distribute_429`, 600 bis 1100) sind die Warteschlangenbegrenzung (höchstens 5 offene Aufträge je Benutzer, 20 insgesamt): Weil Uploads jetzt sofort gelingen, reicht die Lastschleife ohne Pause ein; sie belegen keinen Fehler der Plätze, wohl aber, dass die Begrenzung greift. (4) **Simulation, keine Hardwareabnahme**: echtes SFTP, Nginx und Zielhardware können das Verhältnis ändern. Die 50-Clients/3-Lehrkräfte/30-Minuten-Prüfung auf Zielhardware bleibt offen (PRAXISABNAHME_0.17.0.md, A9).

## Abnahme
Keine Praxisabnahme. Die Zahlen belegen nur, dass die Mechanik (Upload in Stücken mit Wiederaufnahme, Aufträge/Plätze, Erneuerung über echtes mTLS) bis 200 simulierte Geräte auf einem Entwicklungsrechner ohne Fehler und ohne Verlust von Zustellungen arbeitet, und benennen den Engpass bei Uploads gegenüber langen Aufträgen (Auffälligkeit 1). Praxisabnahme mit Zielhardware, Nginx und echtem SFTP bleibt offen (`docs/archiv/PRAXISABNAHME.md`).
