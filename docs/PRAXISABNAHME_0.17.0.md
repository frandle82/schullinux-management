# Praxisabnahme 0.17.0 (Dateiverwaltung, Zertifikatslebenszyklus) – für Codex

**Status: BLOCKIERT.** Die Abnahme führt Codex unabhängig durch. Ein Punkt gilt nur als BESTANDEN, wenn das Ergebnis am echten Gerät beobachtet wurde; Simulationen und automatisierte Tests ersetzen keinen Punkt. Die Hardware-Mindestanforderungen bleiben unverändert. Abnahmekandidat: `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53`; Übergabe `UEBERGABE_CODEX_0.17.0.md`. Ergebnisspalten verwenden ausschließlich: BESTANDEN, NICHT BESTANDEN, NICHT AUSGEFÜHRT oder BLOCKIERT.

## A. Offene und teilweise bestandene Szenarien aus 0.16.0 (gelten nicht als erledigt)
Quelle: PRAXISABNAHME_0.16.0.md. Der Thread-Server ist Standard; die Szenarien mit Kanal einmal mit `"engine": "async"` wiederholen (Anleitung: ASYNC_SERVER.md).
| Nr | Szenario | Erwartung 0.17.0 |
| --- | --- | --- |
| A1 | **Zustellverzug 107 s** (0.16.0 Nr. 7): Agentendienst stoppen, Auftrag senden, Dienst starten; Zeitstempel `created_at`/`delivered_at` und Agent-Start aus dem Journal erfassen | nach Wiederverbindung Zustellung binnen ~10 s (Agent 0.9.0); genau einmal; mit Agent 0.8.0 zum Vergleich |
| A2 | Kabel/WLAN am Client exakt 20 s trennen (Nr. 7 Rest) | Gerät wieder „verbunden“, Auftrag höchstens einmal |
| A3 | WLAN-Wechsel/Roaming (Nr. 8) | höchstens ein Auftrag `unknown`, keine Doppelausführung |
| A4 | **Serverneustart** mit laufendem Auftrag (Nr. 9) und mit laufender Dateiübertragung bzw. offenem Prüfungsabschluss | Auftrag `unknown` und sichtbar, nie wiederholt; Agenten verbinden sich neu; `manage.py`-Aufruf im Betrieb ändert laufende Aufträge nicht |
| A5 | **Prozessabbruch** `kill -9` Agent während Auftrag (Nr. 10); `kill -9` Server während Upload/Übertragung | Auftrag `unknown`, `seen.json` enthält die ID; Upload per `HEAD` wiederaufnehmbar |
| A6 | **Stromunterbrechung** Server mit zugestelltem Auftrag und laufendem Chunk-Upload (Nr. 12) | `PRAGMA integrity_check`=ok, Aufträge `unknown`, Reservierungen nach Abgleich 0 |
| A7 | **Zertifikatswiderruf bei offenem Kanal** (Nr. 11), auch mit `pending`-Erneuerung | Kanal binnen Sekunden getrennt (4403), erneutes Verbinden 403, Neuregistrierung mit Code |
| A8 | **Klonverhalten** (Nr. 13): zwei Agenten gleiche Identität | Kanäle lösen sich ab, „doppelte Identität vermutet“, keine Doppelausführung; bei Zertifikatserneuerung darf der Klon die Identität nicht übernehmen |
| A9 | **Praktische Lasttests** (Nr. 15–18): 25/50 echte oder simulierte Clients, 3 Lehrkräfte, 30 min Mischlast inkl. Dateiübertragungen auf x86-64 (4 Kerne/4 GB) und Raspberry Pi 5; 100/200 simulierte Clients von zweitem Rechner; Vergleich mit 0.16.0 | Freigabeschwellen HARDWARE_REQUIREMENTS.md; Zustellzeit zeitkritischer Aktionen unter Dateilast |
| A10 | Rückkehr des Servers auf 0.16.0 mit Agent 0.8.0/0.9.0 (Nr. 3) | Agenten arbeiten per Langabfrage weiter |
| A11 | Neuinstallation `scripts/install.sh` auf leerem Debian 13 (Nr. 1), `.deb`-Neuinstallation (Nr. 5) | Dienst startet, alle Module installiert, Dateiliste vollständig |
| A12 | **Async-Server als künftiger Standard:** Entscheidungsgrundlage aus A1–A9 mit `engine: async`; Rückweg zum Thread-Server prüfen | Entscheidung durch Andreas nach Abnahme; bis dahin Thread-Server Standard |

