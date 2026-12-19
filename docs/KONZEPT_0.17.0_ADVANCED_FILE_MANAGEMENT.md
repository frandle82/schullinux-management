# Konzept 0.17.0 – Advanced File Management

Stand: Konzept; Umsetzung auf Branch `feat/v0.17.0-dateiverwaltung` (Basis `049512f`). Verbindlicher Architekturvertrag: Abschnitt 8 ff. (Prüfung architecture-reviewer, 2026-12-19; Freigabe Andreas). Grundlage: Entscheidungen von Andreas (12 Punkte), `SICHERHEITSPRUEFUNG_0.16.0.md` (Abschnitt C), `DATEIVERZEICHNISKONZEPT.md`, `API_VERTRAG_PRUEFUNGSABSCHLUSS.md`. Keine Änderung der Architekturgrenzen: Browser → Nginx 8443 → WSGI 8000; Dateien laufen über die bestehende SFTP-Chroot-Grenze, nicht über den Agentenkanal. Kein Veyon-Fallback.

## 1. Ausgangslage (0.16.0)
Upload, Verteilung und Einsammeln laufen synchron in einer HTTP-Anfrage ohne Fortschritt; höchstens 4 gleichzeitige Übertragungen (weitere 429). Neu in 0.16.0: Download mit `Range`, atomare Verteilung (`.part`), Aufbewahrungsfristen 30/30/90 Tage (konfigurierbar per API/CLI, keine Oberfläche), Prüfungsabschluss mit Abgabe-Manifest, Verzeichniskonzept Original/Arbeit/Abgabe.

## 2. Ziele und Abnahmekriterien
| Ziel | Abnahme |
| --- | --- |
| Asynchrone Übertragungsaufträge | `POST` legt einen Auftrag an und antwortet sofort (202 mit ID); Verteilung/Einsammeln laufen im Hintergrund, begrenzt durch die bestehende Übertragungsbahn (Warteschlange statt 429). Ein Serverneustart verliert keinen Auftrag: offene Aufträge gehen auf `unknown`/`wartend` und werden nie doppelt ausgeführt. |
| Fortschrittsanzeige | `GET /api/transfers/<id>` (Polling, 2 s): Zustand, je Gerät Datei x von y, Bytes, Fehler. Server-Sent Events bleiben zurückgestellt. Oberfläche nur mit REA. |
| Wiederaufnahme von Uploads | Upload in Stücken (z. B. 8 MiB) mit `Upload-ID`, `Content-Range`, Abfrage des Offsets (`HEAD`); Abbruch und Wiederaufnahme nach Browser-/WLAN-Wechsel; Nginx `proxy_request_buffering off` nur für diese Route; Teilstände gehören dem Benutzer, verfallen nach 24 h. |
| Integritätsprüfung | SHA-256 über die ganze Datei beim Upload (Browser berechnet, Server prüft), je Gerät nach Verteilung (Manifest wie beim Einsammeln) und beim Einsammeln; Abweichung = Fehler je Gerät, nie „Erfolg“. |
| Materialbibliothek | Dauerhafte Ablage wiederverwendbarer Unterrichtsmaterialien mit Besitzer, Name, Beschreibung, Version, Größe, SHA-256; Verteilen aus der Bibliothek ohne erneuten Upload; Zugriff nur für Besitzer und Administratoren (Behebt Befund C8, Uploads ohne Besitzer). |
| Aufbewahrung | Oberfläche für die Fristen aus 0.16.0 (Admin), Hinweis auf bald ablaufende Elemente mit Export; Bibliotheksmaterial läuft nicht ab (nur auf Wunsch). Prüfungsabgaben nie ohne Sicherung gelöscht. |

