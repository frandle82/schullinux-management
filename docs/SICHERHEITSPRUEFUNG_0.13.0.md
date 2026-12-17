# Sicherheitsprüfung 0.13.0

Unabhängige Quellprüfung durch einen getrennten Prüfagenten (security-reviewer, nur lesend, Stand HEAD `f9ba074`). Die Prüfung brach an der Rundenbegrenzung ab und wurde nach Aufforderung mit einem Bericht beendet: **nicht geprüft** wurden `tools/agentpkg.py`, `client/install-agent-client.sh` vollständig, die Fehlerbehandlung in `sign_client` und die Nginx-Konfiguration. Es wurde nichts ausgeführt (keine Penetrationstests auf echten Geräten). Das ist eine Quellprüfung, keine Zertifizierung.

**Ergebnis:** kein hoher Befund; kein belegter Weg vom Schülerkonto allein zu root. Vier mittlere, mehrere niedrige Befunde.

| Nr. | Befund | Schwere | Stand |
| --- | --- | --- | --- |
| M1 | Sicherungen nach Text sortiert (0.10.x < 0.9.x): falsche Sicherung wird zurückgespielt, falsche gelöscht | mittel | **behoben** (Zeitstempel zuerst), Test |
| M2 | „Wiederherstellen“ umging den Rückstufungsschutz und ließ sich wiederholen (bis 3 Versionen zurück) | mittel | **behoben**: nur ein Schritt, danach werden alle Sicherungen verworfen, Untergrenze sinkt nur auf den wiederhergestellten Stand; Test |
| M3 | Einrichtung (root) übernahm SSH-Schlüssel aus `enrollment.json`, die dem Agenten-Konto gehört | mittel | **gemindert**: strenge Prüfung des Schlüsselformats; bei `--migrate` werden nie Schlüssel oder Schalter daraus übernommen; Test. Restrisiko: direkt nach einer Erstregistrierung wird die Datei noch gelesen (kurzes Fenster, setzt kompromittiertes `slmc-agent` voraus) |
| M4 | Eine globale Registrierungssperre ermöglicht Störung ohne Anmeldung | mittel | **gemindert**: 60 Fehlversuche/10 min, Sperre 60 s; **offen**: Begrenzung je Adresse (Nginx reicht die Adresse nicht weiter; Nginx bleibt laut Auftrag unverändert) |
| N1 | root löscht unter einem vom Agenten kontrollierten Pfad (`update/<job>`) | niedrig | offen (enge Ausnutzbarkeit: Ziel müsste ein Verzeichnis mit 32-Hex-Namen sein) |
| N2 | Vertrauensschlüsseländerungen gelten auch bei zurückgerolltem Update | niedrig | offen, dokumentiert |
| N3 | Schlüsseltyp (P-256) wird nicht geprüft, jeder lesbare Schlüssel zählt | niedrig | offen |
| N4 | Widerrufene Schlüssel werden vom Server nicht abgelehnt (nur Clients) | niedrig | offen |
| N5 | Upload las den Inhalt vor der Berechtigungsprüfung | niedrig | **behoben** (erst Zertifikat und Auftrag prüfen, dann lesen) |
| N6 | Bildantwort ohne `nosniff` | niedrig | **behoben** (`nosniff`, `Content-Security-Policy: sandbox`) |
| N7 | Screenshots stammen vom Sitzungs-Agenten und können gefälscht sein (Prüfungsaufsicht) | niedrig | bewusst; dokumentiert |
| N8 | `known_hosts` wird beim Entfernen eines Geräts nicht bereinigt | niedrig | offen: bei Wiederverwendung einer IP gelten alte Hostschlüssel; manuell `ssh-keygen -R` |

## Geprüft und unbedenklich (laut Prüfbericht)
Updater: Signatur vor Manifest, Kopie in root-eigenes Arbeitsverzeichnis (kein TOCTOU), nur reguläre Dateien aus fester Allowlist, `O_EXCL|O_NOFOLLOW`, Größen- und Hashprüfung, keine Links. Helfer: feste Schlüsselmenge, Auftrags-ID 32 Hex, feste Einheit, Socket nur für `slmc-agent`. Download-Endpunkte: Regex, Bindung an Gerät und Auftrag, kein Pfadsprung. Registrierungscode: `secrets`, nur Hash gespeichert, atomare Einlösung, kein Klartext in Audit oder Listen; Fingerabdruckprüfung vor dem Senden; `known_hosts`-Zeilen ohne Injektion. API: Administrator und CSRF auf allen neuen Schreibpfaden. Dashboard ohne `innerHTML`/`eval` (CSP unverändert). Keine privaten Schlüssel im Repository (`git ls-files`).

## Offene Punkte vor einem Produktivbetrieb
N1 bis N4, N8, eine Begrenzung je Adresse (Nginx), Nachprüfung der nicht geprüften Dateien, Prüfung am echten Client (Rechte der Verzeichnisse, systemd-Härtung). Verlust des Signaturschlüssels: Neuinstallation aller Clients (UPDATE_SECURITY.md).