## B. Neue Szenarien 0.17.0
**Installation, Update, Rollback**
1. Update 0.16.0 → Abnahmekandidat (`sudo schullinux-update` bzw. `scripts/update.sh`): DB-Sicherung entsteht, Migration additiv (`schema_migrations` `0.17.0-*`), Daten/Zertifikate/Geräte/Räume unverändert, Nginx-Route `/api/uploads` ergänzt (`nginx -t` auf echtem Nginx, Sicherung, Rollback mit absichtlich defekter Konfiguration).
2. Rückfall auf 0.16.0 mit migrierter DB: Dienst startet, Geräte verbunden, neue Daten bleiben unberührt; Agent 0.9.0 mit `pending`-Zertifikat fällt auf das alte Paar zurück.
3. Agentenpaket 0.9.0 zentral verteilen (Signatur mit Entwicklungsschlüssel `5ea374e86d65911c`, nur Testartefakt); Rollback auf 0.8.0 über „Wiederherstellen“; Agent 0.8.0 und 0.9.0 gleichzeitig.

**Zertifikatserneuerung** (Testclient mit kurzer Gültigkeit, z. B. 30 Tage)
4. Erneuerung läuft automatisch im Fenster (60 Tage), Gerät bleibt verbunden, Geräte-ID/Raum unverändert, alter Kanal 4409; Geräteverwaltung zeigt Status/Ablauf/letzte Erneuerung.
5. Unterbrechung an jedem Schritt (Netz trennen vor Antwort, vor Bestätigung, Absturz Agent zwischen `client.key` und `client.crt`, Serverneustart): Wiederanlauf konsistent, nie ohne gültiges Paar.
6. Widerruf während `pending`/`retiring`; Gerät deaktivieren während Erneuerung; abgelaufenes Zertifikat erneuert sich nicht selbst, Wiederanmeldung nur mit Registrierungscode des vorhandenen Geräts (fremdes Gerät kann Identität nicht übernehmen).
7. Agent 0.8.0 gegen Server 0.17.0 (kein Erneuerungsversuch, Warnung ab 60 Tagen); Agent 0.9.0 gegen Server 0.16.0 (404, kein Fehlerzustand).

**Dateiübertragung**
8. Verteilen an 25 Geräte als Auftrag: 202, Fortschritt je Gerät, Browser schließen/Seite neu laden, Auftrag läuft weiter; Serverneustart → `unknown`, keine Wiederholung; gezieltes Wiederholen nur offener Teilaufträge; Abbruch wartend und laufend.
9. Zeitkritische Aktionen (Nachricht, Sperre, Livebild, Fernsteuerung) bei vier belegten Übertragungsplätzen: Zustellzeit unverändert.
10. Upload 100 MiB in 8-MiB-Abschnitten über echtes Nginx (HTTPS 8443): Pufferung aus, WLAN-Unterbrechung, Browserneustart mit erneuter Dateiauswahl (Identität über Größe/SHA-256), Hash-Abweichung wird abgelehnt, keine unvollständige Datei sichtbar, Bereinigung nach 24 h, 4. offener Upload → 429.
11. Speicher: Mindestreserve/Quote provozieren (kleines Dateisystem): HTTP 507 mit verständlicher Meldung, Reservierungen nach Abbruch/Neustart abgeglichen, ungesicherte Prüfungsabgaben bleiben.
12. Schülerdateien: bearbeitete Datei in `~/Unterricht` wird nie überschrieben; Symlink/Hardlink in `~/Abgabe`; Unicode-Dubletten; ZIP-Download mit Unterbrechung (Range).

**Materialbibliothek**
13. Upload, Version, Suche, Verteilen, Löschen mit zwei Lehrkräften und einem Administrator: keine Fremdzugriffe (404), Quote 5 GiB/20 GiB (507), kein automatisches Löschen nach 30 Tagen, Integritätsprüfung erkennt manipulierte Datei.

