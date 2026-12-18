# SchulLinux-Agent: Protokoll 1 und Migrationsplan

Stand Phase 2: Registrierung, Lebenszeichen, Sperren eines Zertifikats, Internetsperre. Veyon bleibt für alle übrigen Aktionen zuständig.

## Aktivierung (Server)

Ohne `/etc/schullinux/agent.json` ist alles abgeschaltet.

```json
{"enabled": true, "bind": "0.0.0.0", "port": 8444, "server_names": ["10.1.1.26"]}
```

Änderungen an `agent.json` gelten erst nach `systemctl restart schullinux`. Der Empfang erlaubt standardmäßig 256 Verbindungen (`max_connections`, 8–4000) und höchstens 4 je Adresse (`per_address`, 1–1000), jeweils 15 Sekunden bis zur geprüften Meldung. Ab 0.15.0 wählt `"engine": "async"` den asynchronen Server (`agent_async.py`, Python 3.11 oder neuer; Standard `"threads"`); Protokoll, Pfade, Statuscodes und Zertifikate sind in beiden Engines gleich (docs/PERFORMANCE_OPTIMIZATION.md). Eine Meldung weckt die Auftragszustellung ereignisgesteuert; zeitgesteuerte Änderungen erfasst eine Abfrage alle 5 Sekunden. Jeder Agent hält fast ständig eine Verbindung offen: mehr als etwa 250 Geräte passen nicht, und hinter NAT (alle Clients mit derselben Adresse) kämen nur 4 durch. Last mit vielen Geräten ist nicht erprobt.

`server_names` sind die Adressen, unter denen Clients den Server erreichen (IP oder Name); die erste geht an neue Clients.

## Registrierung

1. Administrator: `POST /api/agents/tokens {"device_id": 7}` (Sitzung, CSRF). Token gilt 24 Stunden und einmal; gespeichert wird nur sein SHA-256. Ein neuer Token ersetzt den alten.
2. Client: erzeugt Schlüssel (EC P-256) und Antrag, vergleicht das Zertifikat auf Port 8443 bytegenau mit der übergebenen `tls.crt` und sendet erst dann `POST /api/agents/enroll {"token", "csr"}`.
3. Antwort: `{"device_id", "certificate", "ca_certificate", "agent_url"}`. Vom Antrag zählt nur der öffentliche Schlüssel; zugeordnet wird allein über den Zertifikat-Fingerabdruck.

Geht die Antwort auf `enroll` verloren, ist der Token verbraucht und bei einer Neuregistrierung das alte Zertifikat bereits ersetzt: neuen Token erzeugen und erneut registrieren.

## Meldung und Aufträge (mTLS, TLS 1.3, Port 8444)

`POST /v1/heartbeat`

```json
{"protocol": 1, "version": "0.2.0", "capabilities": ["heartbeat", "internet-lock"],
 "internet": {"blocked": false, "filter_running": true}, "result": null, "wait": 25}
```

Antwort: `{"protocol": 1, "interval": 1, "commands": [{"id": "…", "action": "internet-lock", "domains": ["wikipedia.org"]}]}`. Der Server hält die Anfrage bis zu 25 Sekunden offen, solange kein Auftrag vorliegt. Die nächste Meldung trägt `"result": {"id", "ok", "error"}`. 403, wenn das Zertifikat gesperrt oder ersetzt ist. Ein Gerät gilt 90 Sekunden nach der letzten Meldung als verbunden.

Aufträge: nur `internet-lock` und `internet-unlock`. Je Gerät gibt es höchstens einen offenen; ein neuer ersetzt ihn. Nach 2 Minuten ohne Rückmeldung verfällt er, damit ein später eingeschaltetes Gerät nicht überraschend gesperrt wird. Der zuletzt ausgeführte Zustand bleibt auf dem Client bestehen, auch nach Neustart. Die Aufträge sind durch den mTLS-Kanal gesichert, nicht zusätzlich einzeln signiert.

## Internetsperre auf dem Client

Agent (ohne Sonderrechte) → `/run/schullinux-helper.sock` (nur `slmc-agent`) → `schullinux-helper` (root, feste Aktionen `internet-status`, `internet-lock`, `internet-unlock`) → das vorhandene `schullinux-internet`. Regeln und Domain-Freigaben sind dieselben wie über den Wartungskanal. Der Filter wird weiterhin mit `install-maintenance-client.sh … SCHULNETZ` eingerichtet; ohne ihn meldet der Agent die Fähigkeit nicht.

