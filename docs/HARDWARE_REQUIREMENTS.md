# Hardware-Mindestanforderungen und Kapazitätsplanung

Stand: 17.12.2026, Zielarchitektur ausschließlich eigener SchulLinux-Agent, Referenzarchitektur 0.11.0. Kein Veyon-Dienst, keine WebAPI, keine Veyon-Standbilder und kein Veyon-Fallback in dieser Dimensionierung. Die vollständige agentenbasierte Funktionsabdeckung ist Voraussetzung, nicht als bereits umgesetzt behauptet. Verbindliche **vorläufige Planungsuntergrenzen**, keine gemessenen Kapazitätsgarantien. Produktionsfreigabe erst nach LASTTEST.md und TESTPROZEDUR.md auf der vorgesehenen Hardware. Gilt für dedizierten Debian-13-Server ohne weitere größere Dienste, lokale SSD, Xubuntu-X11-Clients und direkt erreichbare Browser im Schulnetz.

## Managementserver

| Gleichzeitig verbundene Clients | CPU (physische Kerne bzw. reservierte vCPU) | RAM mindestens | SSD nutzbar mindestens | Gleichzeitige Lehrkräfte (Planungsannahme) |
| --- | ---: | ---: | ---: | ---: |
| 1–10 (Test/Pilot) | 2 | 4 GiB | 64 GB | 1 |
| 11–25 | 2 | 4 GiB | 128 GB | 2 |
| 26–50 | 4 | 8 GiB | 256 GB | 3 |
| 51–100 | 4 | 16 GiB | 512 GB | 5 |
| 101–200 | 6 | 16 GiB | 1 TB | 8 |

CPU: 64-Bit, für 26–50 Geräte mindestens ungefähr Intel Core i5-8500 oder AMD Ryzen 5 2600 Leistungsklasse empfohlen; Kernzahl allein genügt nicht. Für 50 Geräte bevorzugt 6 Kerne, 16 GiB und 512 GB SSD als Reserve. Keine dedizierte GPU nötig. 1-Gbit/s-Ethernet voll-duplex mindestens; ab 100 Clients 2,5-Gbit/s-Uplink empfohlen, abhängig von Datei-, TLS- und Agentenlast. Keine HDD als primärer Datenträger. Bei VM Ressourcen reservieren, keine starke Überbuchung. Externes Backup zusätzlich, nicht in der SSD-Größe enthalten.

Die Stufen oberhalb 50 sind **nur Beschaffungsplanung**, keine zugesicherte Unterstützung durch die aktuelle Software. Über 200 Clients keine Freigabe ohne Architektur- und Lastprüfung.

## Voraussetzung der Zielarchitektur

Agentenbasierte Steuerung, Präsentation und ggf. native Screenshots müssen vor Ablösung der bisherigen Dienste vollständig abgenommen werden. Präsentationsverkehr wird hier als direkter Medienverkehr ohne Server-Relay angenommen; eine spätere Relay-/SFU-Architektur oder periodische native Screenshot-Abrufe benötigen eine neue Dimensionierung. Bei fehlender Agent-Fähigkeit oder Verbindungsverlust Status/Fehler anzeigen, keine alternative Veyon-Verbindung öffnen. Die Hardwareplanung ändert keinen Anwendungscode und deinstalliert keine Dienste.

## Schülergeräte

- x86-64, mindestens 2 Kerne (Intel Celeron N4000 als vorhandene Pilotplattform), 4 GiB RAM, 64 GB eMMC/SSD, Xubuntu 26.04 LTS mit X11, funktionsfähiges GStreamer H.264/x264enc, WebRTC und für Fernsteuerung XTEST/SCTP. Keine dedizierte GPU erforderlich.
- Für Neubeschaffung: mindestens 4 Kerne, 8 GiB RAM, 128 GB SSD; 256 GB empfohlen. 4 GiB/64 GB nur nach Praxistest mit Firefox und LibreOffice gleichzeitig.
- Freier Platz mindestens 15 GB vor größeren Updates; zusätzlicher Platz für 14 Tage lokale Abgabensicherung. Bei 64 GB eMMC Speicher überwachen, Sicherungen nicht still löschen. Hardwareanforderungen anspruchsvollerer Unterrichtssoftware separat berücksichtigen.
- Lehrergerät: aktueller WebRTC/H.264-fähiger Browser, für PC/Mac mindestens 4 CPU-Kerne und 8 GiB RAM als Planungswert; iPad mit unterstütztem Safari, tatsächliche vier Vorschauen und Touch-Fernsteuerung praktisch prüfen.

## Netz und Datenvolumen

WebRTC läuft direkt zwischen Client und Lehrerbrowser; Server vermittelt SDP und Agent-Aufträge. Vorschau 200 kbit/s, Einzelansicht/Fernsteuerung 2 Mbit/s Video-Zielrate. Vier Vorschauen ergeben 0,8 Mbit/s je Lehrkraft, drei Lehrkräfte mit je vier Vorschauen 2,4 Mbit/s; drei Einzelansichten ergeben 6 Mbit/s. Zusätzlich Protokoll-Overhead, übriger Unterrichtsverkehr. Für WLAN mindestens Wi-Fi 5, bevorzugt Wi-Fi 6, verkabelte AP-Uplinks, Funkplanung und Messung je Raum; Client-Isolation darf die autorisierten direkten Verbindungen nicht blockieren. Kein STUN/TURN in aktueller Architektur. Server über Kabel.

