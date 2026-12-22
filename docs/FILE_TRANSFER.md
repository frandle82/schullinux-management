# Dateiübertragung (0.17.0)

Stand: Entwicklungsstand, nicht praktisch abgenommen. Vertrag: KONZEPT_0.17.0 Abschnitt 8. Code: `transfers.py` (Aufträge, Plätze), `uploads.py` (Upload in Stücken), `storage.py` (Reservierung, Quoten), `app.py` (Routen, SFTP-Ausführer). Dateiinhalte laufen nie über den WebSocket-Steuerungskanal, sondern über die bestehende SFTP-Chroot-Grenze.

## Aufträge
`POST /api/files/distribute {file_id, device_ids}` und `POST /api/files/collect {device_ids}` legen einen Auftrag in `transfer_jobs` an und antworten sofort mit **202** `{id, state:"queued", status:"/api/transfers/<id>"}`. Die Zielgeräte stehen je Auftrag unveränderlich in `transfer_job_items`. Verarbeitung und Browseransicht sind unabhängig; Aufträge überstehen einen Serverneustart.

| Route | Zweck |
| --- | --- |
| `GET /api/transfers`, `GET /api/transfers/<id>` | Liste (eigene; Administrator alle) und Fortschritt je Gerät (`results[]`: Zustand, Bytes, Größe, SHA-256, Prüfstatus, Fehlercode) |
| `POST /api/transfers/<id>/cancel` | wartend sofort; laufend `cancelling`, kooperativ an Teilauftragsgrenzen (nie mitten in einer atomaren Umbenennung) |
| `POST /api/transfers/<id>/retry` | **neuer** Auftrag (`retry_of`) nur mit offenen/fehlgeschlagenen Teilaufträgen, nur manuell (nicht für Prüfungsabschlüsse: dort `/api/exams/<id>/closure/recollect`) |

Zustände: wartend (`queued`), in Bearbeitung (`running`/`cancelling`), erfolgreich (`done`), teilweise erfolgreich (`partial`), fehlgeschlagen (`failed`), abgebrochen (`cancelled`), abgelaufen (`expired`, 30 min in der Warteschlange) und unbekannter Ausführungszustand (`unknown`). **Nach einem Neustart wird `running` zu `unknown` und nie automatisch wiederholt.** Eine Prüfsummenabweichung (`mismatch`) ist nie Erfolg.

## Plätze und Vorrang
Vier gleichzeitige Plätze (konfigurierbar `lanes`); normale Aufträge (Verteilen, Einsammeln, ZIP) belegen höchstens **zwei** (`lanes − lanes_exam_reserved − 1`, Minimum 1), ein dritter normaler Platz bleibt kurzen synchronen Aufrufen wie dem Upload-Abschnitt (C17-003: sonst belegen minutenlange Verteilungen alle normalen Plätze und Abschnitte laufen in 429), einer ist für Prüfungsabschlüsse reserviert (`lanes_exam_reserved`, Minimum 1). Prioritäten: P0 Prüfungsabschluss, P1 manuelles Einsammeln, P2 Verteilen, P3 ZIP/Export. Wartet ein Abschluss, startet kein neuer normaler Auftrag; laufende werden nicht abgebrochen. Ein Abschluss wartet höchstens 120 s (dann „kein Übertragungsplatz“; die Sperre ist zu diesem Zeitpunkt längst erfolgt). Nachricht, Sperre, Livebild und Fernsteuerung belegen nie einen Übertragungsplatz. Ein Upload-Abschnitt wartet bis zu 8 s auf einen Platz (Lasttest 0.17.0: sonst verhungern Uploads). Begrenzte Warteschlange gesamt und je Benutzer (429 mit `Retry-After`).

