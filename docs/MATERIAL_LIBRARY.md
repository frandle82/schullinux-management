# Materialbibliothek (0.17.0)

Code: `library.py`; Routen in `app.py`; Oberfläche `static/library.js`. Stand: Entwicklungsstand, nicht praktisch abgenommen.

## Funktionen
Upload (über die Chunk-Upload-Sitzung mit `purpose: "library"`), dauerhafte Speicherung unter `DATA/library/<item>/<version>-<Name>` (atomar per `rename`), Titel, Beschreibung, Kategorie, Versionierung (ältere Versionen bleiben abrufbar, Versionsnummern werden nie wiederverwendet), Suche und Filter (`LIKE` mit Escape, Kategorie, Besitzer nur Administrator), Download mit `Range`, Integritätsprüfung (Größe und SHA-256 gegen den Eintrag), Verteilung aus der Bibliothek ohne erneuten Upload (202-Auftrag, `source_kind=library`, Größe und Hash werden vor dem Senden erneut geprüft), gezieltes Löschen (Version oder Material; nicht, solange ein offener Auftrag es nutzt: 409 `in_use`), Speicherverbrauch.

| Route | Zweck |
| --- | --- |
| `GET /api/library?q=&category=&owner_id=&limit=&offset=` | Liste `{total, items[]}` |
| `POST /api/library {upload_id,title,description,category}` | neues Material (201) |
| `GET/PATCH/DELETE /api/library/<id>` | Details, Metadaten, Löschen |
| `POST /api/library/<id>/versions {upload_id}`, `DELETE …/versions/<n>` | Versionen |
| `GET /api/library/<id>/download?version=` | Download (Pfad-Containment, kein Symlink) |
| `POST /api/library/<id>/verify`, `POST …/distribute {device_ids,version?}` | Prüfen, Verteilen (202) |
| `GET /api/library/usage` | Verbrauch gesamt/je Besitzer |

## Berechtigungen
Lehrkräfte verwalten ausschließlich eigene Materialien, Administratoren alle. Jede Funktion autorisiert serverseitig; fremdes und nicht vorhandenes Material liefern dieselbe 404 (kein Existenzhinweis). Behebt Befund C8 aus SICHERHEITSPRUEFUNG_0.16.0.md (Uploads ohne Besitzer).

## Speicher
Standardquoten (konfigurierbar, `storage_settings`): gesamt 20 GiB, je Lehrkraft 5 GiB, Datei höchstens 100 MiB, Mindestreserve 10 % (mindestens 2 GiB); Überschreitung → **HTTP 507** (`quota` bzw. `reserve`). Offene Bibliotheks-Uploads zählen zur Quote. Bibliotheksmaterial wird **nie automatisch gelöscht**.

## Konzeptionell vorbereitet, nicht umgesetzt
- Freigabe an Fachkollegen: mögliche Tabelle `library_shares(item_id, user_id, rights)`; der Zugriff läuft bereits ausschließlich über eine zentrale Prüffunktion (`_item()`), dort wäre die Freigabe einzufügen.
- Deduplizierung: bewusst nicht umgesetzt (sichere Berechtigungs- und Löschlogik bei gemeinsam genutzten Blöcken nicht nachgewiesen).
- Abgleich verwaister Dateien unter `DATA/library` gehört zu `storage.reconcile` (Ergänzung offen, siehe HANDOVER).
