# Agent-Aufträge und Auftragsverwaltung (0.12.0)

Verbindlicher Vertrag zwischen Server (`agent_server.py`, `app.py`), Agent (`client/schullinux-agent`, Version 0.6.0), Sitzungs-Agent (`client/schullinux-session-agent`), Systemhelfer (`client/schullinux-helper`) und Dashboard (`static/`). Protokoll bleibt `1`: neue Felder sind optional, ein älterer Agent meldet die neuen Fähigkeiten nicht und bekommt deshalb nie neue Aufträge.

## Fähigkeiten (Heartbeat `capabilities`)
`screen-lock`, `input-lock`, `message`, `launch`, `open-url`, `user-info` (alle über den Sitzungs-Agenten, nur gemeldet, wenn dieser verbunden ist und sie bestätigt), `logout`, `reboot`, `shutdown` (über den Systemhelfer; nur gemeldet, wenn der Helfer-Socket besteht). Bestehend: `heartbeat`, `internet-lock`, `live`, `preview`, `control`.

## Aufträge (Server → Agent)
Antwort auf `POST /v1/heartbeat`, `commands[0]`: `{"id", "action", "params": {...}, "ttl": Sekunden}`. `ttl` ist die Restlaufzeit bei Zustellung (keine Uhrenabhängigkeit); der Agent führt einen Auftrag mit `ttl <= 0` nicht aus und merkt sich die letzten 256 Auftrags-IDs, um eine zweite Zustellung derselben ID zu ignorieren (Replay). Der Server stellt eine ID nie ein zweites Mal zu.

| `action` | `params` | Ausführung |
| --- | --- | --- |
| `screen-lock` | `{"text": str ≤500, "seconds": 10..14400}` | Sitzungs-Agent: Sperrfenster auf jedem Monitor |
| `screen-unlock` | `{}` | Sitzungs-Agent |
| `input-lock` | `{"seconds": 10..3600}` | Sitzungs-Agent: Maus und Tastatur sperren, Bild bleibt sichtbar |
| `input-unlock` | `{}` | Sitzungs-Agent |
| `message` | `{"text": str ≤1000, "sender": str ≤80, "confirm": bool}` | Sitzungs-Agent: Fenster, nur Text (keine Markup-/HTML-Auswertung) |
| `launch` | `{"app": "<Programm-ID>"}` (`[a-z0-9][a-z0-9-]{0,39}`) | Sitzungs-Agent: fest hinterlegte Programmliste des Clients, als Schülerkonto |
| `open-url` | `{"url": str ≤2000}` | Sitzungs-Agent: Standardbrowser, nur `http:`/`https:` |
| `user-info` | `{}` | Agent: liefert aktuelle Sitzungsdaten in `data` |
| `logout` | `{}` | Helfer: Sitzung des Schülerkontos beenden |
| `reboot` | `{}` | Helfer |
| `shutdown` | `{}` | Helfer |

Der Agent prüft jede Aktion und jeden Parameter erneut (Typ, Länge, Zeichenmenge, URL-Schema, Programm-ID gegen die lokale Liste); der Server ist keine Vertrauensgrenze für den Client. Unbekannte Aktionen: `{"ok": false, "code": "unsupported", "executed": false}`.

## Rückmeldung (Agent → Server)
`result` im nächsten Heartbeat: `{"id", "ok": bool, "error": str ≤300, "code": str ≤40 (optional), "executed": bool (optional), "running": bool (optional), "data": {≤1 KB, optional}}`.
- `executed: false` heißt eindeutig „nichts ausgeführt“ (Voraussetzung für jeden Fallback, siehe unten). Fehlt das Feld bei `ok: false`, gilt „möglicherweise ausgeführt“.
- `running: true` bei `ok: true`: angenommen, wird fortgesetzt (Nachricht mit Bestätigung: angezeigt, wartet auf Klick).
- Codes: `unsupported`, `invalid`, `expired`, `no-session`, `not-available` (Programm fehlt), `busy` (z. B. Eingabesperre gegen Fernsteuerung), `failed`.

Weitere optionale Felder der Meldung:
- `report`: `{"user": str|null ≤32 (`[A-Za-z0-9_.-]`), "graphical": bool, "hostname": str ≤63, "screen_lock": bool, "input_lock": bool, "apps": [Programm-IDs, ≤32]}`. Keine Passwörter, Eingaben oder sonstigen Daten.
- `events`: ≤8 Einträge `{"id": <Auftrag>, "event": "shown"|"acknowledged"}`. Der Sitzungs-Agent liefert sie im `sync`-Austausch (er sendet nie unaufgefordert).

