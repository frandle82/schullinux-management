# Leistungsoptimierung 0.15.0 (Server)

Ziel: weniger CPU, Arbeitsspeicher, Datenbank- und Netzlast des Servers, **ohne** Funktionen, Sicherheit, Bildqualität oder Bedienbarkeit einzuschränken. Hardwareziel zur Prüfung: 50 gleichzeitig verbundene Clients und drei Lehrkräfte auf 4 CPU-Kernen und 4 GB RAM. Alle Zahlen dieses Dokuments stammen aus **Simulationen auf einem Entwicklungsrechner** (siehe LASTTEST_0.15.0.md); sie belegen Verhältnisse zwischen Vorher und Nachher, keine Kapazität der Zielhardware. Die verbindlichen Hardware-Mindestanforderungen bleiben deshalb unverändert (HARDWARE_REQUIREMENTS.md).

## 1. Bestandsaufnahme (Phase 1)

Quellcodeanalyse (Graphify-Graph in `graphify-out/` und direkte Prüfung der Quellen) und Messung des Stands 0.14.1 mit `tools/loadtest_scale.py`.

| Nr | Befund | Beleg | Wirkung |
| --- | --- | --- | --- |
| P1 | Jede wartende Agentenmeldung fragte alle 2 s die Datenbank ab, mit **drei neuen Verbindungen je Durchlauf** | `agent_server.heartbeat`, Schleife mit `CHANGED.wait(min(left, 2))` | Leerlauf ab 10 Clients messbar, im Betrieb Hunderte Verbindungen je Sekunde |
| P2 | `notify()` weckte **alle** wartenden Meldungen, auch bei Ergebnissen anderer Geräte | `app.py`, `agent_server.heartbeat` | Jede Antwort eines Geräts löste bei allen anderen Geräten Datenbankabfragen aus (Herdeneffekt) |
| P3 | SQLite im Standardmodus (Rollback-Journal), jeder Schreibvorgang sperrt Leser | `app.con`, kein `PRAGMA journal_mode` | Lese- und Schreibzugriffe blockieren sich; Aktionsantworten werden bei Last langsam |
| P4 | Aufräumen (`sweep`, vier Anweisungen) bei **jeder** Meldung | `agent_server.heartbeat` | Redundante Schreibsperren |
| P5 | `UPDATE agents` schrieb Fähigkeiten und Bericht bei jeder Meldung neu, obwohl unverändert | `agent_server.heartbeat` | Unnötige Schreibvorgänge |
| P6 | Neuer Thread-Pool (bis 16 Threads) je Anfrage | `app.py` (`ThreadPoolExecutor` an acht Stellen) | Thread-Aufbau, keine feste Obergrenze für SSH-/Netzvorgänge |
| P7 | Uploads, ZIP-Erstellung und Verteilung teilen sich die 32 Anfrageplätze mit allen Unterrichtsaktionen | `MAX_REQUESTS`, `AppServer` | Wenige große Übertragungen können Sperren, Nachrichten und Livebild verdrängen |
| P8 | Ein Thread und eine TLS-Sitzung je wartender Agentenmeldung | `agent_server.Server` (`ThreadingHTTPServer`) | 50 Clients = 50+ Threads, bei 200 Clients nahe der Grenze `MAX_CONNECTIONS` (256) |
| P9 | `max_connections` und `per_address` nicht konfigurierbar; hinter NAT dürfen nur 4 Clients je Adresse verbinden | `agent_server.PER_ADDRESS` | Ein Raum hinter einem Router bekäme nur 4 Verbindungen |
| P10 | `scripts/install.sh` war hinter `update.sh` zurückgeblieben: `onboarding.py` und `client/` fehlten | `scripts/install.sh` (Neuinstallation startete nicht: `ModuleNotFoundError`) | Neuer Server nicht ohne Handarbeit lauffähig, Client-Pakete nicht bereitgestellt |

Sicherheitsbefunde aus 0.14.0 (SICHERHEITSPRUEFUNG_0.14.0.md, Abschnitt „Offen“): (a) Die Diagnose `pgrep -f schullinux-session-agent` ist durch einen Schülerprozess täuschbar, sie dient nur der Anzeige; (b) die `update_keys` der Schulkonfiguration werden am Client nicht verglichen. **Beide bestehen unverändert fort**: Beide Punkte liegen im Client (`schullinux-client-setup`), dessen Änderung ein neues, signiertes Client-Paket erfordert und nicht Teil der Serveroptimierung ist. Die weiteren bekannten Grenzen in CURRENT_STATE.md (Sperre je Benutzername, Nginx ohne Client-Adresse) sind unverändert.

