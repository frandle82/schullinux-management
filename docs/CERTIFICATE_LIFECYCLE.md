# Lebenszyklus der Client-Zertifikate (0.17.0)

Stand: Entwicklungsstand 0.17.0 (nicht praktisch abgenommen; Abnahme durch Codex). Vertrag: [KONZEPT_0.17.0_ADVANCED_FILE_MANAGEMENT.md](KONZEPT_0.17.0_ADVANCED_FILE_MANAGEMENT.md) Abschnitt 8.5. Code: `certlife.py` (Server), `client/schullinux-agent` (Agent 0.9.0).

## Grundsätze
- Client-Zertifikate (EC P-256, 825 Tage) werden **zentral** über `certlife.authenticate` geprüft. Alle Pfade (Thread-Server, Async-Server, Kanal, Onboarding) nutzen denselben Helfer; ein Test verhindert direkte SQL-Abfragen auf `certificate_fingerprint` außerhalb von `certlife.py`.
- Private Schlüssel entstehen ausschließlich auf dem Client (`client.key.new`, Modus 0600, fsync) und verlassen ihn nie. Der Server sieht nur die Signieranfrage (CSR).
- Geräte-ID und Raumzuordnung bleiben bei Erneuerung und Wiederanmeldung unverändert.
- Ein widerrufenes, deaktiviertes, abgelaufenes oder abgelöstes (`retiring`) Zertifikat erhält durch keinen Erneuerungsvorgang wieder Zugriff.

## Zustände (`agent_certs`)
`pending` → `active` (nur durch Bestätigung mit dem neuen Schlüssel), `active` → `retiring` (Nachfolger bestätigt, 7 Tage Übergang), `retiring`/`active`/`pending` → `revoked`. Ein `pending` ohne Bestätigung wird nach 24 h widerrufen. „Abgelaufen“ ist kein Zustand, sondern `not_after < jetzt`. `not_after` hat die Quelle `signed`, `peer` (aus dem TLS-Handschlag) oder `estimated` (Bestand aus 0.16.0: `enrolled_at + 825 Tage`, wird beim ersten Handschlag durch `peer` ersetzt).

## Zweiphasiger Wechsel
1. Agent 0.9.0 prüft `notAfter`. Unter 60 Tagen Restlaufzeit (mit persistierter Zufallsverzögerung 0–12 h) erzeugt er lokal einen neuen Schlüssel und sendet `POST /v1/renew` (mTLS mit dem aktiven Paar, Body `{protocol, csr}`).
2. Server (`certlife.begin_renewal`): nur für `active`, aktivierte Geräte mit gültigem Zertifikat und ≤ 60 Tagen Restlaufzeit; höchstens ein Antrag je 24 h (zweite Signierung nur beim Ersetzen mit anderem Schlüssel); derselbe öffentliche Schlüssel liefert idempotent dasselbe `pending`-Zertifikat. Antworten: 200 `{renewal_id, certificate, ca, not_after}`, 409 `not_due`, 429, 403.
3. Agent legt `client.crt.new` ab, öffnet eine **neue TLS-Verbindung mit dem neuen Paar** (Gegenbeweis des Schlüsselbesitzes) und sendet `POST /v1/renew/confirm {renewal_id, previous_fingerprint}`.
4. Server (eine `BEGIN IMMEDIATE`-Transaktion): `pending` → `active`, bisher aktiv → `retiring`, `agents.certificate_fingerprint` auf den neuen Wert; danach wird der Kanal des alten Zertifikats geschlossen (WebSocket-Code 4409). Wiederholte Bestätigung ist idempotent (200).
5. Agent tauscht das Paar atomar (zuerst Schlüssel, dann Zertifikat, jeweils mit fsync). Nach Absturz an beliebiger Stelle stellt `load_pair()` einen konsistenten Zustand her; ein vorhandenes `.new` wird beim Start zuerst bestätigt (200 → tauschen, 403/404 → verwerfen, altes Paar bleibt).

Ältere Server antworten 404: der Agent pausiert still 24 h. Agent 0.8.0 hat keine Erneuerung und bleibt bis zum Ablauf voll funktionsfähig; die Geräteverwaltung zeigt „Erneuerung erfordert Agent 0.9.0“ und warnt ab 60 Tagen.

## Abgelaufene Zertifikate, Ferien
OpenSSL lehnt abgelaufene Zertifikate schon im Handschlag ab; der Helfer prüft zusätzlich. **Selbsterneuerung ist ausgeschlossen.** Ein Gerät, das das 60-Tage-Fenster offline verbracht hat, wird durch einen administrativ erzeugten, 15 Minuten gültigen, einmal verwendbaren Registrierungscode neu angemeldet. Der Code ist an die vorhandene Geräte-ID gebunden; `enroll` widerruft in derselben Transaktion alle Zertifikate des Geräts (auch `pending`/`retiring`) und benachrichtigt den Kanal. Raum und ID bleiben erhalten; eine fremde Identität kann nicht übernommen werden.

## Widerruf
`certlife.revoke_all` setzt **alle** Zertifikate des Geräts auf `revoked`; danach `notify` → offene Kanäle schließen mit 4403, erneutes Verbinden liefert 403. `forget` (Gerät löschen) entfernt die Zeilen. Offene Aufträge werden wie bisher abgebrochen.

## Anzeige und Betrieb
`GET /api/agents` liefert je Gerät `certificate {state, not_after, last_renewal, error, warn}` (ok, bald, abgelaufen, ausstehend, nicht unterstützt); `/api/system` enthält `zertifikate` mit Summen. Ein Sicherheitsprotokoll-Eintrag entsteht bei Antrag, Bestätigung, Verwerfen und Widerruf. Der Agent meldet im Heartbeat `cert {not_after, days_left, state}` (nie Schlüsselmaterial) und die Fähigkeit `cert-renew/1`.

## Rollback auf 0.16.0
0.16.0 ignoriert `agent_certs` und nutzt `agents`. Bestätigte Zertifikate funktionieren weiter (Invariante: `agents.certificate_fingerprint` = aktives Zertifikat); ein nur `pending`es Zertifikat erhält 403, der Agent fällt auf das alte Paar zurück. Bei erneutem Upgrade gilt das in `agents` stehende Zertifikat; abweichende aktive Zeilen werden widerrufen.

## Offen für die Praxisabnahme
Erneuerung am echten Client mit verkürzter Gültigkeit, Abbruch an jedem Schritt (Netz, Absturz, Neustart Server/Client), Widerruf während `pending`, abgelaufenes Zertifikat mit Registrierungscode, Agent 0.8.0 gegen Server 0.17.0, Agent 0.9.0 gegen Server 0.16.0.
