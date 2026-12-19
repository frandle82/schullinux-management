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

CA und Serverzertifikat liegen in `agent-pki/` im Datenverzeichnis (nur Dienstbenutzer, in der Update-Sicherung enthalten). CA 10 Jahre, Zertifikate 825 Tage. Das Serverzertifikat erneuert sich beim Dienststart; **Client-Zertifikate erneuern sich noch nicht** (Neuregistrierung nötig; Prüfung und Entwurf: SICHERHEITSPRUEFUNG_0.16.0.md). Wer den Dienstbenutzer übernimmt, kann Agent-Zertifikate ausstellen.

## Stand der Phasen
Umgesetzt: Registrierung, Lebenszeichen, Internetsperre (0.7.0), Live-Ansicht `/api/live-sessions` (0.9.0), bewegte Vorschauen (0.10.0), Fernsteuerung über den Sitzungs-Agenten (0.11.0). Seit 0.12.0: Bildschirmsperre, Eingabesperre, Nachricht, Programmstart, Webseite, Benutzer, Abmelden, Neustart und Herunterfahren über den Agenten mit gemeinsamer Auftragsverwaltung; Vertrag in [AGENT_JOBS.md](AGENT_JOBS.md). Veyon wird nie automatisch deinstalliert.

## Ergänzung 0.10.0
Der Auftrag `live-start` trägt `mode` (`ansehen` oder `vorschau`). Die Fähigkeit `preview` meldet ein Agent erst, wenn sein Sitzungs-Agent sie beim Abgleich bestätigt. Einzelheiten: LIVE_VIEW.md, „Vertrag Kartenströme“.

## Ergänzung 0.11.0
`live-start` kennt zusätzlich `mode` `steuern`. Die Fähigkeit `control` meldet ein Agent nur mit `/etc/schullinux-remote-control` und Bestätigung des Sitzungs-Agenten. Einzelheiten: REMOTE_CONTROL.md.

## Ergänzung 0.13.0
Heartbeat-Meldung zusätzlich `update` ({job, state, version, error, code}); Befehle `agent-update` ({id, version, manifest_sha256, server_version}) und `agent-restore` ({id}). Fähigkeiten `agent-update`, `agent-restore` (Helfer, Updater, Vertrauensschlüssel vorhanden) und `screenshot` (Sitzungs-Agent bestätigt). Download: `GET /v1/update/VERSION/{manifest.json|manifest.sig|package.tar.gz}` (nur Gerät mit zugestelltem Auftrag), Bild: `POST /v1/screenshot/AUFTRAG` (nur für den offenen Bildauftrag des Geräts, höchstens 2 MB, JPEG oder PNG mit Dateikopfprüfung). Registrierung: Feld `code` (neben `token`), `hostname`, `ssh_host_keys`; HTTP 429 mit `Retry-After` bei gehäuften Fehlversuchen. Einzelheiten: AGENT_UPDATE.md, CLIENT_REGISTRATION.md.

## Ergänzung 0.15.1 (Zustellung bei Verbindungswechsel)
- **Generationszähler je Gerät** (`agent_server.new_generation`): Jede geprüfte Meldung erhält eine höhere Nummer. Nur die jüngste offene Meldung eines Geräts darf Aufträge zustellen; eine ältere (WLAN-Wechsel, Neustart des Agenten, doppelte Abfrage) endet sofort mit `{"commands": [], "superseded": true}`. Vorher konnte eine tote ältere Verbindung den Auftrag übernehmen, der dann `unknown` wurde. Der Zähler liegt nur im Speicher und ist nie Teil der Client-Meldung (ein mitgesendetes `_generation` wird verworfen).
- **Zurücklegen:** Stellt der Server einen Auftrag zu und ist die Verbindung vor dem Senden bereits geschlossen (Thread-Server: lesbarer Socket, async: EOF beobachtet), geht der Auftrag von `delivered` zurück auf `pending` (`requeue_undelivered`) und wird bei der nächsten Verbindung genau einmal zugestellt. Nach dem ersten gesendeten Byte gilt wie bisher: ohne Ergebnis wird der Auftrag `unknown`, nie wiederholt.
- **Registrierung:** Fehlversuche zählen zusätzlich je Adresse (10 in 5 Minuten, dann 5 Minuten Sperre nur für diese Adresse). Die Adresse kommt aus `X-Real-IP`, aber nur bei Verbindungen von Nginx (Loopback); die mitgelieferte `nginx/schullinux.conf` setzt den Header (bei bestehenden Installationen von Hand ergänzen, sonst gilt nur die Begrenzung für alle). Höchstens zwei Signierprozesse gleichzeitig; Fehlversuche erscheinen höchstens einmal je Sekunde im Sicherheitsprotokoll.
- **Asynchroner Server:** getrennte Pools für Abfragen (8), Schreibvorgänge (4) und Dateien (2); eine Sperre auf einem Schreibvorgang hält Abfragen anderer Geräte nicht mehr auf.