**Prüfungsabschluss**
14. Prüfung mit 25 Geräten (Agent 0.9.0 + neue Transfer-Synchronisation): manuelles und automatisches Ende, Sperre auch bei belegten Plätzen und fehlgeschlagener Übertragung, Ergebnis je Gerät (vollständig/unvollständig/unverifiziert/fehlerhaft), manipuliertes oder altes Manifest wird nie „vollständig“, Gerät ohne Fähigkeit höchstens „unverifiziert“, erneutes Einsammeln einzelner Geräte überschreibt gesicherte Abgaben nicht, Archivierungsbestätigung ist nötig (Download genügt nicht), Retention löscht unbestätigte Prüfungsabgaben nicht (`retention-run --dry-run`).
15. Serverneustart während Abschluss: Zustand `unknown`, kein zweites Beenden mit doppelter Nachricht/Sperre.

**Oberfläche** (REA; Chrome, Chromium, Firefox, Safari, iPadOS – nur Chrome automatisiert)
16. Dateiverwaltung (Übertragungen, Bibliothek, Abgaben), Prüfungsübersicht, Systemzustand, Speicher/Aufbewahrung auf iPad/Safari und Firefox; Polling nur bei sichtbarer Ansicht und aktiven Aufträgen (Netzwerkprotokoll); Tastatur- und Screenreader-Bedienung (nicht automatisiert geprüft).

## Ergebnisse

### Durchgeführte Tests am Debian-13-Testserver

