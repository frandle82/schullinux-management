# Sicherheitsprüfung 0.15.1 (Stabilisierung)

Stand: Vorbereitung, nicht veröffentlicht. Ausgang `ebbbde9` (0.15.0). Umfang: nur Server und Werkzeuge; Agentenprotokoll, Agent-Paket (0.7.2) und Datenbank unverändert. Die Trennung von 0.16.0 (persistenter Kanal) ist in `docs/VERSIONSTRENNUNG.md` beschrieben.

| Nr. | Stufe | Befund | Stand |
| --- | --- | --- | --- |
| 1 | hoch | Mehrere offene Meldungen desselben Geräts (WLAN-Wechsel, Agent-Neustart): die ältere, tote Verbindung konnte einen Auftrag annehmen; er ging verloren (`unknown`). | **Behoben**: Generationszähler (`new_generation`, `is_current`), nur die jüngste Meldung stellt zu; Auftrag zurück auf `pending`, wenn die Verbindung vor dem Senden schloss (`settle`). Der Client kann keine Generation vorgeben (`_generation` wird verworfen). Tests in `tests/test_jobs.py`, `tests/test_agent_async.py`. |
| 2 | hoch | Prüfungsende: Einsammelfehler (belegte Plätze, volle Platte) brach das Ende ab, ohne zu sperren. | **Behoben**: Nachricht und Sperre laufen immer, danach wird der Fehler gemeldet; die Prüfung bleibt offen. |
| 3 | mittel | Registrierung: globale Sperre durch wenige Geräte möglich, unbegrenzte Signierprozesse, Flut im Sicherheitsprotokoll. | **Behoben**: Begrenzung je Adresse, höchstens zwei Signierprozesse, Protokoll höchstens einmal je Sekunde mit Zähler. |
| 4 | mittel | `X-Real-IP` ließe sich von einem Nicht-Proxy fälschen. | **Behoben**: Header zählt nur von vertrauenswürdigen Proxys (Standard Loopback, `SCHULLINUX_TRUSTED_PROXIES`); `tests/test_enrollment.py`. |
| 5 | mittel | Bestehende Nginx-Einrichtungen erhielten den Header nie (Updates ändern Nginx nicht). | **Behoben**: `deployment/server/nginx-real-ip.sh` (idempotent, Sicherung, `nginx -t`, Rollback), Aufruf durch `scripts/update.sh`; `tests/test_nginx_real_ip.sh`. In der Praxis zu prüfen: echte Nginx-Umgebung. |
| 6 | mittel | Verteilung nicht atomar; abgebrochene Übertragung hinterließ eine abgeschnittene Datei, die der Abgleich weiterverteilte. | **Behoben**: `.part` und Umbenennen. **Vor Praxis prüfen:** `rename` nach `-rm` im SFTP-Chroot. |
| 7 | mittel | Asynchroner Server: lange Schreibvorgänge und große Paket-Downloads hielten die Abfragen anderer Geräte auf. | **Behoben**: getrennte Pools. Der asynchrone Server bleibt **nicht** Standard (Entscheidung Andreas). |
| 8 | mittel | `pgrep -f schullinux-session-agent` durch Schülerprozess fälschbar; `update_keys` der Schulkonfiguration nicht verglichen. | **Behoben** im Client-Einrichtungsprogramm (`/proc`-Prüfung; Abgleich `update_keys_mismatch`/`_invalid`/`_extra`, nie stille Übernahme). Wirkt erst mit neuem Client-Paket. |
| 9 | niedrig | Abgebrochener Upload hinterließ eine Teildatei. | **Behoben**. |
| 10 | niedrig | Browsertest zählte einen fehlenden Browser nicht als Fehler bzw. suchte nur `/usr/bin/chromium`. | **Behoben**: Erkennung für Linux und macOS; fehlender Browser oder `node` = nicht bestanden (Exit 2). |
| 11 | hoch (Organisation) | Entwicklungsschlüssel `5ea374e86d65911c` könnte ein Release signieren. | **Behoben im Werkzeug** (`--release`-Sperre, Test auf private Schlüssel im Arbeitsbaum); Schlüsselwechsel vor Produktivfreigabe, siehe `docs/UPDATE_SECURITY.md`. |

Offen/verbleibende Risiken: Nginx-Skript und `rename` im Chroot nur gegen Attrappen getestet; Client-Korrekturen (Befund 8) erst mit neuem `.deb` wirksam; Uploads ohne Besitzer und Aufbewahrungsfristen sind Teil von 0.16.0 beziehungsweise 0.17.0.