## Sitzungs-Agent (lokaler Socket, nur Schülerkonto)
Neue `op`-Werte neben `start` und `sync`: `lock`, `unlock`, `input-lock`, `input-unlock`, `message`, `launch`, `open-url`. Antwort immer `{"ok", "error", "code", "executed", "data"}`. `sync` liefert zusätzlich `{"report": {...}, "events": [...]}`.
- **Sperrfenster** (`lock`): ein randloses, immer oben liegendes Fenster je Monitor, Text der Lehrkraft (nur Text), Hinweis „Unterrichtssperre“, keine Verwaltungsinformationen.
- **Eingabesperre** (`input-lock`): X11-Eingabe-Grab durch den Sitzungs-Agenten (Tastatur und Zeigergerät); der X-Server hebt ihn beim Prozessende von selbst auf, es gibt keine dauerhafte Blockade nach Absturz. Abgelehnt mit `busy`, solange eine Fernsteuerung läuft; die Fernsteuerung wird umgekehrt bei aktiver Eingabesperre mit `busy` abgelehnt.
- **Höchstdauer**: jede Sperre endet spätestens nach `seconds` (Agent kürzt auf 14400 s bzw. 3600 s). **Notfallfreigabe**: legt root `/run/schullinux-unlock` an (`client/schullinux-unlock`), gibt der Sitzungs-Agent alle Sperren frei und meldet das im `report`. Ein Neustart des Sitzungs-Agenten (Absturz, Abmeldung) hebt alle Sperren auf.
- **Programme**: Liste fest im Agenten (`firefox`, `libreoffice-writer`, `libreoffice-calc`, `libreoffice-impress`, `thunar`, `geany`), ergänzbar nur durch die root-eigene Datei `/etc/schullinux-apps.json` (`{"id": ["/pfad/programm", "arg"...]}`). Start ohne Shell, ohne vom Browser stammende Argumente, mit `DISPLAY` des Schülers. Verfügbarkeit: Programm per `shutil.which` auffindbar, sonst `not-available`. „Gestartet“ heißt: Prozess wurde erzeugt.
- **URLs**: `urllib.parse`, Schema `http`/`https`, Host vorhanden, keine Steuerzeichen, ≤2000 Zeichen; Start über `xdg-open` ohne Shell. „Browser gestartet“ ist nicht „Seite geladen“.

## Auftragsverwaltung (Server)
Tabelle `agent_jobs`: `id` (hex, 32 Zeichen), `batch_id`, `device_id`, `action`, `params` (JSON), `requested_by`, `created_at`, `expires_at`, `status`, `result` (JSON), `error_code`, `error`, `delivered_at`, `finished_at`, `ack_at`.

| Status | Bedeutung und Übergang |
| --- | --- |
| `pending` | angelegt, wartet auf den nächsten Heartbeat des Agenten |
| `delivered` | an den Agenten übergeben (nie ein zweites Mal); ohne Ergebnis nach `DELIVER_TIMEOUT` (90 s) → `unknown` |
| `running` | Agent meldete `running: true`; Nachricht mit Bestätigung bis zum Klick, spätestens 10 min, dann `unknown` |
| `success` | Agent meldete `ok: true` (ohne `running`) |
| `failed` | Agent meldete `ok: false` |
| `expired` | `pending` über `expires_at` (Standard 120 s): wird nie mehr zugestellt |
| `cancelled` | durch die Lehrkraft oder durch eine neuere Absicht derselben Klasse verworfen (nur aus `pending`) |
| `unknown` | zugestellt, aber Ergebnis nicht eindeutig; **niemals automatisch wiederholt** |

