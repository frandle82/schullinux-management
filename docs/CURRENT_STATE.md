# Aktueller Stand

Maßgeblich sind Quellcode, Tests und veröffentlichte Tags. Änderungen je Version: [CHANGELOG.md](../CHANGELOG.md). Ablauf der Abnahme: [TESTPROZEDUR.md](TESTPROZEDUR.md), Protokoll: [PRAXISABNAHME.md](PRAXISABNAHME.md). Aufgaben: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## Zustandsmatrix
Begriffe: **implementiert** (im Quellcode), **automatisch getestet** (`bash scripts/test.sh`, Attrappen für Veyon, X11, GStreamer, WebRTC), **praktisch getestet** (durch einen Menschen an echten Geräten), **veröffentlicht** (GitHub-Tag), **produktiv freigegeben** (Entscheidung Andreas nach Praxisabnahme). Bisher ist keine Version produktiv freigegeben; alle Tags sind Testversionen für den Testserver.

| Bereich | implementiert | automatisch | praktisch | veröffentlicht |
| --- | --- | --- | --- | --- |
| Anmeldung, Rollen, CSRF, Fehlversuch-Sperre (0.11.1) | ja | ja | nein | 0.11.1 |
| Geräte-, Raum-, Benutzerverwaltung, Protokoll | ja | ja | teilweise (0.6.1) | ja |
| Veyon: Livebild, Sperren, Nachricht, Programm, Webseite, Abmelden, Neustart, Herunterfahren | ja | nur Attrappen | nein | ja |
| Wartungskanal (Status, Updates, Neustart) | ja | ja | ja (Testclient, 2026-12-15) | ja |
| SFTP-Verteilung und Einsammeln | ja | ja | frühere Version | ja |
| Profilreset, Abgabensicherung (0.9.2) | ja | ja | nein | 0.11.0 |
| Agent: Registrierung, Lebenszeichen, Internetsperre | ja | ja | nein | ja |
| Live-Einzelansicht per WebRTC (0.9.x) | ja | ja | ja (0.9.0, Mac und iPad, 5–8 % CPU am Client) | ja |
| Bewegte Vorschauen (0.10.0) | ja | ja | nein | 0.11.0 |
| Fernsteuerung (0.11.0, je Client standardmäßig aus) | ja | ja | nein | 0.11.0 |
| Gerätekarte mit einheitlichen Angaben, Vollbild-Ersatz, Wiederaufnahme der Live-Ansicht (0.11.1) | ja | ja (Browser) | nein (iPad) | 0.11.1 |
| Steuerungsfunktionen über den eigenen Agenten statt Veyon (0.12.0: Sperren, Eingabesperre, Nachricht, Programm, Webseite, Benutzer, Abmelden, Neustart, Herunterfahren; Auftragsverwaltung; Betriebsarten) | ja | ja (Attrappen; simulierter Lasttest) | nein | 0.12.0 (Testversion) |
| Zentrale Agent-Updates, Agent-Verwaltung, Registrierung per Code, Client-Setup, .deb (0.13.0) | ja | ja (Attrappen) | nein | 0.13.0 |
| Sicherheitskorrekturen N1–N4, N8, B1–B4 (0.13.2): Updater, Widerruf von Schlüsseln, `known_hosts`, Installer, Zertifikatserneuerung | ja | ja (Attrappen, 478 Tests) | nein | 0.13.2 |
| Geräteeinrichtung (0.14.0): Dashboard-Assistent in fünf Schritten, Serienanlage, Diagnose, öffentliche Seite `/setup`, Schulkonfiguration (Methode A/B/C), GTK-Programm „SchulLinux Einrichtung“, Fortschritts- und Prüfmeldungen, Reparatur, Image-Vorbereitung | ja | ja (Attrappen; Browsertest nur Chrome; GTK-Oberfläche nie ausgeführt, nur ihre Logik) | nein | nein |
| Server-Performance und Systemzustand (0.15.0): WAL, ereignisbasierte Zustellung, Pools, Übertragungsplätze, optionaler asynchroner Agentenserver, Bereich „Systemzustand“, Installer-Dateiliste | ja | ja (661 Tests, Browsertest) | teilweise (Testserver und 2 echte Clients, keine Zielhardware) | 0.15.0 (Testversion) |
| Stabilisierung und persistenter mTLS-Kanal (0.15.1/0.16.0): Generationszähler, Zurücklegen nicht zugestellter Aufträge, WebSocket-Kanal mit Push, Empfangsbestätigung, Widerruf, dauerhaft gemerkte Auftrags-IDs (Agent 0.8.0), Registrierungsbegrenzung je Adresse, Prüfungsende mit Sperre trotz Einsammelfehler, atomare Verteilung, Download mit Wiederaufnahme | ja | ja (Attrappen und echtes mTLS im Test, ca. 770 Tests, Browsertest mit Chrome; simulierte Lasttests 10–200) | teilweise (Testserver, zwei echte Clients, Kanalpilot und Restore) | 0.16.0 (Testversion) |
| Benutzeranzeige, Online-Status, Screenshots, Prüfungsnachrichten ohne Veyon (0.13.0) | ja | ja | Testclient Terra: Screenshot, Vorschau, Live-Ansicht nach Korrektur laufend (0.13.1 behebt den Fehler `try_pull_sample` dauerhaft) | 0.13.1 |