## Upload in Stücken
`POST /api/uploads {filename, size, sha256, purpose?}` → Sitzung (`id`, `chunk` 8 MiB, `received`, `resumed`). `PUT /api/uploads/<id>` mit `Content-Range: bytes a-b/total` hängt nur am bestätigten Offset an (sonst 409 mit `received`; läuft für die Sitzung noch ein Abschnitt, 429 `upload_busy`, später wiederholen), schreibt mit `pwrite`+`fsync`, ohne die Datei im Speicher zu halten. `HEAD/GET /api/uploads/<id>` liefert den Offset (`X-Upload-Offset`). Nach dem letzten Abschnitt prüft der Server Größe und SHA-256 der ganzen Datei; erst dann wird die Datei atomar (`rename`) übernommen und ist sichtbar (`state: consumed`, `file_id`). Unvollständige Dateien sind nie verfügbar. Eine erneut ausgewählte Datei wird über Name, Größe und SHA-256 derselben Sitzung zugeordnet (`resumed: true`). Verwaiste Sitzungen verfallen nach 24 h; aktive werden nie gelöscht. Höchstens 3 offene Sitzungen je Benutzer (429), Datei höchstens 100 MiB (413). Der Ein-Anfrage-Upload `POST /api/files/upload` bleibt kompatibel (optional `X-Content-SHA256`).

Nginx: nur die Route `^/api/uploads(/<32 hex>)?$` hat `proxy_request_buffering off` und `client_max_body_size 9m` (`deployment/server/nginx-uploads.sh`: idempotent, Sicherung, `nginx -t`, Rollback; Teil der ausgelieferten `nginx/schullinux.conf`). Der WSGI-Server braucht `Content-Length` (kein Chunked-Encoding). Nicht mit echtem Nginx getestet: Pufferung und Zeitgrenzen sind Praxisabnahme-Punkte.

## Speicher
Gemeinsame transaktionssichere Reservierung (`storage.reserve`, `BEGIN IMMEDIATE`): freier Platz − Summe aller offenen Reservierungen (Uploads, Aufträge, Abschlüsse) − Bedarf ≥ Mindestreserve (10 % des Dateisystems, mindestens 2 GiB), sonst **HTTP 507** mit verständlicher Meldung. Freigabe im selben Schritt wie der Endzustand; Abgleich beim Start, alle 5 Minuten und nach Fehlern. Ungesicherte Prüfungsabgaben werden nie zur Platzfreigabe gelöscht. Einstellungen und Quoten: `GET /api/storage`, `PUT /api/storage/settings` (Administrator).

## Integrität
Größe und SHA-256: Browser berechnet vor dem Upload; Server prüft nach dem Upload und vor der Verteilung; Verteilung per `.part`+`rename`, Rücklesen im Chroot (Ergebnis „unverifiziert“, wenn das Gerät die Datei schon abgeholt hat); Einsammeln und Prüfungsabgaben über das Manifest (siehe API_VERTRAG_PRUEFUNGSABSCHLUSS.md). **Bekannte Lücke:** beim manuellen Einsammeln (außerhalb eines Prüfungsabschlusses) gibt es keine unabhängige Prüfsumme je Datei, weil sftp keine liefert; Größe/Hash im Teilauftrag stammen vom Server. Die Verteilung aus der Materialbibliothek prüft Größe und SHA-256 vor dem Senden erneut.

## Sicherheitsgrenzen (unverändert)
Keine Symlinks/Hardlinks, Namen über `safe_filename`/`submission_name` (NFC/NFD-Dubletten), `.part`+`rename`, bearbeitete Schülerdateien werden nie überschrieben (neue Fassung als „Name (neu von Lehrkraft).ext“), Reste abgebrochener Übertragungen (`.part-*` im Austauschordner) entfernt der Abgleich am Gerät nach einer Stunde ohne Schreibzugriff, SFTP-Chroot und Profilreset bleiben getrennte Grenzen.

## Adressen der Geräte (C17-035)

Einsammeln und Verteilen (SFTP, Dateisynchronisation) erreichen ein Gerät über die **registrierte Adresse**. Live-Aktionen (Nachricht, Sperre, Prüfungshinweis) laufen dagegen über den Agentenkanal, den das Gerät selbst aufbaut, und folgen einer neuen Adresse sofort. Ändert ein Schulgerät seine Adresse (anderes WLAN, neue DHCP-Zuteilung), schlagen Einsammeln und Verteilen mit der alten Adresse fehl, während Live-Aktionen weiter funktionieren.

Anforderung: Schulgeräte erhalten eine **feste Adresse** (DHCP-Reservierung oder statische Adresse) oder einen **stabilen Hostnamen**, der im Schulnetz auflöst. Nach einer unvermeidlichen Adressänderung das Gerät neu registrieren oder die Adresse im Gerätedatensatz anpassen. Fehlgeschlagene Übertragungen werden in der Auftragsliste als Fehler gemeldet, nie als Erfolg.
