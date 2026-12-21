# API-Vertrag: Prüfungsabschluss und Aufbewahrung (0.16.0)

Nur Felder werden hinzugefügt; bestehende Felder bleiben unverändert.

## Client-Manifest
Der Client schreibt im abholbaren Abgabeverzeichnis `.manifest.json`:
`{"version":1,"written_at":<epoch>,"complete":true|false,"files":[{"name","size","sha256"}],"reset_at":<epoch>}`.
`reset_at` nennt den letzten Profilreset, der Abgaben weggesichert hat (0: keiner). Liegt er seit Prüfungsbeginn (verglichen werden `written_at - reset_at` auf der Client-Uhr mit `jetzt - started_at` auf der Server-Uhr), ist das Gerät höchstens `unvollstaendig`. Fehlt das Feld (älterer Abgleich oder Profilreset), ist es höchstens `unverifiziert`.
Punktdateien sind keine Abgaben und werden nicht eingesammelt.

## Prüfungsstart: alte Abgaben wegsichern
Vor Verteilung und Nachricht erhält jedes Gerät mit Fähigkeit `exam-start/1` den Auftrag `abgabe-beginn` (ohne Parameter; Ergebnis `{moved}`). Der Server wartet bis 30 s und verwirft nicht zugestellte Aufträge. `exam.results.start.submission_results[]`: `{id, ok, moved}` oder `{id, ok:false, error}`. Ohne Agentenbetrieb fehlt das Feld.

## Prüfungsende (`POST /api/exams/<id>/end`, automatisches Ende)
Reihenfolge: Nachricht, Sperre (falls `lock`), dann Einsammeln (falls `collect`). Die Sperre läuft auch bei Fehlern.
Für alle Geräte gemeinsam (eine Gesamtfrist ab Beginn des Einsammelns, Abfrage rundenweise parallel) wartet der Server bis zu 90 s (`MANIFEST_WAIT`) auf ein Manifest mit `written_at >= min(Ende, ends_at) - 5 s` und `complete=true`.
Fehlt jedes Manifest, gilt es nach 15 s als nicht vorhanden (älterer Client).

`exam.results.end.collection` (bisher `id`, `download`, `results`) erhält zusätzlich:
- `status`: Gesamtergebnis = schlechtestes Geräteergebnis: `ok` | `unverifiziert` | `unvollstaendig` | `fehler`.
- `counts`: Anzahl Geräte je Status (`{"ok":n,"unverifiziert":n,"unvollstaendig":n,"fehler":n}`).

Jeder Eintrag in `results[]` erhält:
- `status`: `ok` (Manifest frisch, vollständig, Name/Größe/SHA-256 stimmen) | `unvollstaendig` (`complete=false` oder Manifest nicht erneuert) | `unverifiziert` (kein Manifest oder Dateien außerhalb des Manifests) | `fehler` (Datei fehlt, Größe/Prüfsumme weicht ab, Abruf- oder Manifestfehler).
- `ok`: nur noch `true`, wenn `status=="ok"`.
- `verification`: `{status, manifest: complete|unvollstaendig|veraltet|fehlt|ungueltig|fehler, complete, checked, unlisted, problems[], summary}`.
- `error`: Klartext, wenn nicht `ok` (wie bisher).

Alles Gesammelte landet immer im Archiv, auch bei Fehlern. Die Prüfung wird `ended`, sobald Nachricht und Sperre ausgeführt sind und ein Archiv entstand. Scheitert das Archiv selbst (z. B. Speicherplatz, HTTP 507 beim manuellen Einsammeln), bleibt sie `running` wie bisher.

## Archivstatus und Aufbewahrung
Tabelle `archive_meta` (`id`, `exam_id`, `status` vollstaendig|teilweise|unverifiziert|unbekannt, `created_at`, `downloaded_at`).
Ein Archiv gilt als gesichert, sobald es einmal vollständig ausgeliefert wurde: 200 oder ein Bereich von Byte 0 bis Dateiende. `bytes=-1` oder `bytes=N-` mit N>0 vermerken nichts.
Restrisiko: hinter Nginx-Pufferung und bei `X-Accel-Redirect` bedeutet der Vermerk nur „Server hat vollständig übergeben“, nicht „Browser hat gespeichert“.
Kein Manifest kann auch bedeuten, dass das Schülerprofil zurückgesetzt wurde; die Abgaben liegen dann gesichert auf dem Gerät (`schulprofil zurueckholen`).