## Praktisch bestätigt
- Wartungskanal an einem Testclient (Ubuntu 26.04.1), 2026-12-15 durch Andreas: Status, Updates prüfen und installieren, Neustart, Doppelstart, Kanalsperre.
- Abnahme 0.6.1 (TESTING.md): Wartung samt Anzeige „Neustart läuft“.
- Live-Ansicht (0.9.0-Testfassung, 2026-12-16): bewegtes Bild an Mac und iPad, sichtbarer Hinweis, Betrieb mit Internetsperre.
- SFTP-Verteilung und Abgabeabruf mit einem Xubuntu-Testclient (frühere Version).
- 0.15.0 (18.12.2026, Testserver): WAL und Systemzustand gegen Betriebssystemwerte, Async-Agentenserver mit zwei echten Clients, Nachricht, Sperren/Entsperren, Screenshot, Dienstneustart, 60-s-Agentenausfall, Zertifikatswiderruf mit Wiederregistrierung sowie Rückstufung auf 0.14.1 und Wiederherstellung auf 0.15.0. Grenzen und offene Szenarien: `PRAXISABNAHME_0.15.0.md`.
- 0.16.0 (18.12.2026, Testserver): Update von 0.15.0, zwei 0.7.2-Agenten per Langabfrage, Pilot-Update auf 0.8.0 mit persistentem Kanal, Kanalaktionen und zentraler Paket-Restore. Ein Auftrag nach Agentendienst-Ausfall wurde genau einmal, aber erst nach 107 s zugestellt. Grenzen und offene Szenarien: `PRAXISABNAHME_0.16.0.md`.

## Nicht praktisch bestätigt
- 0.16.0: Zielhardware x86-64 (4 Kerne/4 GB) und Raspberry Pi 5, 25–200 Clients, iPad/Safari, Roaming, Zertifikatswiderruf über offenen Kanal, Server-/Client-Absturz mit zugestelltem Auftrag und Datei-/Prüfungsabschluss-Lasttests (PRAXISABNAHME_0.16.0.md). Simulierte Werte: LASTTEST_0.16.0.md.
- Alles aus 0.14.0 (Geräteeinrichtung): echtes Xubuntu, .deb mit `dpkg`, GTK-Programm, Polkit, Firefox, Safari am iPad, QR mit Kamera, Raspberry Pi (PRAXISABNAHME_0.14.0.md).
- Alle Veyon-Aktionen (die WebAPI liefert für Befehle kein Ergebnis; „erfolgreich“ heißt nur „angenommen“), Präsentations- und Prüfungsmodus, Wake-on-LAN im Schulnetz.
- Profilreset, Abgabensicherung, bewegte Vorschauen, Fernsteuerung, Internetsperre am echten Client, Safari am iPad für alles ab 0.10.0.
- Last mit 20–50 Geräten auf Raspberry Pi 5 (LASTTEST.md).
- WebKit-Simulationen oder Chrome-Tests gelten nicht als Test am echten iPad.