## 3. Datenmodell (additiv, idempotente Migration)
- `transfers(id, owner, kind[upload|distribute|collect], status[queued|running|done|partial|failed|cancelled|unknown], created_at, started_at, finished_at, total_bytes, done_bytes, error)`; `transfer_items(transfer_id, device_id, name, size, sha256, status, error)`.
- `uploads_partial(id, owner, name, size, sha256, received, updated_at)`; Dateien unter `DATA/uploads/.partial/` (Modus 0600, kein Symlink-Folgen).
- `library_items(id, owner, name, description, version, size, sha256, path, created_at)`; Dateien unter `DATA/library/`.
- Bestehende Tabellen, IDs, Rollen, Einstellungen und `archive_meta` bleiben unverändert.

## 4. Sicherheitsgrenzen (unverändert verbindlich)
- Schülerkontrollierte Pfade werden nie privilegiert kopiert (keine Symlinks, keine Hardlinks); Namen werden wie bisher bereinigt (`safe_filename`/`submission_name`), NFC/NFD-Dubletten behandelt.
- Bearbeitete Schülerdateien werden nie überschrieben (0.16.0); die Verteilung aus der Bibliothek nutzt dieselben Regeln.
- Keine automatische Löschung laufender Aufträge oder ungesicherter Prüfungsabgaben; Löschläufe protokollieren nur Anzahl und Größe.
- Autorisierung je Auftrag: Lehrkräfte sehen nur eigene Aufträge/Bibliothekseinträge, Administratoren alle. CSRF und Rollenprüfung wie bei bestehenden Endpunkten.
- Grenzen: Anzahl offener Teil-Uploads je Benutzer, Gesamtgröße der Bibliothek, Mindestreserve freien Platzes (mindestens 500 MB oder 2× Dateigröße).

## 5. Umsetzungsschritte und Verantwortung
1. Backend (`backend-engineer`, Sonnet medium): Tabellen, Auftragswarteschlange, Upload in Stücken, Integrität, Bibliothek-API, Tests. Besitzer von `app.py`.
2. Deployment (`deployment-engineer`, Sonnet high): Nginx-Route für Stückupload (`nginx-real-ip.sh`-Muster: idempotent, Sicherung, `nginx -t`, Rollback), Client-Manifest für Verteilung (`schullinux-transfer-sync`).
3. Frontend (`frontend-engineer`, Sonnet high, **REA zwingend**): Fortschritt, Wiederaufnahme, Bibliothek, Aufbewahrungseinstellungen, Anzeige der Prüfungsergebnisse je Gerät.
4. Prüfung: `security-reviewer` (Opus high) für Upload in Stücken, Pfade, Bibliothekszugriff; `qa-engineer` für Regression und Lasttest (parallele Übertragungen bei 50 Clients).
Nie zwei Agenten gleichzeitig in derselben Datei.

## 6. Reihenfolge und Abhängigkeiten
Zuerst Serverseite ohne Oberfläche (testbar per API), dann Nginx, dann Oberfläche. Die Zertifikatserneuerung (Entwurf: `SICHERHEITSPRUEFUNG_0.16.0.md`, Abschnitt E) ist **keine** Bedingung für 0.17.0, aber ein Blocker für die Produktivfreigabe (siehe ROADMAP.md); sie sollte vor dem Praxisbetrieb von 0.17.0 fertig sein, weil Clientzertifikate nach 825 Tagen ablaufen.

## 7. Risiken
1. Upload in Stücken hinter Nginx: Pufferung und Zeitüberschreitungen müssen auf echter Nginx-Umgebung geprüft werden.
2. Fortschritt per Polling erzeugt Last bei vielen offenen Oberflächen; Begrenzung 2 s und Nur-Aktive-Aufträge.
3. Hintergrundaufträge nach Neustart: klarer Zustand `unknown`, nie stille Wiederholung.
4. Speicherbedarf der Bibliothek auf Zielhardware (4 GB RAM, begrenzter Plattenplatz): Quote und Warnung.

## 8. Architekturvertrag (freigegeben 2026-12-19)