## Ergänzung 0.16.0 (persistenter Kanal)
**Wirkung:** Ein Agent hält eine einzige mTLS-Verbindung (WebSocket, RFC 6455) zum Server, statt alle 25 s eine neue TLS-Verbindung aufzubauen. Aufträge werden ungefragt zugestellt (Push); der 5-Sekunden-Rückfragetakt der Langabfrage entfällt. Nur im asynchronen Server (`"engine": "async"`); `"channel": false` in `agent.json` schaltet ihn ab. Messung: LASTTEST_0.16.0.md.

**Verbindung:** `GET /v2/channel` mit `Upgrade: websocket` auf Port 8444, TLS 1.3 und Client-Zertifikat Pflicht. Antworten: 101 (Kanal), 403 (Zertifikat nicht zugelassen), 400 (ungültiger Upgrade), sonst 404 (älterer Server, Thread-Engine, `channel: false`). Identität ist das Zertifikat (Fingerabdruck → Gerät); je Verbindung eine zufällige Kennung `conn`. Je Gerät höchstens ein Kanal: ein neuer löst den alten ab (Close 4409).

**Nachrichten** (Textframes, JSON, höchstens 32 KiB; keine Fragmentierung, keine Erweiterungen, Clientframes maskiert):
| Richtung | Nachricht | Bedeutung |
| --- | --- | --- |
| Server → Client | `{"t":"hello","conn","interval":30,"idle":90}` | Kanal offen |
| Client → Server | `{"t":"beat","seq":N,"body":{…}}` | wie `POST /v1/heartbeat` (ohne `wait`); mindestens alle 25 s |
| Server → Client | `{"t":"answer","re":N,"status":200,"body":{…}}` | Antwort auf `beat` N; `body` wie die HTTP-Antwort |
| Server → Client | `{"t":"answer","status":200,"body":{…}}` (ohne `re`) | ungefragte Zustellung (Push) eines Auftrags oder einer Live-Änderung |
| Client → Server | `{"t":"ack","ids":[…]}` | Empfangsbestätigung vor der Ausführung (setzt `agent_jobs.ack_at`, nur für eigene zugestellte Aufträge, einmal) |
Close-Codes: 1000 still (90 s ohne Nachricht), 1002/1009 Protokollverstoß/zu groß, 4403 Zertifikat gesperrt oder ersetzt, 4409 abgelöst, 4429 mehr als 20 Meldungen in 10 s.

**Zustellsicherheit:** Aufträge laufen unverändert über `heartbeat_poll`/`deliver_job` (jede ID höchstens einmal, nie wiederholt). Vor dem Senden prüft der Server, ob der Kanal noch offen ist; sonst geht der Auftrag zurück auf `pending`. Der Agent bestätigt den Empfang (`ack`) und merkt sich behandelte Auftrags-IDs dauerhaft (`seen.json`, 256 Einträge), damit auch ein Absturz oder die Wiederherstellung einer Serversicherung nicht zu einer zweiten Ausführung führt. Fehlt das Ergebnis, bleibt der Auftrag sichtbar `unknown`; mit `ack_at` lässt sich unterscheiden, ob der Agent ihn erhalten hatte.

**Widerruf:** `POST /api/agents/revoke` weckt alle Kanäle; der Server prüft das Zertifikat und schließt mit 4403 binnen Sekunden. Ein neuer Verbindungsversuch erhält 403.

