# API-Vertrag: Prüfungsabschluss und Aufbewahrung (0.16.0)

Nur Felder werden hinzugefügt; bestehende Felder bleiben unverändert.

## Client-Manifest
Der Client schreibt im abholbaren Abgabeverzeichnis `.manifest.json`:
`{"version":1,"written_at":<epoch>,"complete":true|false,"files":[{"name","size","sha256"}]}`.
Punktdateien sind keine Abgaben und werden nicht eingesammelt.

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