- `GET /api/retention` (angemeldet): `uploads_days`, `collections_days`, `exams_days`, `defaults`, `min_days`, `max_days`, `warn_days`, `last_run`, `last_result`, `editable`.
- `PUT /api/retention` (Administrator, CSRF): beliebige Teilmenge der drei Fristen, ganze Zahlen 1 bis 3650; sonst 400. Antwort: die gültigen Fristen.
- `GET /api/retention/expiring` (angemeldet; Lehrkräfte nur eigene Archive, Uploads nur Administrator): `{now, days:7, items[]}` mit `id, category (uploads|collections|exams), kind (upload|archive), size, expires_at, expired, exam, exam_title, archive_status, downloaded, blocked_until_downloaded, download` (Link oder `null`). Bereits abgelaufene, noch vorhandene Elemente (z. B. ungesicherte Prüfungsabgaben) erscheinen mit `expired:true`.
- Speicherplatz: Einsammeln und Hochladen liefern `507`, wenn weniger als max(500 MB, 2 x erwartete Größe) frei sind.

CLI: `manage.py retention-show | retention-set [--uploads N] [--collections N] [--exams N] | retention-run [--dry-run]`.

## 0.17.0: servergenerierte Abschluss-ID statt Zeitvergleich
Nur Felder kommen hinzu; `version` des Manifests bleibt 1. Tabellen `exam_closures` (je Prüfung und Versuch, eindeutig, solange offen) und `exam_closure_devices` (je Gerät: Nonce-Hash, Zustand, Prüfergebnis).
- **Ablauf:** Prüfungsende (manuell/automatisch) → optionale Speicherphase (`save_seconds` 0–600; nur Abgabeordner/Manifest zählt, nie ungespeicherte Anwendungsinhalte) → Nachricht → **Sperre unabhängig von Übertragungsplätzen und Erfolg** → je Gerät Auftrag `abgabe-abschluss` (Nonce) → Manifest per SFTP → Prüfung (`closure` = Hash der Nonce **und** SHA-256 des Manifests = gemeldeter Wert **und** Dateien stimmen) → Einsammeln als Auftrag `exam_collect` (P0) → Archiv → Anzeige je Gerät.
- **Ergebnis je Gerät:** vollständig (`ok`), unvollständig (`unvollstaendig`), unverifiziert (`unverifiziert`), fehlerhaft (`fehler`), dazu „nicht eingesammelt“. Fehlende, falsche oder alte Abschluss-ID führt nie zu `ok` (Manifest ohne passende ID: höchstens unvollständig; abweichender Manifest-Hash: fehlerhaft). Clients ohne `exam-close/1`: bisherige Zeitprüfung, **höchstens unverifiziert**.
- `GET /api/exams/<id>/closure` → `{id, state (claimed|messaging|locking|collecting|archiving|done|partial|failed|unknown), attempt, created_at, finished_at, archive_id, archive_confirmed, archive_confirmed_by, archive_confirmed_at, archives[], summary{expected, ok, unvollstaendig, unverifiziert, fehler, fehlend}, devices[{device_id, name, state, label, verification, error, attempt}], error, details}`. Je Gerät gilt der jüngste Versuch.
- `POST /api/exams/<id>/closure/recollect {device_ids?}` → 202 `{transfer_id, attempt, status}`: neuer Versuch `attempt+1` nur für gewählte/nicht gesicherte Geräte; bereits gesicherte Abgaben (`ok`) werden nie überschrieben, jeder Versuch schreibt ein neues Archiv; Teilergebnisse bleiben erhalten.
- `POST /api/exams/<id>/archive-confirm` → `{confirmed_by, confirmed_at}` (Tabelle `archive_confirm`): **ausdrückliche Archivierungsbestätigung** der verantwortlichen Lehrkraft (oder eines Administrators), nur bei beendetem Abschluss (sonst 409). Ein Download oder eine Übergabe an Nginx gilt nie als Bestätigung.
- **Aufbewahrung (90 Tage Standard):** Prüfungsarchive werden nur gelöscht, wenn bestätigt **und** alle Geräte gesichert sind; sonst erscheinen sie in `unsecured_overdue` (`confirmed`, `secured`). `retention/expiring` liefert zusätzlich `confirmed`, `secured`; `blocked_until_downloaded` bedeutet jetzt „nicht bestätigt oder nicht gesichert“.
- **Neustart:** offene Abschlüsse werden `unknown`, die Prüfung bleibt `running`, keine automatische Wiederholung; `end_due_exams` überspringt Prüfungen mit vorhandener Abschlusszeile (behebt doppelte Nachricht/Sperre nach Neustart). Scheitert der Platzerhalt (`kein Übertragungsplatz`, 502 `closure_failed`), bleibt die Prüfung `running`, die Sperre ist erfolgt.
- Speicher/Admin: `GET /api/storage`, `PUT /api/storage/settings`, `GET /api/storage/deletions`, `POST /api/storage/cleanup {dry_run}` (Standard Trockenlauf), `GET /api/retention/expiring?format=csv` (Formelzeichen neutralisiert).
