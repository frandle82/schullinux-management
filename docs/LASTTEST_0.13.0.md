# Lasttest 0.13.0

**Alles hier ist SIMULIERT.** Python-Threads statt Clients, derselbe Prozess, kein TLS, kein Netz, kein Veyon, Entwicklungsrechner (macOS, Apple-Prozessor), nicht Raspberry Pi 5. Die CPU-Werte enthalten die simulierten Agenten selbst und sind keine Serverlast; sie belegen Skalierungsverhalten und Fehlerfreiheit, nicht Leistung der Zielhardware. Echte Messung: offen (archiv/PRAXISABNAHME_0.13.0.md).

## Agent-Aufträge (tools/loadtest.py, je 10 s) – Rohdaten: lasttest-0.13.0-simuliert.json
| Szenario | Geräte | Lehrkräfte | Aktion p95 | Sammelaktion bis vollständig (max) | Heartbeat p95 | Fehler |
| --- | --- | --- | --- | --- | --- | --- |
| Einzeltest | 1 | 1 | 10 ms | 0,5 s | 0,5 s | 0 |
| Kleingruppe | 10 | 1 | 17 ms | 0,6 s | 2,0 s | 0 |
| Klassenraum | 25 | 1 | 64 ms | 0,7 s | 2,0 s | 0 |
| Vollauslastung | 50 | 1 | 40 ms | 1,2 s | 2,0 s | 0 |
| Parallelbetrieb | 50 | 2 | 890 ms | 2,3 s | 2,1 s | 0 |
| Mehrbenutzerbetrieb | 50 | 4 | 1,5 s | 4,5 s | 1,8 s | 0 |
Der Heartbeat-p95 von rund 2 s ist die Long-Poll-Wartezeit der Simulation (`wait: 2`), keine Latenz.

## Gestaffelte Agent-Aktualisierung (tools/loadtest_update.py) – docs/lasttest-0.13.0-update-simuliert.json
| Szenario | Ergebnis |
| --- | --- |
| 50 Clients, Pilotgerät, höchstens 4 gleichzeitig, 1 s simulierte Installation | alle 50 aktualisiert, **höchste Gleichzeitigkeit 4**, 17,6 s gesamt, Verteilung „done“ |
| 50 Clients, die ersten 5 fehlerhaft | **Fehlerstopp**: Verteilung „stopped“ nach 4 Fehlschlägen, kein weiteres Gerät angefasst |
Die echte Installationsdauer pro Client (Download, Signaturprüfung, Neustart des Agenten) ist nicht gemessen.

## Screenshots für 50 Geräte
Automatisch getestet (tests/test_screenshot.py: Aufträge, Sammeln, ZIP mit `Ergebnis.json`, Fehler je Gerät, Zeitüberschreitung); Last mit 50 echten Clients nicht gemessen. Das Aufnehmen läuft auf den Clients parallel; der Server hält höchstens 64 Bilder (je höchstens 2 MB, 120 s) im Speicher.

## Browser-Dauertest
`bash tests/browser_repeat.sh` (10 Läufe): Ergebnis siehe TESTING.md.
