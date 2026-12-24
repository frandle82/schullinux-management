# Betriebsarten des Agentenservers: Thread-Server und Async-Server

Entscheidung Andreas (2026-12-19): **Der Thread-Server bleibt Standard.** Die praktische Abnahme von 0.16.0 deckt den Async-Server mit WebSocket-Kanal nicht ausreichend ab (offen: Serverneustart, Prozessabbruch, Stromunterbrechung, Widerruf bei offenem Kanal, Klonverhalten, Zustellverzug 107 s, Lasttests auf Zielhardware). Über einen künftigen Standard wird nach der unabhängigen Abnahme von 0.17.0 durch Codex entschieden. Beide Betriebsarten bleiben erhalten und sind in 0.17.0 gleich getestet (Zertifikatserneuerung, Authentifizierung).

## Aktivierung des Async-Servers
1. Python 3.11 oder neuer auf dem Server (sonst fällt `agent_server.config()` mit Warnung auf `threads` zurück).
2. `/etc/schullinux/agent.json`: `"engine": "async"`. Optional `"channel": true|false` (persistenter WebSocket-Kanal, Standard an, nur mit `async`), `max_connections` (8–4000), `per_address` (1–1000).
3. Dateideskriptoren: `LimitNOFILE` des Dienstes mindestens 4096 (simulierter Lasttest: höchstens 280 bei 200 Geräten).
4. Nginx braucht für den Agentenverkehr nichts (mTLS auf Port 8444 direkt); `X-Real-IP` in der Nginx-Konfiguration bleibt Voraussetzung der Registrierungsbegrenzung.
5. `sudo systemctl restart schullinux`; Kontrolle: `GET /api/system` (`agenten.kanaele`, `persistent`, `langabfrage`), Journal ohne Fehler beim Start.

## Rückkehr zum Thread-Server
`"engine": "threads"` setzen (oder den Schlüssel entfernen), Dienst neu starten. Agenten 0.8.0/0.9.0 verlieren den Kanal, melden dabei ohne Eingriff per Langabfrage weiter (Rückfall nach drei fehlgeschlagenen Verbindungsversuchen, danach 300 s Langabfrage – deshalb kann die Umstellung bis zu einigen Minuten dauern); Agenten ≤ 0.7.2 sind nicht betroffen. Aufträge im Zustand `delivered` werden beim Neustart `unknown` und nie wiederholt.

## Kompatibilität der Agenten
| Agent | Thread-Server | Async-Server ohne Kanal | Async-Server mit Kanal |
| --- | --- | --- | --- |
| ≤ 0.7.2 | Langabfrage | Langabfrage | Langabfrage |
| 0.8.0 | Langabfrage | Langabfrage | WebSocket-Kanal, keine Zertifikatserneuerung |
| 0.9.0 | Langabfrage, Zertifikatserneuerung | wie links | WebSocket-Kanal, Zertifikatserneuerung (`/v1/renew*` in beiden Servern) |

## Bekannte Einschränkungen
- Zeitgesteuerte Änderungen erreichen den Agenten im Kanalbetrieb mit der nächsten Meldung (höchstens 25 s).
- Zustellverzug nach Agent-Neustart: Ursache laut Quellcodeanalyse sind zwei volle 25-s-Meldezyklen, bevor die Sitzungsfähigkeiten gemeldet werden; Korrektur in Agent 0.9.0 (sofortige Folgemeldung bei geänderten Fähigkeiten, Startphase ≤ 5 s). **Nicht praktisch bestätigt**, Codex prüft nach (siehe PRAXISABNAHME_0.17.0.md).
- Ein Serverneustart kann nach drei gescheiterten Verbindungsaufbauten bis zu 300 s Langabfrage-Betrieb bedeuten (Rückzug 5+10+20+40 s).
- Der Thread-Server belegt je offener Meldung einen Thread; der Async-Server nutzt getrennte Pools (Abfragen 8, Schreibvorgänge 4, Dateien 2).
- ASGI und Server-Sent Events bleiben zurückgestellt.

## Vergleich unter gleichen Bedingungen (24.12.2026, SIMULIERT)
Gleicher Stand, gleiche Clients (Langabfrage), gleiches Verfahren, echtes mTLS über Loopback auf einem Apple M4, drei Lehrkräfte, zwei Durchläufe (Werte: Lauf 1 / Lauf 2). CPU in Prozent eines Kerns während der Sammelaktionen. Rohdaten: `lasttest-0.17.0-engines.json`.

| Clients | CPU Thread | CPU Async | RSS MB Thread | RSS MB Async | Threads Thread / Async | Zustellung letztes Gerät s (Median) Thread | Async |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 10 | 8,6 / 8,5 | 7,3 / 7,6 | 46 / 46 | 51 / 51 | 14 / 16 | 0,08 / 0,08 | 0,08 / 0,09 |
| 25 | 26,7 / 24,1 | 17,6 / 18,0 | 59 / 60 | 67 / 68 | 29 / 16 | 0,18 / 0,17 | 0,17 / 0,17 |
| 50 | 45,7 / 46,4 | 30,2 / 30,3 | 88 / 89 | 92 / 97 | 54 / 16 | 0,32 / 0,31 | 0,25 / 0,25 |
| 100 | 78,8 / 69,7 | 39,3 / 39,9 | 114 / 110 | 162 / 158 | 104 / 16 | 0,44 / 0,41 | 0,28 / 0,29 |
| 200 | 92,6 / 89,8 | 58,3 / 56,1 | 150 / 143 | 191 / 195 | 204 / 16 | 0,27 / 0,26 | 0,33 / 0,30 |

Fehler: 0 in allen Stufen beider Engines. Persistenter Kanal (nur async, anderes Clientverhalten, deshalb nicht in der Tabelle): 50 Clients Leerlauf 3,1 %, Betrieb 40,7 %, 63 MB; 200 Clients 12,5 % / 49,7 %, 120 MB; 0 Fehler.

**Werkzeugfehler behoben:** Der simulierte Kanal-Client beantwortete das PING aus C17-034 nicht; bei 200 Clients wurden dadurch 150 Kanäle verworfen (auf `e5267ff` und auf dem Kandidaten gleich). Kein Serverfehler.

**Bewertung:** Ab 25 Clients braucht der Async-Server weniger CPU und hat eine konstante Threadzahl, dafür mehr Speicher bei 100–200 Clients; Zustellzeiten ähnlich. Loopback-Simulation ohne Nginx, SFTP, Dateilast, Neustarts oder echte Clients. **Der Thread-Server bleibt Standard** (Entscheidung Andreas, 19.12.2026); ein Wechsel braucht die praktischen Nachweise oben.
