# Sicherheitsprüfung 0.13.0

Unabhängige Quellprüfung durch einen getrennten Prüfagenten (security-reviewer, nur lesend, Stand HEAD `f9ba074`). Die Prüfung brach an der Rundenbegrenzung ab und wurde nach Aufforderung mit einem Bericht beendet: **nicht geprüft** wurden `tools/agentpkg.py`, `client/install-agent-client.sh` vollständig, die Fehlerbehandlung in `sign_client` und die Nginx-Konfiguration. Es wurde nichts ausgeführt (keine Penetrationstests auf echten Geräten). Das ist eine Quellprüfung, keine Zertifizierung.

**Ergebnis:** kein hoher Befund; kein belegter Weg vom Schülerkonto allein zu root. Vier mittlere, mehrere niedrige Befunde.

| Nr. | Befund | Schwere | Stand |
| --- | --- | --- | --- |
| M1 | Sicherungen nach Text sortiert (0.10.x < 0.9.x): falsche Sicherung wird zurückgespielt, falsche gelöscht | mittel | **behoben** (Zeitstempel zuerst), Test |
| M2 | „Wiederherstellen“ umging den Rückstufungsschutz und ließ sich wiederholen (bis 3 Versionen zurück) | mittel | **behoben**: nur ein Schritt, danach werden alle Sicherungen verworfen, Untergrenze sinkt nur auf den wiederhergestellten Stand; Test |
| M3 | Einrichtung (root) übernahm SSH-Schlüssel aus `enrollment.json`, die dem Agenten-Konto gehört | mittel | **gemindert**: strenge Prüfung des Schlüsselformats; bei `--migrate` werden nie Schlüssel oder Schalter daraus übernommen; Test. Restrisiko: direkt nach einer Erstregistrierung wird die Datei noch gelesen (kurzes Fenster, setzt kompromittiertes `slmc-agent` voraus) |
| M4 | Eine globale Registrierungssperre ermöglicht Störung ohne Anmeldung | mittel | **gemindert**: 60 Fehlversuche/10 min, Sperre 60 s; **offen**: Begrenzung je Adresse (Nginx reicht die Adresse nicht weiter; Nginx bleibt laut Auftrag unverändert) |
| N1 | root löscht unter einem vom Agenten kontrollierten Pfad (`update/<job>`) | niedrig | **behoben in 0.13.2**: Bereitstellungsordner und Auftragsordner müssen echte Verzeichnisse sein (`lstat`, `realpath`), sonst wird weder gelesen noch gelöscht |
| N2 | Vertrauensschlüsseländerungen gelten auch bei zurückgerolltem Update | niedrig | **behoben in 0.13.2**: Die Sicherung enthält die Vertrauensschlüssel, die Wiederherstellung stellt sie her (Sicherungen aus 0.7.0 kennen sie nicht und lassen sie unverändert) |
| N3 | Schlüsseltyp (P-256) wird nicht geprüft, jeder lesbare Schlüssel zählt | niedrig | **behoben in 0.13.2**: `key_id` verlangt EC P-256; mitgelieferte Vertrauensschlüssel werden vor jeder Installation geprüft |
| N4 | Widerrufene Schlüssel werden vom Server nicht abgelehnt (nur Clients) | niedrig | **behoben in 0.13.2**: Pakete mit einem von einem anderen geprüften Paket widerrufenen Schlüssel werden nicht eingetragen, bereits eingetragene auf `revoked` gesetzt und nicht freigebbar |
| N5 | Upload las den Inhalt vor der Berechtigungsprüfung | niedrig | **behoben** (erst Zertifikat und Auftrag prüfen, dann lesen) |
| N6 | Bildantwort ohne `nosniff` | niedrig | **behoben** (`nosniff`, `Content-Security-Policy: sandbox`) |
| N7 | Screenshots stammen vom Sitzungs-Agenten und können gefälscht sein (Prüfungsaufsicht) | niedrig | bewusst; dokumentiert |
| N8 | `known_hosts` wird beim Entfernen eines Geräts nicht bereinigt | niedrig | **behoben in 0.13.2**: Beim Löschen eines Geräts und bei jeder Registrierung werden dessen Einträge ersetzt statt gesammelt |

## Geprüft und unbedenklich (laut Prüfbericht)
Updater: Signatur vor Manifest, Kopie in root-eigenes Arbeitsverzeichnis (kein TOCTOU), nur reguläre Dateien aus fester Allowlist, `O_EXCL|O_NOFOLLOW`, Größen- und Hashprüfung, keine Links. Helfer: feste Schlüsselmenge, Auftrags-ID 32 Hex, feste Einheit, Socket nur für `slmc-agent`. Download-Endpunkte: Regex, Bindung an Gerät und Auftrag, kein Pfadsprung. Registrierungscode: `secrets`, nur Hash gespeichert, atomare Einlösung, kein Klartext in Audit oder Listen; Fingerabdruckprüfung vor dem Senden; `known_hosts`-Zeilen ohne Injektion. API: Administrator und CSRF auf allen neuen Schreibpfaden. Dashboard ohne `innerHTML`/`eval` (CSP unverändert). Keine privaten Schlüssel im Repository (`git ls-files`).

