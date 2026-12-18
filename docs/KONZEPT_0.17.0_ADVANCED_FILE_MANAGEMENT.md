# Konzept 0.17.0 – Advanced File Management

Stand: Konzept, nichts umgesetzt. Grundlage: Entscheidungen von Andreas (12 Punkte), `SICHERHEITSPRUEFUNG_0.16.0.md` (Abschnitt C), `DATEIVERZEICHNISKONZEPT.md`, `API_VERTRAG_PRUEFUNGSABSCHLUSS.md`. Keine Änderung der Architekturgrenzen: Browser → Nginx 8443 → WSGI 8000; Dateien laufen über die bestehende SFTP-Chroot-Grenze, nicht über den Agentenkanal. Kein Veyon-Fallback.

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