Regeln:
- Je Gerät höchstens 5 nicht abgeschlossene Aufträge, insgesamt höchstens 2000; mehr: Gerät antwortet mit `limit`-Fehler im Ergebnis. Ein Heartbeat liefert höchstens einen Auftrag (Live-Aufträge haben Vorrang, dann Internetsperre, dann die älteste `pending`-Aufgabe).
- Klassen: `screen` (`screen-lock`/`screen-unlock`), `input` (`input-lock`/`input-unlock`), `power` (`logout`/`reboot`/`shutdown`). Ein neuer Auftrag der Klasse `screen` oder `input` setzt ältere `pending`-Aufträge derselben Klasse auf `cancelled` (Entsperren überholt Sperren). Ein nicht abgeschlossener `power`-Auftrag verweigert jeden weiteren `power`-Auftrag desselben Geräts (Schutz vor Mehrfachauslösung).
- Eingabesperre wird verweigert, solange eine Fernsteuerung des Geräts läuft.
- Aufträge enden bei Löschung/Deaktivierung des Geräts und Sperrung des Zertifikats (`cancelled` bzw. nicht zugestellt). Nach einem Neustart des Servers bleibt der Zustand in SQLite; `delivered` ohne Ergebnis wird `unknown`.
- Rechte: angemeldet; `reboot`/`shutdown` nur Administratoren, `logout`, `reboot`, `shutdown` brauchen `"confirm": true`. Leistungsaktionen gegen Geräte eines laufenden Prüfungslaufs werden verweigert, außer `"force_exam": true` (nur Administrator). Höchstens 100 Geräte je Anfrage, höchstens 30 auftragserzeugende Anfragen je Benutzer und Minute.
- Beobachtung: nach `success` von `reboot`/`shutdown` zeigt die Abfrage `completion` (`offline`, `wieder erreichbar`, `abgeschaltet`) anhand des Agent-Lebenszeichens; `reboot` gilt als abgeschlossen, wenn nach dem Ausfall wieder ein Lebenszeichen kommt, nach 10 min ohne beides `unknown`.

## Betriebsart und Rückfall
Einstellung `control_mode` (Tabelle `settings`, nur Administrator ändert): `agent-first` (Standard), `agent-only`, `legacy`.
1. `legacy`: wie bisher nur Veyon.
2. `agent-first`/`agent-only`: Der Server prüft **vor** dem Anlegen eines Auftrags, ob der Agent verbunden ist und die Fähigkeit meldet. Ja → Auftrag. Nein → bei `agent-first` über Veyon (der Agent hat den Auftrag nie gesehen, also keine Doppelausführung), bei `agent-only` Fehler `agent-unsupported`.
3. Nach dem Anlegen eines Agent-Auftrags gibt es **keinen automatischen Fallback**, auch nicht bei `failed` mit `executed: false`. Die Lehrkraft kann den Auftrag danach ausdrücklich über Veyon wiederholen (eigener, neuer Aufruf mit `"via": "veyon"`, nur erlaubt, wenn der Auftrag `failed` mit `executed: false`, `expired` oder `cancelled` ist).
Veyon wird weder deinstalliert noch umkonfiguriert.

## Programmkatalog
Tabelle `app_catalog(id, name, enabled)`, vorbelegt mit den sechs Programmen oben. Lehrkräfte sehen und starten nur aktivierte Einträge (`GET /api/app-catalog`), Administratoren ändern (`PUT /api/app-catalog`). `launch` akzeptiert nur Katalog-IDs; der Client hat das Zielprogramm lokal festgelegt. Der Veyon-Rückfall `programm` bleibt für Legacy erhalten.

## Internetsperre und Webseiten
`open-url` wird für Geräte mit aktiver Internetsperre verweigert, außer die Domain steht in der Freigabeliste (serverseitige Prüfung vor dem Anlegen); der Client kann das nicht beurteilen.

## Verwaltungs-API (Zusammenfassung)
| Endpunkt | Wer | Zweck |
| --- | --- | --- |
| `POST /api/action` | angemeldet, CSRF | wie bisher; Antwort ergänzt um `batch` und je Gerät `via` (`agent`/`veyon`), `job`, `status` |
| `GET /api/jobs?batch=ID` | Auftraggeber, Administrator alle | Aufträge mit Status, `summary` je Status, `done` |
| `POST /api/jobs/<id>/cancel` | Auftraggeber/Administrator, CSRF | nur `pending` |
| `GET/PUT /api/control-mode` | angemeldet / Administrator | Betriebsart |
| `GET/PUT /api/app-catalog` | angemeldet / Administrator | Programmkatalog |
| `GET /api/agents` | angemeldet | zusätzlich `report` je Gerät |

Browseranfragen blockieren nie auf Agent-Ergebnisse: `POST /api/action` antwortet sofort, das Dashboard fragt `GET /api/jobs` im Abstand von 1,5 s bis alle Aufträge abgeschlossen sind oder 60 s vergangen sind.