Dateien sind ein eigener Engpass: 50 Clients × 100 MB = 5 GB je Verteilung oder Einsammlung (Beispiel, keine Abgabe-Obergrenze); bei 1 Gbit/s theoretisch mindestens 40 s, real länger. Speicherplanung: OS/Anwendung 30 GB + aktive Uploads/ZIPs + temporäre Dateien + Update-Sicherungen + Protokolle + mindestens 25 % freier Platz. Beispiel 50 Clients, 100 MB Abgabe je Client, 2 Sammlungen täglich, 14 Tage serverseitig aufbewahrt = 140 GB allein für ZIP-Nutzdaten. 14 Tage auf dem Server sind hier eine Rechenannahme, keine implementierte Aufbewahrungsregel; lokale Client-Sicherung hat eigene 14-Tage-Regel. Bei höherem Volumen SSD vergrößern. Externe verschlüsselte Backups mit eigener Kapazität und Wiederherstellungstest.

## Softwaregrenzen (nicht durch stärkere Hardware aufgehoben)

- agent_server.py: MAX_CONNECTIONS=256, Begrenzung je Quelladresse; lang laufende mTLS-Anfragen. Protokolldokument nennt noch 64 und ist diesbezüglich veraltet. NAT, Dateideskriptoren und TLS-Last prüfen.
- app.py: MAX_REQUESTS=32, PREVIEW_WAITS=8, Transfer-Pools je Auftrag 4, Status-/Aktions-Pools bis 16. Mehrere Lehrkräfte und lang laufende Transfers können diese Plätze belegen.
- Je Lehrkraft höchstens vier Vorschauen, eine Einzelansicht/Steuerung; je Gerät begrenzte parallele Ströme. Kein serverseitiges Transcoding. Nicht gestreamte Karten zeigen Status oder ein ausdrücklich als veraltet markiertes letztes Bild im Browser; keine zusätzlichen serverseitigen Bildabrufe in dieser Planungsannahme.
- SQLite und WSGI-Threadmodell bei steigender Last messen. Kein blindes Erhöhen von Limits. Für 51+ Geräte vor Freigabe Warteschlangen, Verbindungsbudget, SQLite-Schreibkonflikte und ggf. Produktions-WSGI/Architektur prüfen.

## Abnahme je Kapazitätsstufe

LASTTEST.md ergänzend mit der vorgesehenen Clientzahl (10/25/50/100/200) und Lehrkräftezahl ausführen, mindestens 30 Minuten Mischlast: Agenten online, Vorschauen/Einzelansicht, Status, Sperren, Dateiübertragung, parallele Lehrkräfte, Wiederverbindungen. Client-Tests mit Unterrichtsanwendungen. Zusätzlich mindestens einen Unterrichtstag Pilotbetrieb.

Vorgeschlagene Freigabeschwellen: Server-CPU im Mittel unter 70 %, RAM unter 80 % ohne anhaltendes Swapping, SSD mindestens 25 % frei, Dashboard p95 unter 2 s für normale Bedienaktionen (lang laufende Transfers/Verbindungsaufbau separat messen), keine unerwarteten 429/5xx, keine verlorenen Abgaben, keine dauerhaft wachsenden Threads/Dateideskriptoren, keine ungewollt aktiven Steuerungssitzungen. Client-Ziele aus LASTTEST.md. Ergebnisse mit Hardware, Version/SHA, Clientzahl, Lehrkräftezahl, Netzwerk und Messwerten dokumentieren. Bei Nichterfüllung Engpass beheben und erneut testen; keine Produktionsfreigabe allein anhand der Hardwaretabelle.

## Nachweisstand

Einzelansicht in älterer Testfassung mit 5–8 % CPU am Testclient dokumentiert; keine belastbare Messreihe für 20–50 physische Geräte. 30 Attrappen-Agenten/6 Lehrkräfte prüfen Protokollgrenzen, nicht Hardwareleistung. Alle Tabellenwerte sind technische Planungsentscheidungen, keine Benchmark-Ergebnisse.

## 0.13.0
Keine Hardwareänderung nötig. Der Updater braucht kurzzeitig rund das Dreifache der Paketgröße (Paket unter 1 MB, Grenze 8 MB) plus die Sicherung unter `/var/lib/schullinux-update` und mindestens 200 MB freien Platz unter `/var` für die Einrichtung. Screenshots: je Bild bis 2 MB über das Schulnetz; ein ZIP über 50 Geräte erzeugt kurzzeitig bis zu rund 50 × 0,3–1 MB (Messung am echten Client steht aus). Die Last der simulierten Verteilung (50 Clients) ist in LASTTEST_0.13.0.md, ausdrücklich nicht auf dem Raspberry Pi 5 gemessen.