### 8.1 Module und Importrichtung
| Modul | Importiert | Besitzt |
| --- | --- | --- |
| `certlife.py` | nur stdlib (Blatt) | zentraler Prüfhelfer `authenticate`, Erneuerung, Widerruf, `agent_certs` |
| `storage.py` | nur stdlib | Reservierung, Reserve, Quoten, Abgleich, Aufbewahrung, `deletion_log`, `storage_settings` |
| `uploads.py` | `storage` | `upload_sessions` |
| `library.py` | `storage`, `uploads` | `library_items`, `library_versions` |
| `transfers.py` | `storage` | Platzplaner (ersetzt `TRANSFER_SLOTS`, `ACTIVE_TRANSFERS`, `.transfer.lock`), Ausführer je Platz, SFTP-Helfer, `transfer_jobs`, `transfer_job_items` |
| `exams_close.py` | `transfers`, `storage` | `exam_closures`, Manifest-/Abschlussprüfung, ersetzt `EXAM_ENDING`/`EXAM_AUTO_FAILED` |
`agent_server`, `agent_async`, `onboarding` importieren `certlife`. `app.py` importiert alle und übergibt `con`, `device_action`, `audit`, `agent_server.create_job` per `configure(...)`; kein Modul importiert `app` (Importgraph-Test). `app.py` behält `retention_run/save/status` als Namen (`manage.py` importiert sie).

### 8.2 Datenmodell (additiv, `IF NOT EXISTS`; je Modul `migrate(c)` mit Eintrag in `schema_migrations`: `0.17.0-files`, `0.17.0-certs`)
Maßgeblich ist die DDL in den Modulen `storage.py`, `uploads.py`, `library.py`, `transfers.py`, `exams_close.py`, `certlife.py`; Spalten und Zustandsmengen:
- `storage_settings(key PK, value, updated_at, updated_by)`; Defaults im Code: library_total 20 GiB, library_per_owner 5 GiB, uploads_open_max 3, lanes 4, lanes_exam_reserved 1, chunk 8 MiB, file_max 100 MiB, reserve_pct 10, reserve_min 2 GiB, upload_ttl 86400.
- `upload_sessions(id, owner_id→users SET NULL, owner_name, purpose[transfer|library], filename, size 1..file_max, sha256, received 0..size, reserved_bytes≥0, state[open|verifying|complete|consumed|failed|aborted|expired], created_at, updated_at, expires_at, error)`; Indizes (owner_id,state), (state,expires_at).
- `library_items(id, owner_id, owner_name, title, description, current_version, created_at, updated_at, deleted_at, delete_after NULL=nie)`; `library_versions(id, item_id→items RESTRICT, version, filename, size>0, sha256, path UNIQUE, created_at, created_by, upload_session_id SET NULL, deleted_at, UNIQUE(item_id,version))`.
- `exam_closures(id, exam_id TEXT (kein FK; exams.id ist TEXT), attempt, requested_by, auto, since, lock_requested, collect, state[claimed|messaging|locking|collecting|archiving|done|partial|failed|unknown], archive_id, summary, reserved_bytes, boot_id, created_at, finished_at, error, UNIQUE(exam_id,attempt))`; eindeutiger Teilindex auf `exam_id` für offene Zustände (ersetzt `EXAM_ENDING` prozessübergreifend). `exam_closure_devices(closure_id→CASCADE, seq, device_id SET NULL, device_name, nonce_hash, agent_job_id, supported, manifest_sha256, state[pending|sent|reported|fetched|ok|unvollstaendig|unverifiziert|fehler|unknown], verification, PK(closure_id,seq))`.
- `transfer_jobs(id, kind[distribute|collect|exam_collect|zip|archive], owner_id, owner_name, priority 0..3, state[queued|running|cancelling|done|partial|failed|cancelled|expired|unknown], exam_closure_id, retry_of, legacy_transfer_id, archive_id, reserved_bytes, total_bytes, done_bytes, items_total, items_done, created_at, queue_expires_at, started_at, finished_at, boot_id, error_code, error)`; Index (state,priority,created_at), (owner_id,created_at). `transfer_job_items(job_id→CASCADE, seq, device_id SET NULL, device_name, file_name, source_kind[upload|library|device], source_ref, size, sha256, state[pending|running|ok|failed|mismatch|cancelled|unknown], bytes_done, verification, error_code, error, started_at, finished_at, PK(job_id,seq))`. Zielgeräte sind je Auftrag unveränderlich (Zeilen werden nur angelegt, nie geändert).
- `agent_certs(fingerprint PK, device_id→devices CASCADE, state[active|pending|retiring|revoked], serial, not_before, not_after, not_after_source[signed|peer|estimated], renewed_from→agent_certs, renewal_id UNIQUE, created_at, activated_at, retire_until, revoked_at, revoke_reason)`; eindeutige Teilindizes: höchstens ein `active` und ein `pending` je Gerät.
- `deletion_log(id, at, actor, category[uploads|upload_sessions|collections|exams|library|leftover], object_id, count, bytes, reason[retention|user|admin|expired|orphan|abort], dry_run)`; keine Dateinamen.
- Migration nachfüllen: `INSERT OR IGNORE INTO agent_certs` aus `agents` (active→active, sonst revoked, `not_after=enrolled_at+825d`, Quelle `estimated`; beim nächsten TLS-Handschlag mit `peer` überschrieben). Vor der Migration SQLite-Sicherung per Backup-API. Bestehende Tabellen (`transfers`, `archive_meta`, `agents`) unverändert.
- Transaktionen: jeder Übergang eine kurze `BEGIN IMMEDIATE`-Transaktion; nie SFTP/Netz/Hash innerhalb. Reservierung und Anlegen der Zeile gemeinsam. Upload: erst `pwrite`+`fsync`, dann Zeile. Bibliothek: erst `rename`, dann Zeile (verwaiste Dateien räumt der Abgleich). Invariante: `agents.certificate_fingerprint` = aktiver Fingerabdruck.
- Rückfall auf 0.16.0: neue Tabellen werden ignoriert; `DATA/uploads/.sessions/` und `DATA/library/` passen nicht auf `UPLOAD_RE`/`ARCHIVE_RE` (nicht gelöscht, nicht aufgeräumt); jeder fertige Auftrag schreibt weiter `transfers`/`archive_meta`; `pending`-Zertifikate bekommen 403 und der Agent fällt auf das alte zurück.

