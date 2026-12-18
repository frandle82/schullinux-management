# Lasttest 0.16.0 (SIMULIERT)

**Alle Werte stammen aus Simulationen auf einem Entwicklungs-Mac (Darwin arm64, Python 3.14.4, Loopback, Lasterzeuger und Server auf demselben Rechner).** Es gibt keine Messung auf x86-64-Serverhardware, auf einem Raspberry Pi 5 oder mit echten Clients. Die Hardware-Mindestanforderungen bleiben unverändert. Schwankungen von einigen Prozent sind normal (der Rechner war nicht frei von anderer Arbeit; ein erster Durchlauf mit teils älterem Code wurde verworfen und wiederholt).

## Verfahren
`python3 tools/loadtest_tls.py --transport longpoll,keepalive,channel --clients 10,25,50,100,200 --seconds 40` (Serverprozess `manage.py serve` mit `engine: async`, echtes mTLS, ein Zertifikat je Gerät, drei Lehrkräfte lösen alle 4 s Sammelaktionen auf bis zu 50 Geräte aus). Vergleichsbasis: derselbe Aufruf ohne `--transport` mit dem Stand 0.15.0 (`git archive ebbbde9`), Engines `threads` und `async`. Rohdaten: `lasttest-0.16.0-transport.json`, `lasttest-0.16.0-baseline-0.15.0.json`. Werte: CPU in % eines Kerns, RSS in MB, Zustellung = Median bis zum letzten Gerät.

**Verbindungsarten:** *Langabfrage* = Stand 0.15.0/Agent 0.7.2 (neue TLS-Verbindung je Meldung, `wait=25`); *Keep-Alive* = HTTP/1.1 auf offener Verbindung (Messoption); *Kanal* = WebSocket (0.16.0, Meldung alle 25 s, Aufträge per Push).

## Vergleich der Verbindungsarten (engine async)
| Clients | Leerlauf-CPU Langabfrage / Keep-Alive / Kanal | Betrieb-CPU L / K / Kanal | RSS Betrieb L / K / Kanal | Zustellung (Median) L / K / Kanal |
|---|---|---|---|---|
| 10 | 1,2 / 1,2 / **0,1** | 3,7 / 3,2 / 3,7 | 46 / 46 / 47 | 0,09 / 0,09 / 0,10 s |
| 25 | 3,7 / 4,0 / **0,8** | 6,6 / 4,4 / 5,8 | 65 / 52 / 51 | 0,19 / 0,14 / 0,16 s |
| 50 | 7,3 / 6,9 / **1,6** | 11,0 / 6,5 / 8,6 | 88 / 62 / 62 | 0,29 / 0,20 / 0,25 s |
| 100 | 12,8 / 12,4 / **3,3** | 10,6 / 8,6 / 9,1 | 159 / 81 / 80 | 0,24 / 0,27 / 0,25 s |
| 200 | 23,5 / 22,1 / **5,0** | 19,9 / 16,9 / 12,1 | 196 / 120 / 118 | 0,26 / 0,22 / 0,25 s |

Fehler: 0 in allen Läufen. Server-Threads: 16 in allen Läufen (unabhängig von der Gerätezahl).

**Auswertung:** Keep-Alive ändert den Leerlauf kaum (der TLS-Handschlag ist nicht der Kostentreiber), spart aber Speicher. Der Kanal senkt die Leerlauf-CPU je nach Gerätezahl auf rund ein Fünftel (200 Geräte: 23,5 → 5,0 %), weil auch der 5-Sekunden-Rückfragetakt je offener Meldung entfällt; im Betrieb mit Sammelaktionen sinkt die CPU bei 200 Geräten um etwa 40 %. Die Zustellzeit ist in allen Varianten im Bereich von 0,1–0,3 s (Simulation, Loopback), der Kanal bringt hier keinen messbaren Vorteil. Entscheidung für WebSocket: weniger Leerlauflast, Push, Empfangsbestätigung und sofortiger Widerruf; Keep-Alive bietet davon nichts.

## Vergleich gegen 0.15.0 (Engine threads / async, Langabfrage) und 0.16.0 (async, Kanal)
| Clients | 0.15.0 threads: Leerlauf / Betrieb CPU, Threads | 0.15.0 async: Leerlauf / Betrieb CPU | 0.16.0 Kanal: Leerlauf / Betrieb CPU |
|---|---|---|---|
| 10 | 0,9 / 3,8, 14 | 1,0 / 3,8 | 0,1 / 3,7 |
| 25 | 3,6 / 9,3, 29 | 3,6 / 5,7 | 0,8 / 5,8 |
| 50 | 4,7 / 17,1, 54 | 6,8 / 9,5 | 1,6 / 8,6 |
| 100 | 8,8 / 47,7, 104 | 11,0 / 10,4 | 3,3 / 9,1 |
| 200 | 17,0 / 68,3, 204 | 20,0 / 19,2 | 5,0 / 12,1 |

Gegenüber dem 0.15.0-Thread-Server sinkt der Betrieb bei 200 Geräten von 68 auf 12 % eines Kerns und die Threadzahl von 204 auf 16; gegenüber 0.15.0 async sinkt der Leerlauf um rund drei Viertel. Der Speicher des Kanalbetriebs (200 Geräte, 118 MB) liegt unter dem der 0.15.0-Langabfrage (188 MB).

## Nicht gemessen (offen, PRAXISABNAHME_0.16.0.md)
Raspberry Pi 5 und ARM-Server, x86-64 mit 4 Kernen/4 GB, echte Clients und WLAN, Verbindungsabbrüche und WLAN-Wechsel unter Last, Serverneustart mit 200 Kanälen (Wiederverbindungsschwall), Widerruf unter Last, Dateiübertragungen unter Last, Dauerlast über 30 Minuten, Livebild (läuft direkt zwischen Client und Browser). Verbindungsabbruch, Serverneustart-Semantik, Widerruf und Ablösung sind **nur funktional** durch Tests geprüft (`tests/test_agent_channel.py`), nicht als Last.

## Regressionstests
`bash scripts/test.sh` (mit `CHROMIUM_BIN` auf Chrome): siehe CURRENT_STATE.md; alle Python-, Installer-, Update-, Profilreset- und Browsertests erfolgreich, 86 übersprungen (Unterklassen, die nur Empfangstests des Servers wiederholen).