## Bekannte Grenzen
- Fernsteuerung nur über den eigenen Agenten, je Client freizuschalten (REMOTE_CONTROL.md). Die Veyon-WebAPI 4.11.7 hat dafür keinen Endpunkt.
- Veyon-WebAPI: 32 gleichzeitige Verbindungen, aufgeteilt in 10 Befehle, 18 Leseverbindungen, 2 einmalige Abrufe (deployment/README.md, „Viele Geräte“).
- Server: `wsgiref`, ein Thread je Anfrage, höchstens 32 gleichzeitig; Standardbibliothek, kein Produktions-WSGI-Server. Der Agentenserver arbeitet mit `engine: async` ereignisgesteuert; der persistente Kanal (0.16.0) gibt es nur dort. Zeitgesteuertes erreicht den Agenten im Kanalbetrieb mit der nächsten Meldung (höchstens 25 s).
- Client-Zertifikate (825 Tage) werden nicht erneuert (Entwurf: SICHERHEITSPRUEFUNG_0.16.0.md, Abschnitt E). **Blocker für die Produktivfreigabe** (Entscheidung Andreas); Umsetzung spätestens davor, Ziel 0.17.0.
- Die Fehlversuch-Sperre (5 Fehlversuche je Benutzername in 10 Minuten, 5 Minuten Sperre) liegt nur im Speicher und gilt je Benutzername, nicht je Adresse, weil Nginx die Client-Adresse nicht weiterreicht und das Update Nginx nicht ändert. Wer einen Benutzernamen kennt, kann dessen Anmeldung kurz sperren.
- Uploads zum Verteilen erlauben weiterhin keine Umlaute im Dateinamen; `scripts/install.sh` installiert ab 0.15.0 `client/` und alle Module (gemeinsame Dateiliste mit `update.sh`), ist aber nur im Testmodus (`tests/test_install.sh`), nicht auf einem leeren Server erprobt.
- Keine kryptografische Prüfung der Release-Tags durch den Launcher.
- Niedrige Restrisiken aus der Sicherheitsprüfung 0.9.2/0.11.0: zurückgeholte Abgaben erscheinen beim aktuellen Gerät (Präfix `frueher-`); polkit-Sperre gegen linger erst ab polkit 0.106; Sub-UID-Prozesse nur über das Beenden der Benutzer-Slice erfasst; Tastaturbelegung bei mehreren Layout-Gruppen; ein hängender Start blockiert die Meldeschleife des Agenten bis 15 s.