### 8.3 Zustandsautomaten (Neustart: Zeilen mit fremder `boot_id` → `unknown`, nie stille Wiederholung)
- Auftrag: `queued→running→done|partial|failed`; `queued→cancelled|expired` (`queue_expires_at` 30 min); `running→cancelling→cancelled|partial`; Neustart `running|cancelling→unknown`, Reservierung 0. Wiederholung = neuer Auftrag mit `retry_of` und nur den offenen Teilaufträgen, nur manuell.
- Teilauftrag: `pending→running→ok|failed|mismatch`; `pending→cancelled`; Neustart `running→unknown`. Prüfsummenabweichung ist nie `ok`.
- Upload: `open→verifying→complete→consumed`; `verifying→failed`; `open→aborted|expired` (24 h). Neustart: `received` mit Dateigröße abgleichen, `verifying→open`.
- Zertifikat: `pending→active` nur durch Bestätigung; `pending→revoked` (24 h, Widerruf, neuer Antrag); `active→retiring` (Nachfolger bestätigt); `active|retiring→revoked`; `retiring→revoked` nach 7 Tagen. „Abgelaufen“ = `not_after<now`, kein Zustand.
- Abschluss: `claimed→messaging→locking→collecting→archiving→done|partial`; jeder → `failed`; Neustart → `unknown`, Prüfung bleibt `running`, keine automatische Wiederholung; `end_due_exams` überspringt Prüfungen mit vorhandener Abschlusszeile (behebt doppelte Nachricht/Sperre nach Neustart); neuer Versuch = `attempt+1`.