## Nachprüfung der zuvor nicht geprüften Dateien (0.13.2)
Zweite, unabhängige Quellprüfung (security-reviewer, nur lesend, Stand `ab3f111`) von `tools/agentpkg.py`, `client/install-agent-client.sh`, `sign_client`/`ensure_pki` und der Nginx-Konfiguration. Keine Ausführung, keine Probe an einem echten Gerät. **Nicht geprüft** wurden `client/schullinux-client-setup`, das Anmelden und Drosseln in `app.py`, `schullinux-agent enroll`, dpkg/apt und die CI.

| Nr. | Befund | Schwere | Stand |
| --- | --- | --- | --- |
| B1 | Ein Schlüsselwiderruf war mit dem Paketwerkzeug nicht möglich (`--revoke` fehlte) und ließ sich aufheben: Ein erneuter Lauf des Installers, des Einrichtungsprogramms oder eines älteren Pakets trug den Schlüssel wieder ein | mittel | **behoben in 0.13.2**: `agentpkg.py build --revoke KENNUNG`; der Updater führt `/etc/schullinux-update/revoked`, die weder `trusted_keys` noch der Installer noch ein Paket umgehen; der Bau bricht ab, solange der widerrufene Schlüssel in `deployment/trust/` liegt |
| B2 | Der Installer endete nach den ersten Dateiänderungen ohne Rollback, wenn Updater oder Vertrauensschlüssel fehlten (Root-Helfer in gemischter Version) | niedrig bis mittel | **behoben in 0.13.2**: Vorabprüfung vor der ersten Änderung |
| B3 | Die Erneuerung des Serverzertifikats überschrieb zuerst den Schlüssel; ein Fehler danach ließ Schlüssel und Zertifikat nicht mehr passen (Agentenport 8444 startete nach einem Neustart nicht) | niedrig | **behoben in 0.13.2**: neue Dateien erst nach vollständigem Erfolg ersetzen |
| B4 | `keygen` ließ den privaten Signaturschlüssel kurz für andere lesbar (umask, vorhandener offener Ordner) | niedrig | **behoben in 0.13.2**: Ordner `0700`, `umask 077` |

Als in Ordnung eingeschätzt: Zertifikatsausstellung (nur P-256, Erweiterungen nur aus der festen Vorlage, zufällige Seriennummer, Temp-Ordner im `0700`-Verzeichnis, Token wird bei Fehler freigegeben); Installer ohne Kopieren oder `chown -R` unter `slmc-agent`-Pfaden, Token über stdin; Paketbau mit festen Namen, Besitzern und Zeitstempeln; `.deb` ohne Maintainer-Skripte.

## Nginx und Begrenzung je Adresse (bewusst nicht geändert)
`nginx/schullinux.conf` setzt HSTS, `nosniff`, `X-Frame-Options DENY` und TLS 1.2/1.3, aber weder `limit_req`/`limit_conn` noch `X-Forwarded-For`/`X-Real-IP`; die Anwendung sieht deshalb nur `127.0.0.1`. Die Drosselung der Registrierung gilt daher global (60 Fehlversuche je 10 Minuten, dann 60 Sekunden Sperre) und kann von einem einzelnen Gerät im Schulnetz ausgelöst werden (Störung der Registrierung, kein Zugriff). Laut Auftrag bleibt die Nginx-Konfiguration auf bestehenden Servern unverändert (`scripts/update.sh` fasst sie nicht an). Wer sie ändern will, kann als **ungetesteten Vorschlag** ergänzen (vor dem Neuladen `nginx -t`):

```nginx
# im http-Kontext, z. B. /etc/nginx/conf.d/schullinux-limit.conf
limit_req_zone $binary_remote_addr zone=slmc_enroll:1m rate=6r/m;
# im server-Block von schullinux.conf, vor "location /"
location = /api/agents/enroll {
 limit_req zone=slmc_enroll burst=6 nodelay;
 limit_req_status 429;
 proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host; proxy_set_header X-Forwarded-Proto https;
}
```

## Offene Punkte vor einem Produktivbetrieb
Begrenzung je Adresse (Nginx, siehe oben), Prüfung am echten Client (Rechte der Verzeichnisse, systemd-Härtung) und die in der Nachprüfung nicht abgedeckten Bereiche. Das Einrichtungsprogramm prüft das heruntergeladene `.deb` nicht selbst gegen die Signatur; es genügt der SHA-256-Abgleich mit dem Dashboard (CLIENT_INSTALLATION.md). Verlust des Signaturschlüssels: Neuinstallation aller Clients (UPDATE_SECURITY.md).
