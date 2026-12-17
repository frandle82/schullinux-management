# Simulierter Lasttest 0.12.0 (Agent-Aufträge)

**Simulation, keine Messung auf Raspberry Pi 5 oder Schülerhardware.** `python3 tools/loadtest.py --seconds 20 --json docs/lasttest-0.12.0-simuliert.json` startet Serverlogik, simulierte Agenten (je ein Thread mit Long-Poll, 2 s Wartezeit statt 25 s im Betrieb, Ausführung 20 ms) und Lehrkräfte (Sammelnachricht an alle Geräte, danach Abfrage der Aufträge alle 0,5 s, sofort die nächste) **in einem Prozess** auf einem MacBook (macOS, Python 3.14, ohne TLS, ohne Netz, ohne Veyon). Die Lehrkräfte lösen ununterbrochen Sammelaktionen aus; das ist ein Dauerlastfall, kein Unterrichtsbetrieb. 20 s je Szenario, 2026-12-17.

| Szenario | Geräte | Lehrkräfte | CPU (% eines Kerns, Server und simulierte Clients zusammen) | Spitzen-RSS MB | Aktion p95 ms | Abfrage p95 ms | Sammelaktion bis vollständig s (Median / max) | Warteschlange max | fehlgeschlagen, abgelaufen, unklar | Anfragefehler | Datenbankfehler |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Einzeltest | 1 | 1 | 2.6 | 34.6 | 9.7 | 3.6 | 0.51 / 0.52 | 1 | 0 | 5 | 0 |
| Kleingruppe | 10 | 1 | 38.8 | 38.4 | 14.0 | 15.4 | 0.52 / 0.55 | 10 | 0 | 5 | 0 |
| Klassenraum | 25 | 1 | 185.7 | 44.4 | 21.3 | 265.4 | 0.56 / 0.79 | 25 | 0 | 3 | 0 |
| Vollauslastung | 50 | 1 | 356.4 | 54.4 | 32.8 | 364.1 | 1.11 / 1.24 | 50 | 0 | 0 | 0 |
| Parallelbetrieb | 50 | 2 | 476.8 | 55.1 | 128.9 | 250.6 | 1.45 / 1.82 | 50 | 0 | 0 | 0 |
| Mehrbenutzerbetrieb | 50 | 4 | 506.7 | 56.0 | 915.6 | 168.2 | 2.16 / 3.43 | 50 | 0 | 0 | 0 |

Ergänzend: Leerlauf mit 50 Agenten ohne Lehrkraft: 8,5 % eines Kerns, 43,6 MB, keine Datenbankfehler.

## Aussagekraft
- Alle Sammelaktionen wurden vollständig ausgeführt; kein Auftrag ging als fehlgeschlagen, abgelaufen oder unklar aus. Wenige `delivered`/`pending` am Ende sind laufende Aufträge beim Abbruch des Szenarios. Anfragefehler in den ersten drei Szenarien (3 bis 5) treten genau bei den Szenarien auf, in denen 30 Sammelaktionen je Minute erreicht wurden: Das passt zur Rate-Grenze von 30 Aktionsanfragen je Benutzer und Minute (HTTP 429); die Simulation hat die Antwortcodes nicht einzeln aufgezeichnet.
- Der Netzwerkdurchsatz wurde nicht gemessen (kein Netz). Aktive Sitzungen: je Szenario so viele Agenten wie Geräte; Live-Sitzungen wurden nicht simuliert.
- Die CPU-Werte sind Obergrenzen für den Dauerlastfall in einem Prozess und nicht auf den Pi übertragbar. Hauptkosten: jeder wartende Heartbeat prüft alle 2 s die Datenbank, jede Rückmeldung weckt alle Wartenden. Bei 50 Geräten und ununterbrochenen Sammelaktionen sättigt das mehrere Kerne; im Leerlauf nicht.
- Bei 4 Lehrkräften steigt die Antwortzeit der Aktion (p95 915.6 ms) wegen Datenbank-Schreibsperren; die Rate-Grenze (30 Anfragen je Minute und Benutzer) begrenzt den Dauerlastfall.

## Pflicht vor Produktivfreigabe (echte Hardware)
Messen am Raspberry Pi 5 mit mindestens 25 und 50 echten oder per `tools/loadtest.py`-ähnlichem Client simulierten Agenten über mTLS auf Port 8444: CPU und RSS des Dienstes (`ps`, `pidstat`), offene Dateien (`ls /proc/PID/fd | wc -l`), Netz (`ss`, `iftop`), Zeit bis zur vollständigen Sammelaktion. Ergebnisse in dieser Datei eintragen. Ungemessen: Wirkung auf den Schülerclient (Sperrfenster, Nachricht) am Terra N4000.