**Migration und Kompatibilität:** Agenten bis 0.7.2 melden weiter per Langabfrage (HTTP/1.0) und laufen unverändert. Agent 0.8.0 versucht zuerst den Kanal; antwortet der Server mit 400/404/405/501, bleibt er bei der Langabfrage und fragt erst nach zehn Minuten erneut. Läuft gleichzeitig eine Langabfrage derselben Identität, weicht der Kanal (4409), damit nie zwei Verbindungen Aufträge zustellen. Update und Rollback des Agent-Pakets bleiben der zentrale Mechanismus (AGENT_UPDATE.md); `SCHULLINUX_NO_CHANNEL=1` in der Umgebung des Agenten erzwingt die Langabfrage.

**Grenzen:** Zeitgesteuerte Änderungen (geplante Agent-Updates `not_before`, Ablauf von Live-Sitzungen) erreichen den Agenten im Kanalbetrieb mit der nächsten Meldung, also nach höchstens 25 s (Langabfrage: 5 s). Die Zustellung nach `systemctl restart schullinux` verlangt eine Wiederverbindung des Agenten (Wartezeit bis 5 s, danach wachsend bis 300 s).

**HTTP-Keep-Alive (nur Messvariante):** `"keepalive": true` in `agent.json` erlaubt HTTP/1.1-Meldungen auf einer offenen Verbindung; ausschließlich für den Vergleich in `tools/loadtest_tls.py --transport`, nicht empfohlen und vom Agenten nicht verwendet.

## 0.17.0: Agent 0.9.0 (Zertifikatserneuerung, Abschluss-ID, Fähigkeiten)
- **Fähigkeiten mit Versionssuffix** (`[a-z][a-z0-9-]{0,39}(/[0-9]{1,2})?`): `cert-renew/1` (Agent erneuert sein Zertifikat), `exam-close/1` (Agent unterstützt die Abschluss-ID; nur gemeldet, wenn die installierte `schullinux-transfer-sync` sie kann). Ältere Server lehnen solche Fähigkeiten mit 400 ab; der neue Agent meldet dann einmal ohne sie und lässt sie 1 h weg.
- **Heartbeat-Zusatz:** `cert {not_after, days_left, state}` mit `state` = `ok`, `due`, `confirming`, `expired`, `clock`; nie Schlüsselmaterial.
- **Endpunkte (mTLS, beide Server):** `POST /v1/renew {protocol, csr}` → 200 `{renewal_id, certificate, ca, not_after}` | 403 | 409 `not_due` | 429; `POST /v1/renew/confirm {protocol, renewal_id, previous_fingerprint}` (nur mit dem neuen Paar) → 200 (idempotent) | 403. Ablauf: CERTIFICATE_LIFECYCLE.md.
- **Auftrag `abgabe-abschluss`** (Fähigkeit `exam-close/1`): Parameter `{closure}` = 32 Hexzeichen (Nonce, 128 Bit). Der Agent läuft nicht als root und reicht den Auftrag an den Root-Helfer (`client/schullinux-helper`, Aktion `abgabe-abschluss`): schreibt `/run/schullinux-transfer/closure` (root-eigenes Verzeichnis 0700, Datei 0600, `O_NOFOLLOW`, atomar), startet `schullinux-transfer-sync.service` (höchstens 85 s), liest `closure.result`. Ergebnis `data = {closure_ok, manifest_sha256, complete}`; Fehlercodes `unsupported`, `failed`, `busy`, `invalid`. Die Synchronisation schreibt `"closure": sha256(Nonce als ASCII)` ins Manifest (`version` bleibt 1). Der Server speichert `nonce_hash`, vergleicht Manifest-`closure` und `manifest_sha256` und wertet ohne Übereinstimmung nie als „ok“.
- **Zustellverzug (P0, 0.16.0 Szenario 7):** Agent 0.9.0 meldet bei geänderten Sitzungsfähigkeiten sofort erneut (ratenbegrenzt), begrenzt die Pause in der Startphase auf ≤ 5 s (mit Jitter) und zieht `sync()` nicht vor; `seen.json` verhindert weiterhin Doppelausführung. Regressionstest: `tests/test_agent_client.py` (gefälschte Uhr, vorher 57 s bis zur vollständigen Fähigkeitsmeldung, nachher sofort).