## 2. Messmethode

- `tools/loadtest_scale.py`: Simulation im selben Prozess (ohne TLS und Netz). Ein Thread je Gerät hält eine Meldung mit `wait=25` offen (wie `client/schullinux-agent`), drei Lehrkräfte lösen alle 4 s eine Sammelaktion für eine Klasse (höchstens 50 Geräte) aus und fragen den Auftragsstand ab. Gezählt werden SQLite-Verbindungen, Anweisungen und Schreibanweisungen je Sekunde (Trace-Callback), Prozess-CPU, Spitzen-RSS und die Zeit bis zur vollständigen Zustellung und Rückmeldung.
- `tools/loadtest_tls.py`: **echtes mTLS** über Loopback, `manage.py serve` als eigener Prozess, ein eigenes Client-Zertifikat je simuliertem Gerät, Lasterzeuger als getrennter asyncio-Prozess. Misst CPU, RSS, Threads des Serverprozesses und die Zustellzeit über die echte Weboberflächen-API; vergleicht Thread-Server und asynchronen Server.
- Vorher/Nachher laufen **nacheinander auf demselben Rechner** mit demselben Messwerkzeug (Stand 0.14.1 aus `git archive HEAD`). Absolutwerte gelten nur für diesen Rechner (siehe `Meta` in den JSON-Dateien).

Ergebnisse: siehe LASTTEST_0.15.0.md und `docs/lasttest-0.15.0-*.json`.

## 3. Maßnahmen

### 3.1 Datenbank (Phase 2)
- **WAL** (`PRAGMA journal_mode=WAL`, einmal beim Start in `init_db`; bleibt in der Datei). Leser blockieren den Schreiber nicht. Scheitert die Aktivierung (z. B. Netzlaufwerk), arbeitet der Dienst unverändert im bisherigen Modus und meldet das im Journal.
- **`synchronous` bleibt `FULL` (Standard von SQLite).** Die unabhängige Prüfung zeigte, dass `NORMAL` nach einem Stromausfall die Markierung „zugestellt“ kosten könnte und ein Auftrag dann innerhalb seiner Gültigkeit (120 s) ein zweites Mal zugestellt würde; das widerspricht „keine doppelte Ausführung“. Wer auf Zielhardware (z. B. SD-Karte am Raspberry Pi 5) einen Gewinn messen will, kann `SCHULLINUX_SQLITE_SYNCHRONOUS=NORMAL` in der Umgebung des Dienstes setzen; das ist eine eigene Entscheidung nach Messung und nicht der Auslieferungszustand. Alle Messwerte dieses Dokuments gelten für `FULL`.
- **Weniger Schreibvorgänge:** `UPDATE agents` schreibt Version, Fähigkeiten und Bericht nur bei Änderung (sonst nur das Lebenszeichen); `sweep` läuft aus den Meldungen höchstens alle 2 s (`SWEEP_EVERY`) statt bei jeder. Beim Erzeugen und Zustellen von Aufträgen läuft `sweep` weiterhin unmittelbar, damit abgelaufene Aufträge nie Plätze belegen.
- **Kurze Transaktionen:** je Durchlauf der Auftragsprüfung **eine** Verbindung statt drei (`heartbeat_poll`); Schreibtransaktion nur, wenn ein Auftrag zugestellt wird.
- **Indizes:** vorhandene Indizes (`agent_jobs_device`, `agent_jobs_state`, `agent_update_jobs_device`) decken die heißen Abfragen ab; zusätzliche Indizes wurden **nicht** angelegt, weil die Messung keinen Engpass zeigte (Anweisungen laufen auf Tabellen mit höchstens einigen Tausend Zeilen).
- **Gemeinsame, begrenzte Pools** (`SharedPool`) statt eines neuen Pools je Anfrage, **nach Aufgabe getrennt**: `POOL_ACT` (16) für Unterrichts- und Sicherheitsaktionen über Veyon/SSH (Sperren, Nachricht, Internetsperre), `POOL_PROBE` (8) für Statusprüfung und Bildarchive, `POOL_FILES` (8) für SFTP-Übertragungen. Die Trennung verhindert, dass eine Sperre hinter einer Statusabfrage oder einem Bildarchiv wartet (Befund der Prüfung). Wartungsläufe (`maint_batch`) behalten je Lauf einen eigenen Pool mit 4 Plätzen, damit ein langes Upgrade andere Räume nicht aufhält. Feste Obergrenze gleichzeitiger SSH-Prozesse (Arbeitsspeicher auf 4-GB-Servern).
- **Auftragszustellung unverändert zuverlässig:** Jede ID wird höchstens einmal zugestellt (`deliver_job` unverändert, `UPDATE … WHERE status='pending'`); zugestellt ohne Ergebnis wird `unknown` und nie wiederholt; Sicherheitsprotokoll (`audit`, `live_log`) unverändert.

