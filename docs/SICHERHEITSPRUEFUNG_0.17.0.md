# Sicherheitsprüfung 0.17.0 (entwicklungsbegleitend)

Prüfer: security-reviewer (unabhängig vom Implementierer), reine Quellcodeanalyse ohne Live-Proben und ohne Graphify. Die Prüfung ersetzt keine praktische Abnahme durch Codex.

## Verlauf
1. Erstprüfung Stand ff74930: 0 kritisch, 0 hoch, 3 mittel (M1–M3), 8 niedrig (N1–N8).
2. Korrektur in 6685a68: M1, M2, M3, N1, N2, N3, N4, N7, N8, Mindestreserve Prüfungsplatz ≥ 1, Größenlimit beim Einsammeln. Regressionstests: `tests/test_security_fixes.py`.
3. Nachprüfung Stand bc015ee: Korrekturen bestätigt (M1–M3, N1, N3, N8, Prüfungsplatz). Keine kritischen oder hohen Befunde. Neue Befunde unten.

## Neue Befunde der Nachprüfung und Behandlung
| Nr | Schwere | Befund | Behandlung |
|---|---|---|---|
| 1 | mittel | `install-transfer-client.sh` folgt schülerkontrollierten Symlinks (`~/Abgabe -> /root`) bei `install -d` | behoben: Symlinks werden vor dem Anlegen entfernt; **kein automatisierter Regressionstest**, Prüfung in der Praxisabnahme |
| 2 | niedrig–mittel | Aufbewahrung hält exklusive Sperre; P0-Prüfungsabholung läuft nach 120 s in `no_lane` | **offen**, dokumentiert; Aufbewahrung läuft selten und kurz |
| 3 | niedrig | `_lock_file` scheiterte offen bei OSError | behoben (scheitert geschlossen) |
| 4 | niedrig | Race Abgleich gegen `put_chunk` (`uploads._reconcile_one`) | behoben: Upload-ID wird für die Dauer des Abgleichs als belegt markiert; kein eigener Race-Test |
| 5 | niedrig | Übergroße Schülerdatei wird erst nach vollständigem `sftp get` verworfen | **behoben im Korrekturstand nach C17-006/007:** `sftp_submission_size()` liest vor `get` über `ls -ln`; nicht lesbare Größenangaben werden geschlossen abgelehnt, der Nachcheck schützt gegen Größenwechsel. Regression: `CollectChecksTest`. |
| 6 | niedrig | Nonce in `agent_jobs.params` nach Ablauf wartender Aufträge | behoben: `sweep` leert Parameter beendeter `abgabe-abschluss`-Aufträge. Auf dem Client bleibt `closure` bis zum nächsten Lauf liegen; nicht ausnutzbar, da der Server `manifest_sha256` bindet |
| 7 | niedrig | `confirm_renewal` prüfte `agents.certificate_fingerprint` nicht | behoben |

## Weitere offene Punkte
- `transfer_jobs.boot_id<>?` greift bei NULL nicht (Altbestände prüfen).
- `agent_server.recover` ohne `boot_id`-Filter; unkritisch bei einem Dienstprozess.
- `/v1/renew` wurde erneut durch die Ende-zu-Ende-Tests für CSR-Format, Protokollversion, Widerruf und Bestätigung geprüft (`tests/test_certlife.py`); Rechte des Zustandsverzeichnisses aus `install-agent-client.sh` und Endpunkte für erneutes Einsammeln bleiben für die nächste Prüfrunde offen.
- Akzeptiert aus der Erstprüfung: N5, N6; Abgleich verwaister Dateien unter DATA/library fehlt; keine Einzelprüfsumme beim manuellen Einsammeln.
- Fehlende Tests: Symlink-Test Installer, P0 bei gehaltener Aufbewahrungssperre, Race-Test Abgleich gegen `put_chunk`.

## Einschätzung
Kein bekannter kritischer oder hoher Befund. Keine Produktivfreigabe durch Claude.

## Stabilisierung (24.12.2026, `e5267ff..`)
Unabhängiger Subagent `security-reviewer`, reine Quellcodeanalyse, ohne Graphify. Kein kritischer Befund.

| Nr | Schwere | Befund | Behandlung |
|---|---|---|---|
| S1 (C17-054) | hoch | Prüfungsende meldet Erfolg, auch wenn kein Gerät gesperrt wurde (`end.lock_results` nirgends angezeigt; durch den entfallenen Veyon-Rückfall häufiger) | behoben: Meldung und Prüfungskarte nennen nicht gesperrte und unbestätigte Geräte, Ergebnisse werden nachgelesen, Audit `lock_errors`. Tests in `test_app`, `test_exams_close`, Browsertest |
| S2 (C17-055) | mittel | `Connection.__del__` verhinderte ab Python 3.13 das Schließen vergessener Verbindungen | behoben; Test schlägt unter 3.13 ohne Korrektur fehl |
| S3 (C17-056) | mittel | Update-Warnung erkannte nur eine fehlende, keine unwirksame `agent.json` | behoben (`agent_server.config()`); `test_install.sh` |
| S4 | niedrig | Wartezeit auf die Schreibsperre im ungünstigsten Fall 15 s Warteschlange + 15 s SQLite | **offen**, unter den Zeitlimits von Agent (40 s) und Nginx |
| S5 | niedrig | `release_rotation.py --commit` führt Code des Commits mit Schlüsselzugriff aus | dokumentiert (RELEASING.md): nur geprüfte Commits |

**Nicht geprüft:** echte Geräte, Signaturen und private Schlüssel, `publish.yml` auf GitHub, Client-Updater/`transfers.py`/`certlife.py` nur an Berührungspunkten. Die Korrekturen zu S1–S3 sind nicht erneut unabhängig geprüft (Teil der Codex-Prüfung).

## Verbleibende offene Punkte dieses Berichts
Nachprüfung Befund 2 (Aufbewahrungssperre gegen Prüfungsabholung), `transfer_jobs.boot_id` bei NULL, `agent_server.recover` ohne `boot_id`, fehlende Tests (Symlink-Installer, P0 bei Aufbewahrungssperre, Race `put_chunk`), S4.

