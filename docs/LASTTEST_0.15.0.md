# Lasttest 0.15.0 (SIMULIERT)

**Alle Werte stammen aus Simulationen auf einem Entwicklungs-Mac (Python 3.14, Loopback). Es gibt keine Messung auf x86-64-Serverhardware, auf ARM64 oder einem Raspberry Pi 5 und keine Messung mit echten Clients.** Die Mindestanforderungen in HARDWARE_REQUIREMENTS.md bleiben deshalb unverändert.

## Verfahren
- `tools/loadtest_scale.py` (im Prozess, 30 s je Szenario): simulierte Agenten mit `wait=25`, im Betrieb drei Lehrkräfte, die alle 4 s Sammelaktionen auf Klassenausschnitte (höchstens 50 Geräte) auslösen. Vorher = Stand 4a2f81c (0.14.1), nachher = 0.15.0. Die Agentenfäden laufen im selben Prozess, die Fadenzahl ist nicht repräsentativ.
- `tools/loadtest_tls.py` (echtes mTLS über Loopback, Server als eigener Prozess, 40 s je Lauf, Zertifikat je Gerät): vergleicht Engine `threads` und `async`. Last-Erzeuger und Server teilen sich den Rechner; die CPU-Werte des Servers sind einzeln gemessen, aber nicht von Störungen frei.
- Läufe auf einem normal belasteten Mac: Schwankung von mehreren Prozent ist zu erwarten.

## Simulation im Prozess, Betrieb mit drei Lehrkräften (CPU in % eines Kerns)
| Clients | CPU vorher → nachher | DB-Verbindungen/s | Zeit bis vollständig (Median) | Aktion p95 |
|---|---|---|---|---|
| 10 | 16,8 → 5,6 | 72 → 28 | 0,54 → 0,53 s | 39 → 21 ms |
| 25 | 108,6 → 10,8 | 346 → 58 | 0,66 → 0,54 s | 33 → 54 ms |
| 50 | 359 → 17,3 | 1049 → 105 | 2,3 → 1,03 s | 367 → 42 ms |
| 100 | 640 → 22,3 | 1705 → 120 | 5,2 → 1,04 s | 5180 → 160 ms |
| 200 | 700 → 31,4 | 1784 → 151 | 11,3 → 1,15 s | 2787 → 245 ms |

Leerlauf (CPU %): 10: 2,7 → 0,6; 25: 4,3 → 2,6; 50: 12,7 → 6,2; 100: 22,3 → 9,3; 200: 37,5 → 11,7. Spitzen-RSS nachher 37–88 MB. Keine fehlgeschlagenen Aufträge; vorher ein Datenbankfehler bei 200 Clients, nachher keiner. Werte über 100 % bedeuten mehrere Kerne; vorher war die Simulation bei 50+ Clients gesättigt, die Zeiten „vorher“ sind dort Obergrenzen der Simulation.

## Echtes mTLS, getrennter Serverprozess, Betrieb (CPU % eines Kerns / RSS MB / Fäden / Zustellung Median)
| Clients | threads | async |
|---|---|---|
| 10 | 3,8 / 46 / 14 / 0,11 s | 4,0 / 50 / 12 / 0,10 s |
| 25 | 8,3 / 55 / 29 / 0,20 s | 5,6 / 61 / 12 / 0,15 s |
| 50 | 25,1 / 77 / 54 / 0,62 s | 9,7 / 84 / 12 / 0,23 s |
| 100 | 37,4 / 104 / 104 / 0,69 s | 10,7 / 157 / 12 / 0,24 s |
| 200 | 62,9 / 156 / 204 / 0,97 s | 17,8 / 188 / 12 / 0,23 s |

Leerlauf: threads und async liegen bei 50 Clients bei 4,6 % und 6,3 %, bei 200 bei 18,6 % und 17,4 %; async braucht etwas mehr Speicher. Fehler: 0 in allen Läufen. Vorteil von async: weniger CPU und Fäden im Betrieb, gleichmäßige Zustellung. Async ist deshalb **nicht Standard**, bis eine Praxisabnahme mit echten Clients vorliegt (archiv/PRAXISABNAHME_0.15.0.md).

## Nicht gemessen
Raspberry Pi 5 / ARM64, echte x86-64-Serverhardware, SD-Karte/SSD, Livebild (läuft direkt zwischen Client und Browser), große Dateiübertragungen unter Last, echte Clients, iPad/Safari.

## Regressionstests
`scripts/test.sh` mit Chrome: 661 Tests, OK (39 übersprungen: Async-Unterklasse überspringt Nicht-Empfangstests), Exit 0, Installer-Testmodus ok.