### 3.2 Ereignisgesteuerte Zustellung (Phase 3/4)
- Jede offene Meldung wartet auf ein **Ereignis ihres Geräts** (`wake_event`) statt zu fragen. `notify(devices)` weckt gezielt die Geräte eines neuen Auftrags; `notify([])` weckt nur wartende Lehrkraft-Anfragen (Ergebnis eines Agenten); `notify()` weckt wie bisher alle (Widerruf, Abmeldung, Live-Ende). Zeitgesteuerte Änderungen (Ablauf von Sitzungen und Aufträgen, geplante Agent-Updates) erfasst eine Sicherheitsabfrage alle 5 s (`POLL_FALLBACK`; vorher 2 s Abfragetakt); sie fängt auch jeden vergessenen Weckruf auf (Test `test_a_missed_wakeup_is_caught_by_the_fallback_poll`). **Folge, bewusst akzeptiert:** rein zeitgesteuerte Ereignisse (Ablauf einer Live-Sitzung nach abgestürztem Browser, `LIVE_ANSWER`, Beginn eines geplanten Updates) wirken bis zu 5 s statt 2 s nach ihrer Frist. Alle durch Bedienung ausgelösten Änderungen wecken sofort, und zwar **erst nach dem Commit** (Gerät deaktivieren, Agent sperren, Updateplanung, Aufträge, Live-Ende).
- Ergebnis: Leerlauf-Datenbankzugriffe sinken auf die Meldungen selbst; die Zustellung einer Aktion an 50 Geräte dauert in der Simulation einen Bruchteil der bisherigen Zeit (Zahlen: LASTTEST_0.15.0.md).
- **Bekannte Grenze (schon in 0.14.x vorhanden, unverändert):** Verliert ein Client die Verbindung ohne Abschluss (WLAN-Wechsel, Ruhezustand) und meldet sich neu, kann der Server die alte offene Meldung noch bis zu 25 s halten. Ein dort zugestellter Auftrag erreicht den Client nicht; er wird nach `DELIVER_TIMEOUT` (90 s) `unknown` und **nie wiederholt**, es gibt keine Doppelausführung. Zwei offene Meldungen desselben Geräts teilen sich den Weckruf; das kann die Zustellung bis zur Sicherheitsabfrage (5 s) verzögern.

### 3.3 Asynchroner Agentenserver (Phase 3, optional)
- `agent_async.py`: dieselben mTLS-Endpunkte (`/v1/heartbeat`, `/v1/screenshot/<id>`, `/v1/setup-report`, `/v1/setup-extras`, `/v1/update/…`), dieselben Statuscodes, Zertifikate und Grenzen, aber **eine Ereignisschleife statt eines Threads je wartender Meldung**; Datenbankarbeit in einem festen Pool von 8 Threads. Aktivierung mit `"engine": "async"` in `/etc/schullinux/agent.json` und `systemctl restart schullinux`; **Standard bleibt `threads`**. Der asynchrone Server braucht Python 3.11 oder neuer (Debian 13: 3.13); auf älterem Python gilt mit Warnung `threads`.
- Zertifikatsprüfung, Widerruf, Auftragsstatus und Wiederverbindung bleiben je Meldung gegen die Datenbank geprüft; bestehende registrierte Clients (Agent 0.7.2) brauchen keine Änderung (HTTP/1.0, `Connection: close`, TLS 1.3, Client-Zertifikat Pflicht).
- Die Verbindungsgrenzen greifen **vor** dem TLS-Handschlag (`accept_loop`); Handschlag und Anfrage teilen sich eine gemeinsame Frist von 15 s (`DEADLINE`) wie beim Thread-Server. `max_connections` (8–4000) und `per_address` (1–1000) sind in `agent.json` einstellbar (Standard 256 und 4, unverändert). Hohe Werte brauchen im Thread-Modus entsprechend viele Threads und sind dort auf 4-GB-Servern nicht zu empfehlen; hinter NAT (alle Clients eine Adresse) ist `per_address` mit `engine: async` unproblematisch, mit `threads` höchstens im Bereich der Raumgröße.
- Gehärtet gegenüber dem ersten Entwurf (unabhängige Prüfung): doppelte `Content-Length` und Längenangaben wie `+5` werden mit 400 abgewiesen, abgebrochene Bodies erzeugen keine Tracebacks im Journal, ein beim Herunterfahren geschlossenes Schleifenobjekt lässt den aufrufenden Webthread nicht scheitern.
- Prüfung: alle zehn mTLS-Tests des Thread-Servers laufen unverändert gegen den asynchronen Server (`tests/test_agent_async.py`), dazu ein Test mit 40 gleichzeitig wartenden Meldungen (Thread-Zahl bleibt gleich, Zustellung genau einmal und sofort).
- **Entscheidung:** Der asynchrone Server wird in 0.15.0 **nicht zum Standard**. Begründung: Er ist nur gegen Simulationen und Attrappen geprüft, nie gegen echte Clients im Schulnetz. Empfehlung: nach der Praxisabnahme (PRAXISABNAHME_0.15.0.md) in 0.15.x oder 0.16 zum Standard machen, wenn die Messungen auf Zielhardware den Vorteil bestätigen.