| Test-ID | Beschreibung | Abnahmekriterium | Testumgebung / Datum | Abnahmekandidat | Messwerte / Nachweis | Ergebnis | Offene Befunde |
| --- | --- | --- | --- | --- | --- | --- | --- |
| P17-UPDATE-01 | Update des bestehenden Testservers von 0.16.0 auf den Kandidaten mittels `scripts/update.sh` aus dem geprüften Checkout | Update erzeugt eine Sicherung, führt die additiven Migrationen aus und startet die Dienste | Debian 13, x86-64-Testserver, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Vorher: Health `0.16.0`, SQLite-Integrität `ok`, WAL. Update meldete `0.16.0 → 0.17.0 erfolgreich`; Sicherung `/var/backups/schullinux-pYYR0lCd`; danach: Dienst aktiv, Health `0.17.0`, SQLite `ok`, WAL; Migrationen `0.17.0-certs`, `0.17.0-exams`, `0.17.0-files`, `0.17.0-library`; Nginx-Route mit Sicherung ergänzt. | BESTANDEN | Erhalt einzelner Nutz-, Raum-, Geräte-, Material-, Prüfungs- und Zertifikatsdaten wurde in diesem Lauf nicht erneut fachlich geprüft. |
| P17-ROLLBACK-01 | Lokaler Rückfall vom installierten Kandidaten auf die vor dem Update erzeugte Sicherung | Alte Version startet wieder; Health, Datenbankintegrität und Nginx-Konfiguration sind gültig | Debian 13, x86-64-Testserver, 19.12.2026 | Rückweg von `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` nach 0.16.0 | Rücksicherung aus `/var/backups/schullinux-pYYR0lCd` meldete `ROLLBACK_OK`; `VERSION=0.16.0`; `SERVICE=active`; Health `{"status": "ok", "version": "0.16.0"}`; `PRAGMA integrity_check=ok`; `/usr/sbin/nginx -t`: Konfiguration erfolgreich. Der lokale Health-Endpunkt war während des Dienststarts kurz nicht erreichbar und anschließend erfolgreich. Externer HTTPS-Health-Check bestätigte 0.16.0. | BESTANDEN | Agenten-Kompatibilität, ausstehende Zertifikatserneuerung und fachliche Datenpersistenz wurden nicht getestet. |
| P17-AGENT-UPDATE-01 | Zentraler Pilot-Updateauftrag für Gerät 3 von Agent 0.7.2 auf Paket 0.9.0; Gerät 4 blieb unverändert auf 0.7.2 | Signiertes Paket wird freigegeben, genau ein Pilotgerät aktualisiert sich und meldet sich wieder an | Debian-13-Testserver, zwei Ubuntu-26.04.1/x86-64-Testclients, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Paketprüfung und Freigabe über die authentifizierte Verwaltungs-API; Run `10ef8065228cc3d944d66c888834cb69` endete `done`; Gerät 3 meldete danach Agent `0.9.0`, Gerät 4 weiter `0.7.2`, beide `active`. | BESTANDEN | Agent 0.8.0 war auf den Testclients nicht vorhanden; der geforderte 0.8.0/0.9.0-Mischbetrieb ist damit nicht nachgewiesen. |
| P17-AGENT-COMPAT-01 | Nachricht an Agent 0.9.0 und parallel an Agent 0.7.2 | Beide Aufträge werden höchstens einmal ausgeführt und erfolgreich quittiert | gleiche Testumgebung, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Jobs `d417e93c38b650ef4f7a2c4438d26f04` (0.9.0) und `977489d820f9a62bb64ae02e51c2edc5` (0.7.2): jeweils `success`, `executed=true`, einmal zugestellt und beendet. | BESTANDEN | Prüft nur die Nachrichtenzustellung, nicht alle Agentenfunktionen oder Langabfrage nach Server-Rollback. |
| P17-AGENT-RESTORE-01 | Zentraler Wiederherstellungsauftrag für das Pilotgerät auf dessen Sicherung mit Agent 0.7.2 | Wiederherstellung meldet eindeutig Erfolg oder Fehler und Gerät verbindet sich im passenden Zustand erneut | gleiche Testumgebung, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Run `4dd16a0b9a06950ff94ed063344229c4` endete `done`; Gerät 3 meldete wieder `0.7.2` und `active`. Der zugehörige Job `5a44cfa934b432372173aab3b520c3fd` speicherte jedoch zugleich `state=restored`, `error_code=failed`, `error=Fehlgeschlagen`. | NICHT BESTANDEN | Widersprüchlicher Auftragszustand; siehe Befund C17-005. |
| P17-ASYNC-RESTART-01 | Kontrollierter Neustart des Servers mit aktivem `engine: async` und zwei verbundenen Agenten 0.7.2 | Dienst startet wieder; Agenten verbinden sich erneut, ohne dass abgeschlossene Aufträge wiederholt werden | Debian-13-Testserver, zwei Ubuntu-26.04.1/x86-64-Testclients, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | `agent.json` bestätigte `engine: async`, `LimitNOFILE=4096`. Health war nach dem Neustart verfügbar; beide Agenten blieben `active` und aktualisierten `last_seen_at` innerhalb von sechs Sekunden. Keine neuen Aufträge oder Wiederholungen beobachtet. | BESTANDEN | Kein laufender Transfer oder Prüfungsabschluss während dieses Neustarts; diese Pflichtszenarien bleiben offen. |
| P17-UPLOAD-HTTPS-01 | Teilupload über HTTPS/Nginx mit 1 MiB Zufallsdatei, erstem 512-KiB-Abschnitt, Offset- und Fehl-Offset-Prüfung sowie Abbruch | Korrekte `PUT`-Antwort binnen Zeitlimit, bestätigter Offset, falscher Offset 409, Abbruch bereinigt die Sitzung | Debian-13-Testserver, HTTPS 8443 über echtes Nginx, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Sitzung `43a85e81d8904418b09575ae7ff3d36f` angelegt. Korrektes `PUT` mit `Content-Range: bytes 0-524287/1048576` erhielt innerhalb von 30 s keine Antwort (HTTP 000/Timeout); ein anschließendes `PUT` mit Offset 0 erhielt aber 409 und `received=524288`, der Abschnitt war also gespeichert. `DELETE` meldete `aborted`. | NICHT BESTANDEN | Antwort nach erfolgreichem Abschnittswrite bleibt aus; siehe Befund C17-006. Größere Uploads, Wiederaufnahme und Hashabschluss sind deshalb nicht prüfbar. |

Die beiden Ergebnisse belegen ausschließlich den ausgeführten Server-Update- und Rücksicherungsweg. Alle übrigen Szenarien in Abschnitt A und B bleiben **NICHT AUSGEFÜHRT** oder **BLOCKIERT**, bis sie mit den jeweils geforderten Geräten, Browsern und Datenfällen praktisch nachgewiesen sind.