### 8.4 Speicherreservierung
Reserviert = Summe `reserved_bytes` über offene `upload_sessions`, `transfer_jobs`, `exam_closures`. Zulassung in `BEGIN IMMEDIATE` (serialisiert auch `manage.py`): `frei = f_bavail*f_frsize − reserviert`; zulassen, wenn `frei − bedarf ≥ max(10 % Dateisystemgröße, 2 GiB)`, sonst HTTP 507 (`error_code=reserve`); Quoten im selben Schritt (Bibliothek 20/5 GiB inkl. offener Bibliotheks-Uploads → 507 `quota`; >3 offene Uploads je Benutzer → 429; Größe >100 MiB → 413). Bedarf: Upload `size−received` (je Abschnitt verringert); Verteilen 0; Einsammeln/ZIP nach Auflistung je Gerät 2×Summe nachreservieren (scheitert nur dieses Gerät, 507); Archiv Summe der Rohdaten. Freigabe in derselben Transaktion wie der Endzustand. Abgleich beim Start, alle 5 min und nach Fehlern; verwaiste `.part`/Sitzungs-/Bibliotheksdateien nach 24 h löschen (mit `deletion_log`). Ungesicherte Prüfungsabgaben werden nie zur Platzfreigabe gelöscht.

### 8.5 Zertifikatserneuerung
- `certlife.authenticate(c, fp, purpose, peer_not_after)`: `agent`/`renew` nur `active`, `confirm` nur `pending`; immer `not_after>now` und Gerät aktiv; `retiring` → 409, sonst 403. **Alle** Pfade (elf SQL-Stellen: `agent_server.py` 586, 1028, 1078, 1139, 1197, 1223, 1233; `agent_async.py` 253, 280, 353, 368; `onboarding.py` 90) nutzen ihn; Test: kein SQL mit `certificate_fingerprint` außerhalb `certlife.py`/Migration.
- Ablauf: Agent 0.9.0 prüft `notAfter`, bei <60 Tagen (mit Zufallsverzögerung) lokale Schlüsselerzeugung (`*.new`, 0600, fsync). `POST /v1/renew` (mTLS mit aktivem Zertifikat, `{protocol,csr}`) → 200 `{renewal_id,certificate,ca,not_after}`, 409 `not_due`, 429 (>1 je 24 h), 404 bei altem Server (Agent versucht erst nach 24 h erneut). Gleicher öffentlicher Schlüssel → dasselbe `pending`; anderer ersetzt es (altes → `revoked`). Gegenbeweis: neue TLS-Verbindung mit neuem Paar, dann `POST /v1/renew/confirm {renewal_id,previous_fingerprint}`; in einer Transaktion `pending→active`, alt→`retiring`, `agents.certificate_fingerprint` neu; danach `notify([id])`, alter Kanal schließt mit 4409; wiederholte Bestätigung idempotent. Agent tauscht atomar. Wiederanlauf: `.new` vorhanden → zuerst Bestätigung; 200 → tauschen, 403 → verwerfen.
- Abgelaufen: nie Selbsterneuerung; nur Admin-Registrierungscode, gebunden an die vorhandene Geräte-ID (Code enthält `device_id`; `enroll` widerruft in seiner Transaktion alle Zertifikate des Geräts, behält Raum/ID).
- Widerruf: eine Transaktion setzt alle `agent_certs` des Geräts (auch `pending`/`retiring`) auf `revoked` + bisherige Schritte; danach `notify([id])`, offene Kanäle schließen mit 4403. `forget` löscht `agent_certs`.
- Agent 0.8.0: unverändert kompatibel, keine Erneuerung; Oberfläche warnt ab 60 Tagen vor Ablauf.