### 3.4 Gegenüberstellung der geprüften Architekturvarianten
| Variante | Ergebnis | Entscheidung |
| --- | --- | --- |
| **ASGI** für die Weboberfläche (z. B. uvicorn/Starlette) | Brächte eine zusätzliche Abhängigkeit (Debian-Pakete) und Umbau von `app.py` (WSGI, synchrone SQLite-Aufrufe, die ohnehin in Threads laufen müssten). Der Engpass der Weboberfläche war nicht das Threadmodell, sondern die Agentenabfrage (behoben). | **Nicht umgesetzt.** Neu bewerten, wenn Server-Sent Events oder WebSockets zum Dashboard nötig werden. |
| **Asynchroner Agentenserver** (Standardbibliothek `asyncio`) | Keine neue Abhängigkeit, Protokoll unverändert, Thread-Zahl unabhängig von der Geräteanzahl. | **Umgesetzt, optional** (3.3). |
| **Dauerhafte mTLS-Verbindung** (Keep-Alive/WebSocket) je Agent | Spart den TLS-Handschlag je Meldung (alle 25 s je Client; der Anteil an der Leerlauf-CPU ist nicht gesondert gemessen), erfordert aber eine Änderung des Clients (Agent-Paket, Signatur, Verteilung) und eine neue Fehlerbehandlung bei Verbindungsverlust. Der Auftragsstatus bliebe über die Datenbank erhalten. | **Nicht umgesetzt**, Voraussetzung für 0.16: neues Agent-Paket (siehe ROADMAP.md). |
| **Server-Sent Events** für das Dashboard | Das Dashboard fragt alle 20 s `GET /api/devices/status` und `/api/agents` je Browser und Auftragsstand alle 1,5 s nur während einer laufenden Aktion. Bei drei Lehrkräften sind das rund 0,3 Anfragen/s: die Messung zeigte keinen Engpass. Jede SSE-Verbindung belegt im WSGI-Modell einen der 32 Anfrageplätze dauerhaft. | **Nicht umgesetzt.** Nutzen gering, Risiko für die Anfrageplätze; bei ASGI neu bewerten. |
| **Interne Nginx-Weiterleitung** (`X-Accel-Redirect`) für Downloads | Lehrkraft-Downloads (ZIP der Abgaben) belegen während der Übertragung einen Anfrageplatz, wenn die Verbindung langsam ist. | **Serverseitig umgesetzt, standardmäßig aus** (3.5). |