Der Server nimmt den Agenten, wenn er verbunden ist und `internet-lock` meldet, sonst den Wartungskanal.

## Verwaltungs-API

| Endpunkt | Wer | Zweck |
| --- | --- | --- |
| `GET /api/agents` | angemeldet | `enabled` und je Gerät `state` (`verbunden`, `getrennt`, `gesperrt`), Version, Fähigkeiten; Fingerabdruck nur für Administratoren |
| `POST /api/agents/tokens` | Administrator | Registrierungs-Token (Ergänzung zum ursprünglichen Vertrag) |
| `POST /api/agents/enroll` | Token | Zertifikat ausstellen |
| `POST /api/agents/revoke` | Administrator | Zertifikat sperren, offene Token verwerfen |
| `POST /api/internet-lock`, `/api/internet-unlock` | angemeldet | `{"device_ids": [...]}`, Ergebnis je Gerät; wartet bis zu 10 s |
| `GET /api/internet-lock/status` | angemeldet | zuletzt angeforderter und gemeldeter Zustand |
| `GET`/`PUT /api/device-selection` | angemeldet | gemeinsame Geräteauswahl je Konto, verfällt nach 8 Stunden |

## Zertifikate

CA und Serverzertifikat liegen in `agent-pki/` im Datenverzeichnis (nur Dienstbenutzer, in der Update-Sicherung enthalten). CA 10 Jahre, Zertifikate 825 Tage. Das Serverzertifikat erneuert sich beim Dienststart; **Client-Zertifikate erneuern sich noch nicht** (Neuregistrierung nötig). Wer den Dienstbenutzer übernimmt, kann Agent-Zertifikate ausstellen.

## Stand der Phasen
Umgesetzt: Registrierung, Lebenszeichen, Internetsperre (0.7.0), Live-Ansicht `/api/live-sessions` (0.9.0), bewegte Vorschauen (0.10.0), Fernsteuerung über den Sitzungs-Agenten (0.11.0). Seit 0.12.0: Bildschirmsperre, Eingabesperre, Nachricht, Programmstart, Webseite, Benutzer, Abmelden, Neustart und Herunterfahren über den Agenten mit gemeinsamer Auftragsverwaltung; Vertrag in [AGENT_JOBS.md](AGENT_JOBS.md). Veyon wird nie automatisch deinstalliert.

## Ergänzung 0.10.0
Der Auftrag `live-start` trägt `mode` (`ansehen` oder `vorschau`). Die Fähigkeit `preview` meldet ein Agent erst, wenn sein Sitzungs-Agent sie beim Abgleich bestätigt. Einzelheiten: LIVE_VIEW.md, „Vertrag Kartenströme“.

## Ergänzung 0.11.0
`live-start` kennt zusätzlich `mode` `steuern`. Die Fähigkeit `control` meldet ein Agent nur mit `/etc/schullinux-remote-control` und Bestätigung des Sitzungs-Agenten. Einzelheiten: REMOTE_CONTROL.md.

## Ergänzung 0.13.0
Heartbeat-Meldung zusätzlich `update` ({job, state, version, error, code}); Befehle `agent-update` ({id, version, manifest_sha256, server_version}) und `agent-restore` ({id}). Fähigkeiten `agent-update`, `agent-restore` (Helfer, Updater, Vertrauensschlüssel vorhanden) und `screenshot` (Sitzungs-Agent bestätigt). Download: `GET /v1/update/VERSION/{manifest.json|manifest.sig|package.tar.gz}` (nur Gerät mit zugestelltem Auftrag), Bild: `POST /v1/screenshot/AUFTRAG` (nur für den offenen Bildauftrag des Geräts, höchstens 2 MB, JPEG oder PNG mit Dateikopfprüfung). Registrierung: Feld `code` (neben `token`), `hostname`, `ssh_host_keys`; HTTP 429 mit `Retry-After` bei gehäuften Fehlversuchen. Einzelheiten: AGENT_UPDATE.md, CLIENT_REGISTRATION.md.