### 8.6 Abschluss-ID (Entscheidung)
Transport über den bestehenden authentifizierten Auftragsweg (`agent_jobs`), Manifest weiter per SFTP. Server erzeugt je Gerät eine 128-Bit-Nonce (gespeichert nur `nonce_hash`) und sendet Auftrag `abgabe-abschluss {closure}` an Agenten mit Fähigkeit `exam-close/1`. Agent (root) schreibt `/run/schullinux-transfer/closure` (root-eigenes Verzeichnis, 0600, `O_NOFOLLOW`) und startet `schullinux-transfer-sync`; dieser liest die Datei nach der Sperre `lock` und schreibt `"closure"` ins Manifest (`version` bleibt 1); zeigt die Datei nach dem Lauf eine andere ID, genau ein Wiederholungslauf. Agent meldet `{closure_ok, manifest_sha256, complete}` (keine Dateiinhalte). Server holt das Manifest per SFTP und verlangt: Hash von `closure` = `nonce_hash` **und** Hash der Bytes = gemeldetes `manifest_sha256`. Ohne Fähigkeit: Zeitprüfung, Ergebnis höchstens `unverifiziert`. Kein privilegierter Zugriff auf schülerkontrollierte Pfade, Chroot unverändert, keine Uhrabhängigkeit (`MANIFEST_SKEW` entfällt für neue Clients). Die Nonce kommt in kein Protokoll. Fähigkeit nur melden, wenn Agent 0.9.0 und neue Synchronisation installiert sind.

### 8.7 Priorität und Plätze
Nachricht und Sperre laufen über `POOL_ACT` und belegen nie einen Übertragungsplatz. Prioritäten: P0 Prüfungsabschluss-Einsammeln, P1 manuelles Einsammeln, P2 Verteilen, P3 ZIP/Export. 4 Plätze; normale Aufträge höchstens 2 (Korrektur C17-003, ursprünglich 3: der dritte normale Platz bleibt Upload-Abschnitten und synchronen Aufrufen), einer für Abschlüsse reserviert (Abschlüsse dürfen jeden freien nutzen). Wartet ein Abschluss, startet kein neuer normaler Auftrag; laufende werden nicht abgebrochen, Verteilungen geben den Vorrang an Teilauftragsgrenzen ab. Eigene Ausführer je Platz statt gemeinsamem `POOL_FILES` (Befund: Einsammeln wartet sonst hinter Verteilungen). Der erste Abschluss wartet nie; weitere höchstens 120 s, danach `failed` („kein Übertragungsplatz“), Prüfung bleibt `running`, Sperre bereits erfolgt, erneutes Einsammeln möglich.

### 8.8 Risiken (priorisiert)
1 Auth-Konsolidierung (übersehene Abfrage); 2 gemeinsamer `POOL_FILES`; 3 doppeltes Prüfungsende nach Neustart; 4 Manifestversion (nur `version:1` rückwärtskompatibel); 5 verwaiste Reservierungen; 6 Tests patchen `app.MANIFEST_SLEEP/LANE_WAIT/TRANSFER_SLOTS` (müssen angepasst werden); 7 Ferien >60 Tage braucht Admin-Code; 8 nur 3 Plätze für normale Aufträge (Lasttest, Nginx-Pufferung).

## 9. P0: Zustellverzug 107 s (Praxisabnahme 0.16.0, Szenario 7)
Analyse (Quellcode, 049512f; nicht praktisch bestätigt): Nach Agent-Neustart meldet der Agent Sitzungsfähigkeiten erst ab der dritten Meldung (`client/schullinux-agent`: `capabilities()` ~544, `sync()` ~472/979, Pause ~992 = 25 s); der Server stellt Aktionen ohne gemeldete Fähigkeit nicht zu (`agent_server.py:969`). Erwartung 2×25 s plus Ausfallzeit; ob 107 s ab Auftrag oder ab Neustart gemessen wurden, ist offen. Weitere plausible Pfade: Serverneustart mit Rückzug 5+10+20+40 s und 300 s Langabfrage nach drei Fehlschlägen; `deliver_job` nimmt eine `BEGIN IMMEDIATE`-Transaktion im Prüfpool. Keine Doppelausführung gefunden (`seen.json` vor Ausführung, einmaliger `pending→delivered`). Korrektur (Client, 0.9.0): bei geänderten Fähigkeiten nach `sync()` sofort erneut melden; Pause ≤5 s, solange Sitzung fehlt oder `caps` leer; `sync()` nicht vorziehen; Server: einmaliges Log bei liegenbleibendem Auftrag. Regressionstests ohne Wartezeit (gefälschte Uhr). Die praktische Nachprüfung übernimmt Codex.