### 3.5 Dateiübertragung (Phase 4)
- **Übertragungsplätze:** Upload, ZIP-Erstellung beim Einsammeln und Verteilung teilen sich höchstens **4** gleichzeitige Plätze (`TRANSFER_LANES`). Weitere Übertragungen erhalten sofort „429 Es laufen bereits 4 Dateiübertragungen. Bitte in einigen Sekunden erneut versuchen.“ mit `Retry-After: 5`, statt Anfrageplätze zu belegen. Sperren, Nachrichten, Livebild und Statusabfragen verwenden diese Plätze nie und werden von großen Übertragungen nicht blockiert.
- Ein abgebrochener Upload hinterlässt keine Teildatei mehr.
- **Prüfungsende:** Das automatische und manuelle Ende einer Prüfung wartet bis zu 120 s auf einen freien Übertragungsplatz (`EXAM_LANE_WAIT`), damit Einsammeln und Sperre nicht an belegten Plätzen scheitern (Befund der Prüfung; Test `test_exam_end_collects_even_when_all_lanes_are_busy_for_a_moment`).
- **Interne Weiterleitung (optional, benötigt Nginx-Änderung):** Ist in der Umgebung des Dienstes `SCHULLINUX_NGINX_ACCEL=1` gesetzt (nicht durch Clients beeinflussbar, deshalb kein Request-Header), liefert der Server das Archiv nicht selbst aus, sondern antwortet mit `X-Accel-Redirect: /_protected/collections/<id>.zip`. Die Berechtigung wird vorher unverändert geprüft; der Pfad ist auf `collections/<32 hex>.zip` festgelegt. Ohne die Nginx-Einrichtung (alle bestehenden Installationen) gilt der bisherige Weg. **Die Nginx-Konfiguration wurde bewusst nicht in `nginx/schullinux.conf` aufgenommen und ist nicht getestet:** Nginx läuft als `www-data` und kann `/var/lib/schullinux` (Modus 750, Gruppe `schullinux`) nicht lesen; die Freigabe würde Schülerabgaben für einen weiteren Dienst lesbar machen und braucht eine Entscheidung (Sicherheitsgrenze, `AGENTS.md`). Vorschlag zur Prüfung auf dem Testserver:
  ```nginx
  location /_protected/collections/ { internal; alias /var/lib/schullinux/collections/; }
  ```
  zusammen mit `usermod -aG schullinux www-data`, Gruppenleserecht (`g+rx`) für `/var/lib/schullinux` und `collections/` und `Environment=SCHULLINUX_NGINX_ACCEL=1` in einer systemd-Ergänzung. Ohne die Umgebungsvariable bleibt alles beim bisherigen Weg.
- Uploads puffert Nginx bereits vollständig, bevor sie den Dienst erreichen (Standard `proxy_request_buffering on`); langsame Upload-Verbindungen belegen keinen Anfrageplatz.

### 3.6 Systemzustand (Phase 5)
Neuer Bereich „Systemzustand“ mit `GET /api/system` (SERVER_MONITORING.md). Der Abruf selbst ist leichtgewichtig (Dateien in `/proc`, drei Datenbankabfragen), wird nur bei geöffneter Ansicht alle 5 s ausgeführt.

## 4. Kompatibilität, Sicherung und Rückkehr

- **Datenbank:** keine Schemaänderung. WAL ist eine Eigenschaft der Datei; 0.14.x und früher öffnen eine WAL-Datenbank ohne Anpassung (Test `test_an_old_style_connection_without_pragmas_reads_a_wal_database`). Eine Rückkehr auf eine ältere Version ist ohne Datenmigration möglich.
- **Sicherung:** `scripts/update.sh` stoppt den Dienst und kopiert das **gesamte** Datenverzeichnis (`cp -a`), also Datenbank, `-wal` und `-shm` gemeinsam; die Wiederherstellung ersetzt es vollständig und entfernt neue Dateien. Test: `test_a_copy_with_wal_file_keeps_every_committed_row`. Eine manuelle Sicherung im laufenden Betrieb darf **nicht** nur `db.sqlite` kopieren, sondern muss `sqlite3 /var/lib/schullinux/db.sqlite ".backup ziel.sqlite"` verwenden (im WAL-Modus kann die Hauptdatei Transaktionen noch nicht enthalten).
- **Clients:** unverändert (Agent 0.7.2, Client-Paket 0.14.x, keine neue Signatur nötig). Einstellungen `engine`, `max_connections`, `per_address` sind optional; ohne sie gilt das Verhalten von 0.14.1.
- **Rückkehr zum Thread-Server:** `"engine"` aus `agent.json` entfernen, `systemctl restart schullinux`.

## 5. Offene Punkte
Messung auf Zielhardware (x86-64 mit 4 Kernen/4 GB und Raspberry Pi 5), Praxisabnahme des asynchronen Servers, Entscheidung zur Nginx-Weiterleitung, persistente Agentenverbindung (Clientänderung), Prüfung von 100 und 200 echten Clients. Siehe PRAXISABNAHME_0.15.0.md und ROADMAP.md.