## Offen
- Praxisabnahme 0.13.0 (PRAXISABNAHME_0.13.0.md): Serverupdate, Übernahme eines Testclients, zentrales Update, Erstregistrierung, Betrieb ohne Veyon, iPad. Eigener Präsentationsmodus ohne Veyon fehlt (VEYON_MIGRATION.md).
- Praxisabnahme 0.11.1 (TESTPROZEDUR.md, Update über v0.12.0, da es keinen Tag v0.11.1 gibt) auf dem Testserver, anschließend Entscheidung über die Produktivfreigabe.
- Praxisabnahme 0.12.0 mit einem Testclient ohne Veyon (PRAXISABNAHME_0.12.0.md), Last auf echter Hardware (LASTTEST_0.12.0.md).
- Verbleibende Veyon-Abhängigkeiten: VEYON_DEPENDENCIES.md.
- Praxisabnahme 0.15.0 (PRAXISABNAHME_0.15.0.md): Zielhardware (x86-64 mit 4 Kernen/4 GB, Raspberry Pi 5), 25–200 Clients, iPad/Safari, Agent-Update/Restore, Transfer unter Last, Nginx-Weiterleitung sowie Stromtrennung mit zugestelltem Auftrag. Hardware-Mindestanforderungen bleiben unverändert.
- Offen aus der Prüfung 0.16.0 (SICHERHEITSPRUEFUNG_0.16.0.md, Abschnitte C–F): Oberfläche (REA) für Aufbewahrungsfristen, Prüfungsergebnis je Gerät und Kanalanzeige; Besitzer von Uploads; `.part`-Reste im Chroot; Zertifikatserneuerung (Blocker Produktivfreigabe); Release-Schlüssel statt Entwicklungsschlüssel (Blocker Produktivfreigabe); Uhrabhängigkeit des Manifests; Praxisprüfung von Verzeichniskonzept, Path-Unit, `rename` im Chroot, Nginx-Skript; Praxisabnahme und Entscheidung über Standard und Hardware-Mindestanforderungen (**unverändert, bis erfolgreiche praktische Lasttests vorliegen**). Die unabhängige Nachprüfung der behobenen hohen und mittleren Befunde ist erfolgt (Abschnitt F, alle bestätigt; neue Befunde behoben oder dokumentiert).
- Gelöst in 0.15.1/0.16.0 (nicht praktisch bestätigt): Generationszähler bei doppelten offenen Abfragen, Lesewarteschlange des asynchronen Servers (getrennte Pools), fälschbare `pgrep`-Diagnose, nicht verglichene `update_keys`.
- Offen aus der Prüfung 0.15.0 (Rest): Generationszähler bei doppelten offenen Abfragen desselben Geräts, Lesewarteschlange des asynchronen Servers hinter langen Schreibvorgängen, Entscheidung zu Nginx `X-Accel` (`www-data` kann `/var/lib/schullinux` nicht lesen). Aus 0.14.0: fälschbare `pgrep`-Diagnose, nicht verglichene `update_keys`.

## Stand 0.17.0 (Abnahmekandidat, Branch `t3/finalize-0-17-0-candidate`, nicht veröffentlicht, kein Tag, `VERSION` 0.17.0)
Alle Bereiche **implementiert** und **automatisch getestet** (`bash scripts/test.sh`, Ergebnisse in UEBERGABE_CODEX_0.17.0.md); **praktisch nicht getestet**, nicht veröffentlicht, nicht produktiv freigegeben. Simulierte Lasttests: LASTTEST_0.17.0.md (keine Hardwareabnahme). Identität, Prüfsummen und Übergabeweg des Kandidaten: UEBERGABE_CODEX_0.17.0.md. Befunde der unabhängigen Prüfung: C17-001, C17-003 und C17-004 behoben (simuliert/automatisch), **C17-002 (praktische Pflichtnachweise) offen**.

| Bereich | implementiert | automatisch | praktisch | veröffentlicht |
| --- | --- | --- | --- | --- |
| Zertifikatserneuerung (certlife.py, Agent 0.9.0) | ja | ja (echtes mTLS, Absturzfälle) | nein | nein |
| Asynchrone Übertragungsaufträge, Plätze, Vorrang | ja | ja (SFTP-Attrappe) | nein | nein |
| Upload in Stücken mit Wiederaufnahme, Nginx-Route | ja | ja (Browser, Attrappen; nginx -t nur mit echtem Nginx) | nein | nein |
| Speicherreservierung, Quoten, 507 | ja | ja | nein | nein |
| Prüfungsabschluss mit Abschluss-ID, Archivierungsbestätigung | ja | ja (Attrappen für Agent/SFTP) | nein | nein |
| Materialbibliothek | ja | ja | nein | nein |
| Oberfläche Dateiverwaltung, Prüfung, Speicher, Zertifikate | ja | ja (Chrome); Firefox/Safari/iPadOS nicht automatisiert | nein | nein |
| Zustellverzug 107 s (Korrektur Agent 0.9.0) | ja | ja (Regressionstest, gefälschte Uhr) | nein | nein |
| Async-Server als Standard | nein (Thread-Server bleibt Standard) | – | nein (0.16.0-Szenarien 7–22 offen) | – |
