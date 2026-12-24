# Praxisabnahme 0.17.0 (Dateiverwaltung, Zertifikatslebenszyklus) – für Codex

**Status: BLOCKIERT** (Stand 23.12.2026; maßgeblich ist der Abschnitt „Gesamtbewertung“, die Nachträge sind die Historie). Die Abnahme führt Codex unabhängig durch. Ein Punkt gilt nur als BESTANDEN, wenn das Ergebnis am echten Gerät beobachtet wurde; Simulationen und automatisierte Tests ersetzen keinen Punkt. Die Hardware-Mindestanforderungen bleiben unverändert. Der aktuelle Abnahmekandidat (Commit-SHA, Prüfsummen) steht in der Übergabe `UEBERGABE_CODEX_0.17.0.md`. Ergebnisse mit `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` stammen vom früheren Kandidaten vom 19.12.2026 und gelten nicht ohne Wiederholung für den aktuellen. Ergebnisspalten verwenden ausschließlich: BESTANDEN, NICHT BESTANDEN, NICHT AUSGEFÜHRT oder BLOCKIERT.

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
| P17-AGENT-RESTART-01 | Agent 0.9.0 kontrolliert stoppen, währenddessen genau einen Nachrichtenauftrag anlegen, Dienst wieder starten | Nach Wiederverbindung Zustellung binnen rund 10 s, genau einmal | Debian-13-Testserver mit Async-Agentenserver; Ubuntu-26.04.1/x86-64-Testclient, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Agent vor Auftragsanlage `inactive`, nach Start `active`. Job `19926e4532e7adda08dc6206d87d98cc` war einmal `success`/`executed=true`, aber erst nach 43 s ab `created_at`; Agentenstart war 16 s nach Erstellung, somit 27 s bis Zustellung nach Start. | NICHT BESTANDEN | Zustellziel überschritten; siehe Befund C17-007. |
| P17-AGENT-NET-01 | 20-Sekunden-Unterbrechung nur der Agentenkommunikation zum Server per zeitlich begrenzter Client-Firewallregel | Gerät verbindet sich erneut; ein während der Unterbrechung betroffener Auftrag wird niemals doppelt ausgeführt | Debian-13-Testserver mit Async-Agentenserver; Ubuntu-26.04.1/x86-64-Testclient, Agent 0.9.0, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Ausgehender und eingehender Verkehr zwischen Client und Server wurde für 20 s blockiert und automatisch wieder freigegeben. Job `a381cb0df42ace5e3251da07f547b7d4` war vor der Unterbrechung zugestellt, blieb ohne Ergebnis und wechselte nach Wiederverbindung zu `unknown`; es entstand kein weiterer Job und keine Wiederzustellung. Agent danach wieder `active`. | BESTANDEN | Der Client zeigt die tatsächliche Nachrichtenausführung nicht separat an; der Serverzustand belegt aber die sichere Nichtwiederholung und kennzeichnet das Ergebnis transparent als unklar. |
| P17-UPDATE-DATA-01 | Datenbestand nach Update erneut gegen den vor dem Update dokumentierten Zustand prüfen | Benutzer, Räume, Geräte und Agenten bleiben erhalten; Migration additiv, Datenbank integer | Debian-13-Testserver, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Vor dem Update dokumentiert: 2 Benutzer, 1 Raum, 2 Geräte, 2 Agenten. Danach erneut: 2/1/2/2; zusätzlich 2 Zertifikate, 4 Prüfungen, 0 Bibliothekseinträge. `0.17.0-certs`, `-exams`, `-files`, `-library` vorhanden; `PRAGMA integrity_check=ok`. | BESTANDEN | Kein Materialbestand zum Vergleich vorhanden; die materielle Bibliotheks- und Abgabeerhaltung bleibt separat offen. |
| P17-PROFILE-RESET-01 | Kandidaten-Profilmodul auf Testclient installieren; je eine SHA-256-markierte Datei in `~/Abgabe` und `~/Arbeitsdateien` anlegen, Schüler abmelden und `schulprofil reset` ausführen | Beide Dateien werden vor dem Reset in einer root-geschützten Sicherung unverändert erhalten; das frische Profil enthält keine Testdatei und legt `Abgabe` sowie `Arbeitsdateien` mit Besitzer `schueler` und Modus 0700 an | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Vorherige Agentenaktualisierung enthielt das Profilmodul nicht; deshalb zunächst das unveränderte Kandidatenmodul `deployment/client/setup.sh profil` installiert (installiertes `profilctl` SHA-256 `a79bf6dc…`). Finaler Reset: Sicherung `20261219T172756Z-EJE9x5`, exakt zwei Dateien; Abgabe-SHA-256 `933734eb…`, Arbeitsdatei-SHA-256 `0031dac2…`; beide Werte wurden aus der Sicherung erneut geprüft. Testdateien waren anschließend nicht im frischen Profil vorhanden; beide frischen Ordner hatten `schueler:schueler`, 0700. | BESTANDEN | Die Wiederherstellung einer Sicherung über den Transferkanal, Symlink-/Hardlink-Fälle und ein echter Schülerarbeitsablauf mit LibreOffice bleiben offen. |
| P17-PROFILE-RESTORE-01 | Die im vorigen Test erzeugte Sicherung mit `schulprofil zurueckholen` in den Austauschordner zurückholen | Die Abgabe wird unter einem eindeutigen Präfix wieder bereitgestellt, nicht überschrieben und behält ihre SHA-256-Prüfsumme; Manifest wird erstellt | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Zunächst das unveränderte Kandidatenmodul `client/install-transfer-client.sh` installiert; danach meldete `schulprofil zurueckholen 20261219T172756Z-EJE9x5`: `1 Dateien zurückgeholt, 0 waren bereits vorhanden`. Datei `/srv/schullinux-transfer/abgabe/frueher-20261219T172756Z-EJE9x5_P17_PROFILE_RESET_FINAL_20261219.txt`, SHA-256 `933734eb…` wie vor dem Reset, Besitzer `slmc-transfer:slmc-transfer`, Modus 0640; `.manifest.json` vorhanden. | BESTANDEN | Der anschließende Server-Einsammelvorgang bleibt wegen P17-UPLOAD-HTTPS-01 separat offen. |
| P17-TRANSFER-PROTECT-01 | Kandidaten-Transfermodul: Original verteilen, Arbeitskopie bearbeiten, neue Lehrkraft-Version verteilen; danach das Original selbst bearbeiten und eine weitere Lehrkraft-Version verteilen | Arbeitskopie bleibt stets unverändert; bearbeitetes Original wird nicht überschrieben, neue Lehrkraft-Version wird eindeutig daneben abgelegt | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | `P17_MATERIAL_20261219.txt` durchlief drei Lehrkraft-Versionen. Die bearbeitete Arbeitskopie blieb erhalten (SHA-256 `2f18c284…`). Nach einer Änderung des Originals meldete der Abgleich den Schutz und legte `P17_MATERIAL_20261219 (neu von Lehrkraft).txt` an. Schüleroriginal SHA-256 `fd6769d6…`, neue Lehrkraft-Version `33fae472…`. | BESTANDEN | LibreOffice-Arbeitsablauf, Unicode-Dubletten und konkurrierende Dateivorgänge bleiben offen. |
| P17-TRANSFER-SYMLINK-01 | Schüler legt in `~/Abgabe` einen Symlink auf eine ausschließlich für den Test angelegte root-geschützte Datei an und löst den Abgleich aus | Link wird nie gefolgt oder übertragen; Ziel bleibt unverändert, Manifest meldet unvollständige Abgabe | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Abgleich meldete `ist ein Link und wird nicht übertragen`; im Austauschordner entstand keine Datei dieses Namens. Die Ziel-Prüfsumme blieb `9202fdb4…`; `.manifest.json` enthielt `complete=false` und keinen Eintrag für den Link. Testdatei und Link wurden bereinigt. | BESTANDEN | Hardlink-, Unicode- und Server-Einsammeltests bleiben offen. |
| P17-TRANSFER-HARDLINK-01 | Schüler legt zwei Hardlinks auf dieselbe Testdatei in `~/Abgabe` an und löst den Abgleich aus | Hardlinks werden weder übertragen noch als vollständige Abgabe gemeldet | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Beide Namen hatten Linkzahl 2. Der Abgleich meldete für beide `keine einzelne reguläre Datei und wird nicht übertragen`; im Austauschordner entstand kein Eintrag und `.manifest.json` enthielt `complete=false`. Testdateien wurden bereinigt. | BESTANDEN | Serverseitiges Einsammeln und weitere Dateisystem-Randfälle bleiben offen. |
| P17-TRANSFER-UNICODE-01 | Zwei separate Abgaben mit sichtbaren Umlauten in NFC- und NFD-Notation anlegen und abgleichen | Keine stille Zusammenführung oder Überschreibung; beide Namen und Prüfsummen erscheinen eindeutig im vollständigen Manifest | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | `P17_ä_NFC_20261219.txt` und `P17_ä_NFD_20261219.txt` wurden als zwei getrennte Dateien mit unterschiedlichen Inhalten übertragen. Beide Namen und unterschiedliche SHA-256-Werte standen im Manifest; `complete=true`. Testdateien wurden bereinigt. | BESTANDEN | Serverseitiges Einsammeln über HTTPS sowie Browserdarstellung bleiben offen. |
| P17-EXAM-CLOSE-CLIENT-01 | Prüfungsabschluss über den echten Agenten-Root-Helfer mit einer 128-Bit-Abschluss-ID und einer Testabgabe auslösen | Der Helfer verarbeitet nur die Abschluss-ID, erstellt ein vollständiges Manifest mit Hash der ID und liefert die zugehörige Manifest-Prüfsumme zurück | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, Agent 0.9.0 und Kandidaten-Transfermodul, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Anfrage über `/run/schullinux-helper.sock` als `slmc-agent`: `ok=true`, `executed=true`, `closure_ok=true`, `complete=true`; Manifest-SHA-256 `5d2be355…`. Manifest und root-geschütztes `closure.result` enthielten den SHA-256 der Abschluss-ID `3eb1bd43…` und denselben Manifest-Hash. | BESTANDEN | Der vom Server koordinierte Abschluss mit mehreren Geräten, Sperre, Offlinegerät, Archivierung und Serverneustart bleibt offen. |
| P17-MTLS-NEG-01 | Mit einem kurzlebigen, nicht von der SchulLinux-CA signierten Zertifikat den Async-Agentenport aufrufen und eine geschützte Agentenressource anfragen | Server fordert ein Client-Zertifikat an und liefert dem nicht zugelassenen Client keine geschützte Antwort | Ubuntu-26.04.1/x86-64-Testclient zu Debian-13-Testserver, Async-Agentenport 8444, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | TLS-Handshaketrace enthielt `CertificateRequest`. Die Anfrage `GET /v1/setup-extras` mit dem temporären, nicht registrierten Zertifikat endete ohne HTTP-Daten (`response_bytes=0`, OpenSSL-Rückgabe 104); das Zertifikat und der Schlüssel wurden direkt danach entfernt. | BESTANDEN | Kein Widerrufstest eines zuvor gültigen Zertifikats und keine Erneuerung mit kontrollierbarer Test-CA; diese Pflichtfälle bleiben offen. |
| P17-SFTP-CHROOT-01 | Kurzlebigen Schlüssel für das Transferkonto einsetzen, Testdatei per SFTP in `unterricht` ablegen und den Zugriff auf `/home` versuchen | Schlüsselzugang ist auf den Chroot beschränkt; Unterrichtsdatei bleibt integer, Zugriff auf Schülerhome ist unmöglich | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, lokaler OpenSSH-SFTP-Dienst, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Testdatei wurde per SFTP nach `unterricht/P17_SFTP_RETRY_20261219.txt` übertragen und hatte danach SHA-256 `4e0ef106…`. `cd /home` endete mit `stat remote: No such file or directory` und Rückgabe 1. Temporärer Schlüssel, Autorisierungseintrag und Testdatei wurden entfernt. | BESTANDEN | Verteilung und Einsammeln vom Testserver über dessen produktiven Transferweg bleiben separat offen. |
| P17-TRANSFER-SIZE-LIMIT-01 | Eine 101-MiB-Abgabe im Schülerprofil erzeugen und den Transferabgleich auslösen | Datei oberhalb der 100-MiB-Grenze wird vor dem Kopieren abgelehnt, erscheint nicht im Austauschordner und führt nie zu einer vollständigen Abgabe | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Sparse Testdatei mit exakt 105.906.176 Bytes; Abgleich meldete `ist zu groß und wird nicht übertragen`. Im Austauschordner entstand keine Datei; `.manifest.json` enthielt `complete=false`. Testdatei wurde entfernt. | BESTANDEN | Unterstützte Größen innerhalb der Grenze und der serverseitige HTTPS-Upload bleiben wegen P17-UPLOAD-HTTPS-01 separat offen. |
| P17-TRANSFER-100M-01 | Eine 100-MiB-Abgabe im Schülerprofil erzeugen und den Transferabgleich auslösen | Datei an der dokumentierten Obergrenze wird vollständig übertragen, mit gleicher SHA-256-Prüfsumme manifestiert und ohne unvollständigen Zustand quittiert | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Sparse Testdatei mit exakt 104.857.600 Bytes; lokaler Abgleich einschließlich Hashprüfung in 1 s. Austauschdatei und Manifest enthielten SHA-256 `20492a4d…`, `complete=true`. Testdateien wurden entfernt. | BESTANDEN | Misst den lokalen Client-Abgleich, nicht den serverseitigen HTTPS-Upload oder WLAN-Wiederaufnahme. |
| P17-PROFILE-RESTORE-IDEMPOTENT-01 | Bereits zurückgeholte Profilreset-Sicherung erneut mit `schulprofil zurueckholen` auslösen | Gleiche Sicherung erzeugt keine Duplikatdatei und meldet den bereits vorhandenen Inhalt eindeutig | Ubuntu-26.04.1/x86-64-Testclient Gerät 3, 19.12.2026 | `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53` | Für Sicherung `20261219T172756Z-EJE9x5` meldete der zweite Lauf `0 Dateien zurückgeholt, 1 waren bereits vorhanden`; im Austauschordner existierte weiterhin genau eine Datei mit dem eindeutigen Präfix. | BESTANDEN | Gleichzeitige Wiederherstellungsaufträge und serverseitiges Einsammeln bleiben offen. |

Die beiden Ergebnisse belegen ausschließlich den ausgeführten Server-Update- und Rücksicherungsweg. Alle übrigen Szenarien in Abschnitt A und B bleiben **NICHT AUSGEFÜHRT** oder **BLOCKIERT**, bis sie mit den jeweils geforderten Geräten, Browsern und Datenfällen praktisch nachgewiesen sind.

## Nachtrag 20.12.2026: C17-006 und C17-007

Testserver `10.1.1.26` (Debian 13, Async-Engine, echtes Nginx HTTPS 8443), Gerät 3 (Agent 0.9.0). Die Nachprüfung von C17-006 wurde mit temporärem QA-Konto durchgeführt; Konto und Testuploads wurden danach entfernt.

### C17-006 – HTTPS-Chunk-Upload ohne Antwort: kein Serverfehler, Ursache Messaufbau

| Messung | Ergebnis |
| --- | --- |
| Erstmessung (30-s-Limit, 512-KiB-Abschnitt) | Antwort nach 30,788 s, `received=524288`; Limit knapp überschritten |
| Zweitmessung (15-s-Limit) | `HTTP 000` nach 15,003 s (Client-Abbruch) |
| Gegenprobe mit und ohne `Expect: 100-continue` | kein Unterschied |
| Gegenprobe mit Nginx-Datenträgerpuffer (`proxy_request_buffering on`) | kein Unterschied; Konfiguration danach wieder auf Streaming zurückgesetzt |
| Übertragungsrate des Testnetzes (auch `scp`) | rund 20 KiB/s (20.019 B/s beim Upload) |
| Nachtest mit 90-s-Limit | `HTTP 200` nach 26,188 s, Offset 524288 bestätigt, Fehl-Offset 409, Abbruch bereinigt |

**Bewertung C17-006:** BESTANDEN mit Auflage. Der Server speichert und bestätigt den Abschnitt korrekt; die Wartezeit entspricht der Datenmenge bei 20 KiB/s. Die früheren Zeitlimits (15 s, 30 s) waren für diese Strecke zu knapp, die Einstufung P1 entfällt. Offene Auflage (P3): Die Oberfläche sollte die Abschnittsgröße an die gemessene Übertragungsrate anpassen oder ein Zeitlimit von mindestens 90 s je Abschnitt verwenden. Wiederaufnahme nach Verbindungsabbruch, Mehr-Abschnitt-Upload und SHA-256-Abschluss bleiben **NICHT AUSGEFÜHRT**. Eine Messung auf einem schnelleren Netz (WLAN/LAN mit üblicher Rate) steht aus.

### C17-007 – Zustellzeit vor Agentenstart

Der Server setzte `delivered_at` beim Versand in einen eventuell toten Kanal. Korrektur im Commit `9b37b52` (Branch `fix/c17-007-delivered-at`): neue additive Spalte `agent_jobs.dispatched_at`; für Kanal-Aufträge gilt `delivered_at` in der Auftragsansicht erst ab Empfangsbestätigung. Poll-Aufträge (v0.16) bleiben unverändert.

- Einspielung am 20.12.2026 auf `/opt/schullinux`: `agent_server.py` SHA-256 `50f05e03…990d`, `agent_channel.py` SHA-256 `b8475b1f…d982`; Sicherung der Vorgängerdateien unter `/var/backups/c17-007-fix-20261220`. Dienst nach Neustart `active`, Agent-Kanal von Gerät 3 verbindet sich wieder.
- Eine frühere, bei einem Zwischenstand getestete Variante (Agent-Neustart auf Gerät 3, Zustellung 6,2 s nach Dienststart, `dispatched_at`/`delivered_at`/`ack_at` konsistent) ist **nicht** der jetzt eingespielte Code.
- **Praxisnachtest des eingespielten Stands (20.12.2026, Gerät 3, Agent 0.9.0):** Agent per `systemctl stop` angehalten (Stopp `1797765736,77`), Auftrag `user-info` serverseitig angelegt (`1797765759,30`), Agent gestartet (`1797765846,82`). Der Auftrag blieb während der gesamten Stillstandszeit von 110 s `pending` (`dispatched_at`, `delivered_at`, `ack_at` leer, 28 Abfragen im 4-s-Takt); der Server stellte also nichts in einen toten Kanal zu. Danach `success` mit `dispatched_at = delivered_at (Ansicht) = ack_at = 1797765872`, genau einmal, nicht vor dem Dienststart. **Der Konsistenzfehler von C17-007 ist damit behoben: BESTANDEN.**
- **Zustelllatenz (fünf Wiederholungen, 20.12.2026, Gerät 3, Agent 0.9.0 nach zentralem Update von 0.7.2):** je Lauf Dienst gestoppt, nach 12 s Auftrag `user-info` angelegt, nach 25 s Dienst gestartet; Zustellzeit = `delivered_at` (= `dispatched_at` = `ack_at`) minus Dienststart:

  | Lauf | Dienststart | Zustellung | Latenz |
  | --- | --- | --- | --- |
  | 1 | 1797766890,97 | 1797766916 | 25,0 s |
  | 2 | 1797766990,91 | 1797767016 | 25,1 s |
  | 3 | 1797767090,93 | 1797767116 | 25,1 s |
  | 4 | 1797767190,70 | 1797767216 | 25,3 s |
  | 5 | 1797767290,77 | 1797767316 | 25,2 s |

  Mittel 25,1 s, Streuung 0,3 s; jeder Auftrag genau einmal, nie vor dem Dienststart, `delivered_at` konsistent. Der Kanal öffnete sich jeweils ca. 0,35 s nach dem Start (Server-Journal Lauf 1: `1797766891,32`); der Auftrag lag aber schon bereit. Die konstante Wartezeit ist deshalb **keine Zufallsstreuung und kein Serverfehler**, sondern liegt im Agenten nach dem Start. **Hypothese (nicht belegt):** `user-info` setzt die Sitzungsverbindung des Agenten voraus (`base_capabilities` meldet ohne `LINK` nur `heartbeat` und Leistungsaktionen); bis diese steht und die geänderten Fähigkeiten gemeldet sind, bleibt der Auftrag liegen. Methodische Einschränkung: Die Aufträge wurden direkt in der Datenbank angelegt, nicht über die API; ein Weckruf (`notify`) entfällt dabei, spielt hier aber keine Rolle, weil der Auftrag vor dem Start bereitlag. Aufträge ohne Sitzungsbezug (Leistungsaktionen) wurden nicht gemessen.
  **Hypothesenprüfung (20.12.2026, Gerät 3, ein Neustartzyklus, Fähigkeiten serverseitig im 0,25-s-Takt aus `agents.capabilities`, Client-Sockets und `/run/user` im 1-s-Takt):** Dienst gestoppt `1797767584,32`, gestartet `1797767594,36`.

  | Zeit nach Dienststart | Beobachtung |
  | --- | --- |
  | +0,6 s | Server sieht 9 Fähigkeiten ohne Sitzungsbezug (`heartbeat`, `internet-lock`, `logout`, `reboot`, `shutdown`, `agent-*`, `exam-close`, `cert-renew`); `user-info`, `message`, `screen-lock`, `input-lock`, `launch`, `open-url`, `screenshot` fehlen |
  | +2 s | Schülersitzung vorhanden (`/run/user/1001`), Sitzungs-Socket noch ohne Verbindung |
  | +7 s | Verbindung zum Sitzungs-Agenten steht (`session.sock`, 1 Verbindung) |
  | +25,7 s | Server erhält erst `live` (10 Fähigkeiten), 0,26 s später die vollständigen 18 mit `user-info` |

  Die Hypothese stimmte nur zum Teil, die Ursache liegt woanders: Eine zweite, feinere Messung (Fähigkeiten und `last_seen_at` im 0,2-s-Takt, Agent mit Zeitstempeln unter `systemd-run`) zeigte, dass der Sitzungs-Agent sich schon nach rund 2 bis 5 s verbindet, der Agent im Dienst nach dem ersten Takt (`+0,6 s`) aber 25 s lang nicht mehr meldet. Im nachgebauten Lauf ohne Sandbox meldete er die Sitzungsfähigkeiten dagegen nach 5,3 s (`session_pending=True`, Pausen 1,7/2,8 s, dann sofortige Folgemeldung). **Ursache:** Die Unit `schullinux-agent.service` läuft mit `ProtectHome=true`; dort ist `/run/user` unsichtbar (im Sandbox-Test bestätigt: `/run/user/1001` nicht vorhanden, `/run/systemd/users/1001` vorhanden). `student_session()` lieferte im Dienst deshalb immer `False`, der schnelle Startpfad aus dem 0.16.0-P0-Fix (`session_pending`, `quick_pause`) griff nie, und die Sitzungsfähigkeiten kamen erst mit der regulären 25-s-Meldung. Die Regressionstests des 0.16.0-Fixes ersetzten `student_session` durch eine Attrappe und konnten das nicht finden.
  Korrektur im Commit `b05446b` (Branch `fix/c17-007-delivered-at`, `client/schullinux-agent`): `student_session()` prüft zusätzlich `/run/systemd/users/<uid>` (logind-Zustand, nur während der Anmeldung vorhanden, in der Sandbox lesbar). Neue Tests `StudentSessionDetectionTest` (ohne die Korrektur schlägt der Logind-Fall fehl); `tests.test_agent_client` 60 Tests grün.
  **Praxisnachtest (20.12.2026, Gerät 3):** Korrigierte Agentendatei (SHA-256 `98fcfc31…adda5`, Version unverändert 0.9.0) direkt nach `/usr/local/libexec/schullinux-agent` eingespielt (Sicherung der Vorgängerdatei unter `/var/backups/agent-c17-007-20261220` auf dem Client; kein signiertes Update-Paket). Fünf Zyklen wie zuvor (Dienst stoppen, Auftrag `user-info` anlegen, Dienst starten):

  | Lauf | Dienststart | Zustellung | Latenz |
  | --- | --- | --- | --- |
  | 1 | 1797768961,37 | 1797768964 | ≈ 2,6 s |
  | 2 | 1797769061,47 | 1797769065 | ≈ 3,5 s |
  | 3 | 1797769161,56 | 1797769162 | ≈ 0,4 s |
  | 4 | 1797769261,70 | 1797769267 | ≈ 5,3 s |
  | 5 | 1797769361,04 | 1797769364 | ≈ 3,0 s |

  Alle fünf Aufträge genau einmal, `dispatched_at = delivered_at = ack_at`, nie vor dem Dienststart; größte Latenz 5,3 s (Auflösung von `delivered_at`: 1 s). Vorher 25,0 bis 25,3 s. **C17-007 Latenz: BESTANDEN (unter 10 s).** Auflage: Der Fix muss in ein signiertes Agentenpaket (Version-Anhebung nach Releaseprozess) übernommen und per zentralem Update auf die Geräte gebracht werden; Gerät 4 (0.7.2) wurde nicht verändert.
- Die Testaufträge (Anforderer `qa-retest`) und Hilfsdateien wurden vom Server entfernt.

### C17-005 – Wiederherstellungsauftrag mit widersprüchlichem Zustand

Ursache: Der Client meldet am Ende einer Wiederherstellung `state=restored` ohne Fehlertext; der Server wertete `restored` immer als Rückfall nach einem Fehler und trug `Fehlgeschlagen`/`failed` ein. Korrektur im Commit `99f51e2` (Branch `fix/c17-007-delivered-at`, `agent_update.py::apply_report`): Bei `kind='restore'` gilt `restored` als `success` mit leerem Fehlertext. Update-Aufträge bleiben unverändert (dort ist `restored` weiterhin ein Rückfall und zählt als Fehler).

- Einspielung am 20.12.2026 auf `/opt/schullinux/agent_update.py`, SHA-256 `1e9b54e7…3443`; Sicherung unter `/var/backups/c17-005-fix-20261220`; Dienst nach Neustart `active`.
- **Praxistest Gerät 3 (Agent 0.9.0, Sicherung `001797698161-0.7.2` auf dem Client):** Wiederherstellungslauf `77bd8a78…` für Gerät 3 angelegt (`1797766523`). Auftragszustand `waiting` → `rollback` (Zwischenzustand, Agent meldet bereits `0.7.2`) → nach rund 31 s `success` mit `error=''`, `error_code=''`; der Lauf endete `running`→erledigt ohne Fehlerzähler. Gerät 3 meldete danach `0.7.2`/`active`; Gerät 4 unverändert `0.7.2`/`active`.
- Vorher (Lauf `4dd16a09…`): `state=restored`, `error_code=failed`, `error=Fehlgeschlagen`. Nachher: `success` ohne Fehler. **BESTANDEN.**
- Gerät 3 läuft nach dem Test bewusst auf der wiederhergestellten Version `0.7.2` (Rückstufung ist der Zweck des Tests); beide Geräte sind damit wieder im Mischbetrieb mit Server 0.17.0. Testlauf und -auftrag (Anforderer `qa-retest`) wurden aus der Datenbank entfernt.

## Nachtrag 20.12.2026: Zertifikatserneuerung und Widerruf (Gerät 3)

Testumgebung: Debian-13-Testserver mit Async-Engine, Gerät 3 (Ubuntu 26.04.1, Agent 0.9.0, Gerätename `terra-test-01`). Zeiten in Unix-Sekunden. Zugriff der Prüfung über ein temporäres Administratorkonto (danach entfernt); der Widerruf erfolgte über die echte Verwaltungs-API.

| ID | Prüfung | Beobachtung | Ergebnis |
| --- | --- | --- | --- |
| P17-CERT-RENEW-01 | Erneuerung am echten Client mit verkürzter Gültigkeit | Ausgang: Zertifikat `e1209177…`, 822,9 Tage. Vorbereitung: für den vorhandenen Schlüssel von Gerät 3 ein 30-Tage-Zertifikat von der SchulLinux-CA signiert (`892ba86a…`, über `reenroll` aktiv gesetzt, altes widerrufen), auf dem Client installiert, `renew.json` auf „sofort fällig“ gesetzt, Agent gestartet (`1797769760`). Der Agent erzeugte einen neuen Schlüssel, beantragte das Nachfolgezertifikat, bestätigte es über eine neue TLS-Verbindung und tauschte das Paar: Journal `Zertifikat erneuert` 0,4 s nach dem Start. Server: `7f5db5dd…` `active` (825,0 Tage, Quelle `peer`, `renewed_from=892ba86a…`), `892ba86a…` `retiring`, `agents.certificate_fingerprint` auf den neuen Wert. Client: `client.crt` und `client.key` neu (gleicher Zeitstempel), keine `.new`-Reste, `renew.json` entfernt, Meldungen laufen weiter (`last_seen_at` alle ≈ 25 s). | BESTANDEN | Die Verkürzung wurde künstlich hergestellt (CA-Signatur außerhalb des Agentenprotokolls); alle Schritte der Erneuerung selbst liefen real. |
| P17-CERT-REVOKE-01 | Widerruf über die Verwaltungs-API (`POST /api/agents/revoke`) bei aktivem Kanal | `1797770216,63`: API 200, `revoked: 1`. Server: alle drei Zertifikate des Geräts `revoked` (auch das `retiring`), `agents.status=revoked`; Kanal in 0,32 s geschlossen (`Agent-Kanal … geschlossen` um `…216,95`); `last_seen_at` blieb stehen. Client: `Server nicht erreicht: Zertifikat ist nicht (mehr) zugelassen` 1,4 s nach dem Widerruf, danach keine Wiederholungsflut (eine Meldung in 120 s), Dienst bleibt `active`. | BESTANDEN | Unterbrochene Aufträge wurden wie vorgesehen abgebrochen. |
| P17-CERT-REENROLL-01 | Wiederanmeldung mit neuem 15-Minuten-Code (`POST /api/agents/tokens`) und `enroll` am Client | Nach Widerruf neuer Code, Agentenbefehl `enroll` gegen das Dashboard (`https://10.1.1.26:8443`, Fingerabdruck aus der Token-Antwort): `Registriert als Gerät 3.` Gerät 3 behielt ID und Raum. Server: neues Zertifikat `b6618da3…` `active`, die drei alten bleiben `revoked`, `agents.status=active`. Über den neuen Kanal wurde ein `user-info`-Auftrag zugestellt und bestätigt (`delivered_at = ack_at`, 22 s nach der Anmeldung in der Messung enthalten). Wiederholte Verwendung desselben Codes: `403 Registrierungscode ungültig, abgelaufen oder bereits verwendet`. | BESTANDEN | Ein Fehlversuch mit falschem Fingerabdruck (Port 8444) und ein Verbindungsabbruch am Agentenport verbrauchten den Code nicht; die Prüfung scheitert vor dem Senden. |

Aufräumen: temporäres Administratorkonto, seine Sitzungen, Testaufträge und Hilfsdateien auf dem Server entfernt; die auf dem Client gesicherten, bereits widerrufenen Zertifikats- und Schlüsseldateien wurden gelöscht (Schlüssel mit `shred`). Gerät 3 trägt nun die Identität `b6618da3…` (825 Tage gültig).

Beobachtungen und Auflagen:
- **P3 (Mischbetrieb/Betrieb):** Auf Gerät 3 ist weiterhin das Paket `schullinux-client` 0.13.2 installiert; dessen `schullinux-client-setup` kennt weder `--reenroll` noch `--repair` (Agent 0.9.0 wurde zentral nachgeliefert, das Paket nicht). Die Wiederanmeldung gelang daher nur über den Agentenbefehl `enroll`. Auflage: Betriebsanleitung für die Wiederanmeldung älterer Clients ergänzen oder das Paket aktualisieren.
- **P3 (Dokumentation):** Der `enroll`-Aufruf muss das Dashboard (8443) mit dessen Fingerabdruck verwenden; der Agentenport (8444) und der Fingerabdruck seines Zertifikats sind dafür falsch. Das ist im Dashboard-Text nicht erkennbar.

### Abbruchfälle der Erneuerung (Gerät 3, 20.12.2026)

Aufbau: Für jeden Fall stellte der Server ein 30-Tage-Zertifikat samt Wegwerfschlüssel für Gerät 3 aus (CA-Signatur, `reenroll`; die Sperrfrist von 24 h je Gerät wurde durch Rückdatieren früherer Antragszeilen umgangen), der Client erhielt Schlüssel und Zertifikat sowie `renew.json` mit „sofort fällig“. Prozessabbrüche wurden mit einem Wrapper erzeugt, der den unveränderten Agentencode (`/usr/local/libexec/schullinux-agent`, gleiche Sandbox wie der Dienst) lädt und an einer Stelle mit `os._exit(9)` beendet (entspricht `kill -9`; kein Stromausfall, keine echte Dateisystemunterbrechung). Danach wurde der **echte Dienst** gestartet und der Zustand geprüft.

| ID | Abbruchstelle | Zustand nach dem Abbruch | Ergebnis nach Dienststart | Ergebnis |
| --- | --- | --- | --- | --- |
| P17-CERT-ABORT-01 | Nach Antrag, vor der Bestätigung | Server: Nachfolger `pending`; Client: altes Paar, `client.crt.new`, `client.key.new`, `renew.json` mit Erneuerungs-ID | `Zertifikat erneuert` 0,2 s nach dem Start; Server: neu `active`, alt `retiring`; Client ohne Reste, neues Paar aktiv | BESTANDEN |
| P17-CERT-ABORT-02 | Vor dem Schreiben des neuen Zertifikats (nur Schlüssel und Protokoll gespeichert) | Server: `pending`; Client: `client.key.new`, `renew.json`, kein `client.crt.new` | Dienst beantragte mit demselben Schlüssel erneut (idempotent), Erneuerung in 0,3 s abgeschlossen | BESTANDEN |
| P17-CERT-ABORT-03 | Nach Bestätigung durch den Server, vor dem Austausch | Server: neu `active`, alt `retiring`; Client: noch altes Paar neben `.new` | Dienst bestätigte erneut (idempotent) und tauschte das Paar 0,2 s nach dem Start | BESTANDEN |
| P17-CERT-ABORT-04 | Mitten im Austausch (Schlüssel getauscht, Zertifikat noch alt) | Client: neuer Schlüssel + altes Zertifikat (Paar passt nicht), `client.crt.new` vorhanden | `finish_swap`/`load_pair` heilte den Zustand, `client.crt` ist das Nachfolgezertifikat, Gerät verbunden (`last_seen_at` aktuell); kein Log `Zertifikat erneuert` (stiller Heilpfad) | BESTANDEN |
| P17-CERT-NET-01 | Echter Netzausfall: `iptables` sperrt Port 8444 für 100 s, Erneuerung fällig | Während der Sperre: aktives Zertifikat unverändert, `client.key.new` liegt bereit, eine Fehlzeile je Versuch (`Zertifikatserneuerung: timed out`), keine Meldungsflut, Dienst `active` | 16 s nach Freigabe: `Zertifikat erneuert`, Server neu `active`; keine Reste | BESTANDEN |
| P17-CERT-SRV-01 | Neustart des Servers (`systemctl restart schullinux.service`) zwischen Antrag und Bestätigung, rund 5 min Abstand | `pending` überstand den Neustart (identisch vor und nach) | Bestätigung 0,17 s nach dem Dienststart, Erneuerung vollständig | BESTANDEN |
| P17-CERT-REVOKE-02 | Widerruf über die API, während ein Antrag `pending` ist | Alle Zertifikate des Geräts inklusive `pending` `revoked`, `agents.status=revoked` | Bestätigung mit dem neuen Paar: 403; der Agent verwirft `.new`, behält das alte (widerrufene) Paar, pausiert die Erneuerung 24 h (`retry_at`), eine Fehlzeile, Dienst bleibt aktiv; Gerät ist bis zur Neuanmeldung gesperrt. Neuanmeldung mit Code: `Registriert als Gerät 3`, neues Zertifikat `3f56890e…` aktiv | BESTANDEN |

Zusätzlich beobachtet: Ein zweiter Antrag mit anderem Schlüssel ersetzt einen offenen `pending` (der alte wurde mit Grund `replaced` widerrufen), wie im Vertrag beschrieben.

Grenzen der Prüfung: Die Abbrüche erfolgten als Prozessabbruch an definierten Stellen, nicht als Stromausfall oder Abbruch während des `fsync`. Der Netzausfall war nur in der Antragsphase echt; für die Bestätigungsphase wurde kein Netzabbruch getrennt erzeugt (die Bestätigung wurde nur nach Prozessabbruch und nach Serverneustart geprüft). Aufträge und Mischbetrieb wurden dabei nicht erneut gemessen.

Weiterhin **NICHT AUSGEFÜHRT** im Bereich Zertifikate: Absturz des Servers mitten in der Bestätigungstransaktion, Neustart des gesamten Clientrechners während der Erneuerung, Netzabbruch gezielt in der Bestätigungsphase, abgelaufenes Zertifikat mit Registrierungscode, Agent 0.8.0 gegen Server 0.17.0, Agent 0.9.0 gegen Server 0.16.0.

## Nachtrag 20.12.2026: Mischbetrieb Server 0.17.0 mit Agent 0.9.0 (Gerät 3) und Agent 0.7.2 (Gerät 4)

Beide Geräte: Ubuntu 26.04.1, Xubuntu-X11-Sitzung `schueler`, Async-Server. Die Aktionen liefen über die echte Lehrkraft-API (`POST /api/action`, `/api/screenshots`, `/api/internet-lock`) mit einem temporären Administratorkonto, jeweils gleichzeitig für beide Geräte. Gerät 4 blieb unverändert (Agent 0.7.2, Paket nicht angefasst); der Zugriff auf Gerät 4 war nur lesend.

| ID | Prüfung | Beobachtung | Ergebnis |
| --- | --- | --- | --- |
| P17-MIX-CAPS-01 | Anmeldung und Fähigkeiten | Gerät 4 (0.7.2) online mit 16 Fähigkeiten (u. a. `screen-lock`, `input-lock`, `message`, `launch`, `open-url`, `user-info`, `live`, `preview`, `screenshot`, `agent-update`, `agent-restore`), Gerät 3 (0.9.0) mit 18 (zusätzlich `cert-renew/1`, `exam-close/1`). Zertifikatsanzeige Gerät 4: `nicht unterstützt` (825 Tage, keine Erneuerung), Gerät 3: `ok`. Update-Übersicht: Gerät 4 `available` (0.7.2 → 0.9.0, `compat ok`), Gerät 3 `current`. | BESTANDEN |
| P17-MIX-ACT-01 | `benutzerinfo`, `nachricht`, `sperren` (30 s), `entsperren`, `eingaben_entsperren` je für beide Geräte gleichzeitig | Alle zehn Aufträge `success`, `executed=true` (ausgenommen `benutzerinfo`, dort keine Ausführungsmeldung). Latenz API → Ergebnis: Gerät 4 (Abfrage) 0,4 bis 0,5 s, Gerät 3 (Kanal) 0,9 s (Messauflösung 0,4 s). Gerät 4 hat erwartungsgemäß keinen `ack_at` (Poll-Pfad, `delivered_at` unverändert zum Versand), Gerät 3 `ack_at = delivered_at`. | BESTANDEN |
| P17-MIX-SHOT-01 | Bildschirmfotos für Gerät 3, 4 und beide (`/api/screenshots`) | HTTP 200, ZIP mit je einer PNG 1280×800 (3057 Byte) und `Ergebnis.json`, 0,2 bis 0,4 s. Beide Bilder sind byte-gleich groß und enthalten nur 51 verschiedene Bytewerte; der Bildinhalt (vermutlich leerer Testdesktop) wurde nicht visuell geprüft. | BESTANDEN mit Auflage (Inhalt am Gerät nicht gesichtet) |
| P17-MIX-NET-01 | Internetsperre setzen, Status, freigeben, Status für beide Geräte | Sperre `blocked: true` auf beiden, Freigabe `blocked: false`, `filter_running: true` auf beiden. | BESTANDEN |
| P17-MIX-RESTART-01 | Neustart des Servers (`systemctl restart schullinux.service`) mit beiden Agenten online | Beide Geräte meldeten sich innerhalb von 0,6 s wieder (Gerät 4 per Abfrage, Gerät 3 per neuem Kanal). Danach `benutzerinfo` für beide: `success` nach 5,3 s ab Anlage (beide gleich, ein Zeitfenster nach dem Start), `nachricht` 0,5 s (Gerät 4) und 0,9 s (Gerät 3). | BESTANDEN |
| P17-MIX-INPUT-01 | Eingabesperre (`eingaben_sperren`, 30 s) für beide Geräte | Auf **beiden** Geräten `failed`, `executed=false`, Fehler `Eingabe konnte nicht gesperrt werden`, obwohl `input-lock` als Fähigkeit gemeldet wird. `eingaben_entsperren` lief erfolgreich. | NICHT BESTANDEN |

**Befund C17-008 (P2, Nicht-Mischbetriebsfehler; Ursache und Korrektur siehe unten, „C17-008 – Ursache, Korrektur und Nachweis“):** Die Eingabesperre scheitert auf Agent 0.7.2 und 0.9.0 gleichermaßen unter Xubuntu/X11 (`loginctl`: Typ `x11`). Der Szenariopunkt B5 der Abnahme 0.12.0 war „NICHT GETESTET“; die Funktion wurde offenbar nie praktisch abgenommen, es handelt sich also nicht um eine Regression von 0.17.0, aber um eine beworbene Unterrichtsfunktion, die auf den Testgeräten nicht arbeitet, obwohl die Fähigkeit gemeldet wird. Das Sitzungs-Agentenprotokoll liefert keinen Fehlertext (`log()` des Sitzungs-Agenten ist weder im Journal des Kontos `schueler` noch sonst auffindbar). Korrekturauftrag für Claude: (1) Ursache des fehlgeschlagenen `Seat.grab` im Sitzungs-Agenten ermitteln (Eingabefenster/`self.notice` nicht sichtbar oder nicht gemappt, Rückgabestatus des Grabs ins Journal), (2) die Fähigkeit `input-lock` nur melden, wenn der Grab tatsächlich möglich ist, (3) Regressionstest und Praxisnachweis am Testclient.

Aufräumen: Administratorkonto, Sitzungen, Testaufträge und Hilfsdateien entfernt; Bildschirm und Internet sind freigegeben, die Eingabesperre wurde nie wirksam.

Nicht ausgeführt im Mischbetrieb: Live-Ansicht und Fernsteuerung gegen Agent 0.7.2, Prüfungsabschluss und Abgabe-Abschluss mit Agent 0.7.2 (Gerät 4 meldet kein `exam-close/1`; das Verhalten des Servers bei einer Prüfung mit gemischten Agenten ist praktisch **ungeprüft** und stellt ein Risiko dar), Datei- und Transferfunktionen mit Agent 0.7.2, Update von Gerät 4 von 0.7.2 auf 0.9.0 und Rücksicherung, Agent 0.8.0, Server 0.16.0 mit Agent 0.9.0.

## Nachtrag 20.12.2026: Prüfungsabschluss im Mischbetrieb (Gerät 3 mit `exam-close/1`, Gerät 4 ohne)

Aufbau: Server 0.17.0, Gerät 3 (Agent 0.9.0, schreibt `.manifest.json`), Gerät 4 (Agent 0.7.2, kein Manifest, keine Fähigkeit `exam-close/1`). Je Gerät eine Testabgabe im Abgabeordner (`/home/schueler/Abgabe`), Prüfung „QA Mischbetrieb“ über `POST /api/exams` mit beiden Geräten, Ende mit `collect` und `lock` über `POST /api/exams/<id>/end`. Alles über die echte Lehrkraft-API mit einem temporären Administratorkonto.

**Vorbedingungen, die erst hergestellt werden mussten (Testumgebung, kein Produktfehler):**

1. `transfer.json` des Testservers zeigte auf `/etc/schullinux/transfer_ed25519` und `transfer_known_hosts` (beide `root:root 0600`). Der Dienst läuft als `schullinux` und kann sie nicht lesen. Folge: SFTP scheiterte für beide Geräte mit „Host key verification failed / Connection closed“.
2. Gerät 3 erlaubte nur den Root-Schlüssel des Servers, Gerät 4 nur den Dienstschlüssel `schullinux`. Die known_hosts-Datei des Dienstnutzers kannte beide Geräte bereits.
3. Auf beiden Clients fehlte `/home/schueler/Unterricht` (Gerät 4: `schullinux-transfer-sync.service` im Zustand `failed`). Verzeichnisse `Unterricht` und `Abgabe` angelegt.

Korrektur nur an der Testumgebung (mit Sicherung `*.bak-qa`): `transfer.json` auf die vom Installer (`deployment/server/transfer-key.sh`) vorgesehenen Pfade `/var/lib/schullinux/ssh/id_ed25519` und `known_hosts` umgestellt; auf Gerät 3 den Dienstschlüssel zusätzlich in `/etc/ssh/authorized_keys/slmc-transfer` eingetragen. Die bei der Fehlersuche veränderte `transfer_known_hosts` wurde aus der Sicherung wiederhergestellt.

| ID | Prüfung | Beobachtung | Ergebnis |
| --- | --- | --- | --- |
| P17-EXAM-MIX-01 | Prüfungsende mit Einsammeln und Sperre, Gerät 3 und 4 | HTTP 200 nach 22,7 s. Aufträge: `nachricht` und `screen-lock` auf beiden `success`; `abgabe-abschluss` nur für Gerät 3 (`success`), für Gerät 4 kein Auftrag (Fähigkeit fehlt). Abschluss `partial`, Zusammenfassung `ok 1, unverifiziert 1, fehler 0`. Gerät 3: `ok`, Methode `abschluss-id`. Gerät 4: `unverifiziert`, Methode `zeit`, Hinweis „Ohne Abschluss-ID nur zeitlich geprüft; Kein Manifest vorhanden“. Gerät 4 wird nie als vollständig geführt. | BESTANDEN |
| P17-EXAM-MIX-02 | Archivinhalt | ZIP enthält `Terra-Test-02-3/qa-abgabe.txt` (44 B), `Terra-Test-1-4/qa-abgabe.txt` (44 B) und die ältere `abgabe-test.txt` von Gerät 4 (30 B); Inhalte stimmen mit den Originalen überein. | BESTANDEN |
| P17-EXAM-MIX-03 | Archiv bestätigen ohne Download (`archive-confirm`) | HTTP 200, `confirmed_by` gesetzt, `archive_confirmed: true`. | BESTANDEN |
| P17-EXAM-MIX-04 | Erneutes Einsammeln (`closure/recollect`) | Ohne Geräteangabe: Versuch 2 nur für das unverifizierte Gerät 4, Gerät 3 bleibt `ok` mit Versuch 1; ausdrücklich nur Gerät 3: HTTP 400 „Alle gewählten Geräte sind bereits gesichert“ (kein Überschreiben). Versuch 3 analog. Je Versuch ein neues Archiv, das vorherige bleibt erhalten (3 Archive). Gerät 4 bleibt dauerhaft `unverifiziert`, weil ohne Manifest keine Vollständigkeit bewiesen werden kann. | BESTANDEN |
| P17-EXAM-MIX-05 | Sperre wirksam | Beide `screen-lock`-Aufträge `success`. Die sichtbare Sperre wurde nicht per Bildschirmfoto belegt. Danach `entsperren` für beide ausgelöst. | TEILWEISE (Wirkung nicht visuell belegt) |
| P17-EXAM-MIX-06 | Fehlerfall: SFTP von Server zu beiden Geräten nicht möglich (Ausgangslage vor den Korrekturen der Testumgebung) | Beide Geräte `fehler` („Connection closed“), Abschluss `partial`, trotzdem Archiv mit 0 Dateien (22-Byte-ZIP) und Prüfung auf `ended` gesetzt; Wiederholung (Versuch 2) lieferte dasselbe. Das Ergebnis ist in `closure` korrekt als `fehler` sichtbar, nichts wird als gesichert ausgegeben; erneutes Einsammeln bleibt möglich. | BESTANDEN mit Anmerkung C17-009 |

**Anmerkung C17-009 (P3):** Scheitert der Abruf bei allen Geräten, entsteht ein leeres Archiv und die Prüfung wechselt auf `ended`, obwohl nichts gesichert ist. Das Konzept sieht für Fehler vor dem Archiv „Prüfung bleibt running“ vor. Die Daten sind nicht gefährdet (Abgaben bleiben auf den Geräten, Abschlussansicht zeigt `fehler`, Löschen setzt Bestätigung voraus), aber die Prüfungsliste kann den Eindruck „beendet“ erwecken. Korrekturauftrag: Archiv erst anlegen, wenn mindestens ein Gerät Dateien geliefert hat, sonst Abschluss `failed` und Prüfung `running` lassen; Test dafür.

**Anmerkung C17-010 (P3, Installation/Diagnose):** Der Installer behält eine vorhandene `transfer.json` ohne Prüfung bei („Bestehende transfer.json beibehalten; Pfade prüfen“). Zeigt sie auf für den Dienst unlesbare Dateien, meldet der Server nur „Connection closed“ beim Prüfungsende. Korrekturauftrag: Gesundheitsprüfung des Dienstes soll Lesbarkeit der Schlüssel- und known_hosts-Datei für den Dienstnutzer prüfen und das im Dashboard benennen, bevor eine Prüfung beendet wird.

Aufräumen: temporäres Administratorkonto, Hilfsverzeichnis `/root/qa` und die Testabgaben auf den Clients und im Chroot entfernt; die angelegten Prüfungen „QA Mischbetrieb“ (2) und ihre Archive bleiben als Testdaten im Server (Aufbewahrungsfrist wirkt). Bewusst beibehalten: korrigierte `transfer.json` (Sicherung `transfer.json.bak-qa`) und der zusätzliche Schlüssel auf Gerät 3 (Sicherung `slmc-transfer.bak-qa`). Gerät 3 und 4 wurden entsperrt.

Weiterhin **NICHT AUSGEFÜHRT** im Mischbetrieb: Live-Ansicht und Fernsteuerung gegen Agent 0.7.2, Update von Gerät 4 auf 0.9.0 mit Rückstufung, Agent 0.8.0 gegen Server 0.17.0, Agent 0.9.0 gegen Server 0.16.0; Prüfungsende mit Verteilung von Dateien (`file_ids`), automatisches Ende (`auto_end`), Prüfung bei Serverneustart während des Einsammelns.

## Nachtrag 20.12.2026: Agentenupdate und Rückstufung auf Gerät 4 (0.7.2 → 0.9.0 → 0.7.2)

Gerät 4 (10.1.1.195, Agent 0.7.2, Abfragepfad) über die zentrale Update-Logik des Servers (`agent_update.create_run`, Art `update` Zielversion `0.9.0`, danach Art `restore`), signiertes Paket des Servers, keine Handinstallation auf dem Client.

| ID | Prüfung | Beobachtung | Ergebnis |
| --- | --- | --- | --- |
| P17-UPD-4-01 | Update 0.7.2 → 0.9.0 | Zustände `waiting` → `downloading` (nach 3 s) → `checking` (Agent meldet bereits 0.9.0) → `success` nach 30 s, `error=''`, `error_code=''`; Dienst `schullinux-agent` nach Neustart `active`, Agent in der Datenbank `0.9.0`/`active`. Der Dienst wurde kontrolliert neu gestartet (journald: Stopping/Started). | BESTANDEN |
| P17-UPD-4-02 | Rückstufung (Art `restore`) | `waiting` → `rollback` (Agent meldet nach 6 s `0.7.2`) → `success` nach 33 s, ohne Fehlertext (bestätigt die Korrektur C17-005 auch für ein Gerät, das nie ein Update über den Kanal hatte); Client-Datei `VERSION = "0.7.2"`, Dienst `active`, Agent `0.7.2`/`active`. | BESTANDEN |
| P17-UPD-4-03 | Zertifikat und Konfiguration bleiben erhalten | Nach beiden Schritten unverändert vorhanden: `agent.json`, `ca.crt`, `client.crt`, `client.key`, `enrollment.json`; Gerät blieb ohne neue Registrierung online. | BESTANDEN |

Nicht geprüft: Fehlerpfad (fehlgeschlagene Gesundheitsprüfung nach dem Update mit automatischem Rückfall, manipuliertes Paket, Abbruch des Downloads, Netzausfall während des Updates), Update von Gerät 4 über Kanal-Fähigkeit `agent-update` (0.7.2 nutzt den Abfragepfad), Funktion der 0.9.0-Teilfunktionen auf Gerät 4 nach dem Update (z. B. Zertifikatserneuerung, Prüfungsabschluss mit Manifest), Paket-SHA-256 des wiederhergestellten 0.7.2 gegen das Original.

Aufräumen: beide Läufe samt Aufträgen aus der Datenbank entfernt, Hilfsverzeichnis auf dem Server entfernt. Endzustand: Gerät 3 Agent 0.9.0 (mit handinstalliertem C17-007-Patch), Gerät 4 Agent 0.7.2.

## Nachtrag 20.12.2026: Fehlerpfade des Agentenupdates (Gerät 4, Agent 0.7.2 → 0.9.0)

Aufbau: Gerät 4 (Agent 0.7.2), zentrale Update-Läufe des Servers (`agent_update.create_run`). Manipulation durch Änderung einzelner Dateien im Paketordner `agent-packages/0.9.0` des Testservers (Original gesichert, danach wiederhergestellt und per SHA-256 verglichen), Netzabbruch durch eine temporäre nftables-Regel auf dem Client (Ausgang zu 10.1.1.26:8444), Prozessabbruch per `systemctl kill -s KILL`. Alle Fälle über die echte Update-Logik; keine Änderung am Client-Code.

| ID | Prüfung | Beobachtung | Ergebnis |
| --- | --- | --- | --- |
| P17-UPD-F-01 | `package.tar.gz` manipuliert (Byte mitten im komprimierten Strom) | Auftrag `installing` → nach 30 s `failed`, Code `checksum`, „Prüfsumme stimmt nicht: schullinux-internet“. Agent bleibt 0.7.2, Dienst `active`, keine Installation. (Ein erster Versuch, nur das letzte Byte des gzip-Trailers zu ändern, wurde erwartungsgemäß installiert: der Inhalt ist über die Prüfsummen der einzelnen Dateien im signierten Manifest gesichert, nicht über die Behälterdatei. Testannahme war falsch, kein Befund.) | BESTANDEN |
| P17-UPD-F-02 | `manifest.sig` manipuliert | Nach 3 s `failed`, Code `signature`, „Signatur stimmt mit keinem vertrauenswürdigen Schlüssel überein“. Agent unverändert. | BESTANDEN |
| P17-UPD-F-03 | `manifest.json` manipuliert | Server liefert die Datei nicht aus (Hashprüfung gegen die freigegebene Version), Agent: `failed`, „Download abgelehnt (HTTP 404)“ nach 6 s. Agent unverändert. | BESTANDEN |
| P17-UPD-F-04 | Neuer Agent meldet sich nicht (Netz zum Server nach der Installation gesperrt, 170 s) | `installing` → `checking`; nach 121 s (Frist 120 s) `rollback`, alte Version 0.7.2 wiederhergestellt, Dienst `active`. Der Server zeigt den Rückfall mit Code `health` („Der neue Agent hat sich nicht rechtzeitig und fehlerfrei gemeldet“); nach Aufhebung der Sperre `restored` (Lauf als Fehlschlag gewertet, nicht als Erfolg). Der Abschluss `restored` erscheint erst, nachdem das Netz wieder da ist, weil auch der alte Agent ≥ 0.7.0 seine Gesundheit nur nach erfolgreicher Meldung bestätigt (Dauer des Rollbacks hier rund 120 s). | BESTANDEN |
| P17-UPD-F-05 | Gerät beim Anlegen des Laufs offline (Dienst gestoppt, Start per Zeitgeber nach 120 s) | Auftrag wartete (`waiting`), keine Zustellung ins Leere; nach der Rückkehr des Agenten nach rund 51 s Installation und `success`. | BESTANDEN |
| P17-UPD-F-06 | Agentenprozess während der Installation hart beendet (`SIGKILL` 1 s nach Austausch der Datei) | systemd startet den Dienst neu, Gesundheitsprüfung erfolgreich, Zustand `success`, Version 0.9.0, Dienst nach 12 s wieder `active`. | BESTANDEN |
| P17-UPD-F-07 | Neues, gültiges Update nach einem gescheiterten Update (Fall F-01, ohne Neustart des Agenten) | Auftrag bleibt auf dem Server `downloading`; der Agent beginnt ihn nicht (über 3 Minuten beobachtet). Nach `systemctl restart schullinux-agent` wird derselbe Auftrag erneut zugestellt und endet nach rund 3 Minuten `success`. | **NICHT BESTANDEN – Befund C17-011** |

**Befund C17-011 (P2): Agent nimmt nach einem nach der Übergabe gescheiterten Update keine weiteren Updateaufträge an, bis er neu gestartet wird.**
Ursache laut Quelltext (`client/schullinux-agent`, `start_update`/`run_update`, Stand 0.9.0 identisch mit 0.7.2): Nach der Übergabe an den Updatehelfer setzt der Agent den eigenen Zustand `UPDATE["state"]="installing"` und liest den weiteren Verlauf nur noch aus der Statusdatei des Updaters. Scheitert der Updater, ohne dass der Agent neu startet (Prüfsumme, Signatur, Rückstufungsschutz, Kompatibilität, Speicherplatz), bleibt der Hauptspeicherzustand dauerhaft `installing`; `start_update` bricht dann für jeden neuen Auftrag still ab („läuft schon“). Folge: Eine Verteilung an Geräte, bei denen zuvor ein Update scheiterte, bleibt im Zustand `downloading` hängen, bis der Server nach mehrfacher erneuter Zustellung aufgibt (`no-response`) oder die Laufzeit endet; erst ein Dienstneustart behebt es. Für die Lehrkraft sieht das aus wie ein hängendes Gerät. Auf einem Gerät mit Agent 0.9.0 wurde das nicht praktisch nachgestellt (gleicher Quelltext).
Korrekturauftrag: In `update_report()` oder beim Lesen der Statusdatei den Hauptspeicherzustand zurücksetzen, sobald die Statusdatei für denselben Auftrag einen Endzustand (`failed`, `restored`, `success`) zeigt; zusätzlich `start_update` nur dann blockieren, wenn die Statusdatei tatsächlich einen laufenden Zustand dieses oder eines anderen Auftrags zeigt. Regressionstest: Auftrag A scheitert nach der Übergabe, Auftrag B wird anschließend begonnen. Praxisnachweis auf Gerät 4 (0.7.2 → neue Agentenversion) und Gerät 3.

### C17-011 – Korrektur und Nachweis (20.12.2026)

Korrektur im Commit `f52c727` (Branch `fix/c17-007-delivered-at`, nicht gepusht), `client/schullinux-agent`: Neue Funktion `settle_update()` führt den Hauptspeicherzustand nach der Übergabe nach, sobald die Statusdatei des Updaters für denselben Auftrag einen Endzustand (`success`, `failed`, `restored`) zeigt; sie läuft vor jeder Meldung (`update_report`) und vor der Annahme eines neuen Auftrags (`start_update`). Ein Updater, der nie einen Zustand schreibt, blockiert höchstens 1800 s (danach `failed`, Code `no-status`). Ein noch laufender Updater und der Zustand eines anderen Auftrags blockieren weiterhin.

- **Regressionstests** (`tests/test_agent_update_client.py::FollowUpTest`, 6 Fälle): Folgeauftrag nach gescheiterter Übergabe wird angenommen; das Ergebnis des ersten Auftrags wird weiter gemeldet; laufender Updater blockiert; fremde Statusdatei gibt nicht frei; Zeitgrenze; `success` und `restored` geben frei. Ohne die Korrektur schlagen 4 davon fehl (3 Fehler, 1 Ausnahme), mit Korrektur laufen alle 25 Tests der Datei durch.
- **Praxisnachweis Gerät 4:** Der Agent 0.7.2 (Originaldatei SHA-256 `f0cb2c2a…`) wurde vorübergehend durch dieselbe Datei mit der Korrektur ersetzt (Sicherung auf dem Client, danach zurückgespielt). Ablauf wie bei P17-UPD-F-01/-07: manipuliertes `package.tar.gz` → `failed`, Code `checksum` nach 30 s; **ohne Neustart des Agenten** sofort danach ein gültiges Update → `waiting` → `checking` (3 s) → `success` nach 30 s, Version 0.9.0. Vorher blieb derselbe Ablauf über 3 Minuten in `downloading` hängen. **BESTANDEN.**
- Anschließend Rückstufung (`restore`, `success`), die Originaldatei 0.7.2 wieder eingespielt (SHA-256 geprüft), Dienst `active`; QA-Läufe entfernt, Paketordner auf dem Server unverändert.
- **Offen:** Die Korrektur steckt noch nicht in einem signierten Agentenpaket (`agent-packages/0.9.0` entspricht nicht mehr `client/schullinux-agent`; deshalb schlagen `tests.test_clientpkg.SignedPackagesTest.test_committed_agent_package_and_deb_verify` und `tests.test_release_keys.ReleaseKeyTest.test_release_check_flags_the_current_package_signed_with_the_dev_key` im Lauf von `scripts/test.sh` fehl, sie meldeten schon seit den früheren Agentenkorrekturen „Paket neu bauen“). Paketbau mit Versionserhöhung und Signatur nach dem Releaseverfahren, danach Nachweis auf Gerät 3 (0.9.0-Linie) über die zentrale Verteilung. Auf Gerät 3 und in einem Paket wurde C17-011 bisher nicht praktisch nachgewiesen.

Nicht geprüft: Rückstufungsschutz (`downgrade`, Floor), Kompatibilitätsverletzung (`min_server`/`max_server`/`min_agent`), voller Datenträger, Stromausfall während der Installation, Neustart des gesamten Clients während `checking`, widerrufener Signaturschlüssel, mehrere Geräte gleichzeitig mit Anhalten bei gehäuften Fehlern (`STOP_FAILURES`), manipulierte Sicherung beim Rollback.

Aufräumen: alle QA-Läufe und -Aufträge (13, Anforderer `qa-retest`) entfernt, Paketordner auf dem Server wieder identisch mit dem Original, nftables-Tabelle, Hilfsskripte und Zeitgeber auf Gerät 4 entfernt. Endzustand: Gerät 3 Agent 0.9.0, Gerät 4 Agent 0.7.2.

### C17-008 – Ursache, Korrektur und Nachweis (20.12.2026)

**Ursache:** Auf beiden Testgeräten lief der Bildschirmschoner `xfce4-screensaver` im aktiven Zustand (VMs seit Stunden ohne Eingabe). Ein aktiver Bildschirmschoner hält Tastatur und Zeiger per X11-Grab. Der Grab des Session-Agenten (`Gdk.Seat.grab`) lieferte deshalb `ALREADY_GRABBED`; der Agent wertete jeden Status außer `SUCCESS` als „Eingabe konnte nicht gesperrt werden“ und schrieb nichts ins Journal. Die Annahme „Wayland/X11-Unterschied“ trifft nicht zu. Beleg mit einem Testprogramm als Sitzungsbenutzer (eigenes Fenster, `seat.grab`): Bildschirmschoner nicht gestartet oder inaktiv → Status 0 (`SUCCESS`); `xfce4-screensaver-command --activate` → Status 1 (`ALREADY_GRABBED`, Tastatur und Zeiger einzeln ebenfalls); `--deactivate` → wieder 0. Dasselbe Verhalten auf Gerät 3 und Gerät 4.

**Korrektur** (Commit `1c4336e`, Branch `fix/c17-007-delivered-at`, nicht gepusht), `client/schullinux-session-agent`:
- Bei `ALREADY_GRABBED` beendet die Oberfläche einmal einen aktiven Bildschirmschoner (`xfce4-screensaver-command --deactivate`, ohne Shell, 3 s Frist; ein Sperrbildschirm mit Anmeldung bleibt bestehen) und versucht den Grab nach 0,3 s erneut.
- Scheitert er weiter, steht der Grund in der Antwort („… Tastatur und Zeiger werden von einem anderen Programm gehalten (z. B. Sperrbildschirm)“) und der Status im Journal (`Eingabe-Grab nicht möglich: Status …`).
- Der Sperrfensterpfad (`screen-lock`) nutzt denselben Grab und profitiert ebenfalls.
- Regressionstests: 6 neue Tests (`tests/test_session_agent.py`: `ScreensaverGrabTest`, `test_a_foreign_grab_is_named_in_the_error`); ohne Korrektur 1 Fehler und 5 Ausnahmen, mit Korrektur laufen alle 121 Tests der Datei durch.

**Praxisnachweis Gerät 3** (Agent 0.9.0, Session-Agent mit Korrektur, Original gesichert):
| Schritt | Ergebnis |
| --- | --- |
| Bildschirmschoner aktiv, `eingaben_sperren` mit altem Session-Agenten | `failed`, „Eingabe konnte nicht gesperrt werden“ (Fehlerbild reproduziert) |
| Bildschirmschoner aktiv („Der Bildschirmschoner ist aktiv“), `eingaben_sperren` 300 s mit Korrektur | `success`, `executed=true` in 0,9 s |
| Während der Sperre | Bildschirmschoner „inaktiv“; ein Testfenster kann Tastatur und Zeiger nicht greifen (Status 1, `ALREADY_GRABBED`): die Sperre hält Tastatur und Zeiger |
| `eingaben_entsperren` | `success`; der Bildschirmschoner wurde nach dem Entsperren durch den Leerlauf wieder aktiv (erwartet) |
**BESTANDEN** für die Ursache „aktiver Bildschirmschoner“. Nicht nachgewiesen: Sperre bei anderen Haltern des Grabs (z. B. aktiver Sperrbildschirm mit Anmeldung), Wirkung an einem echten Bildschirm (Tastenanschläge am Gerät), Gerät 4 mit Korrektur, Session-Agent in einem signierten Agentenpaket (die Korrektur liegt in `client/`, `agent-packages/0.9.0` entspricht nicht mehr dem Stand, vgl. C17-011).

Aufräumen und Nebenwirkung: Der laufende Session-Agent auf Gerät 3 war beim Test beendet und manuell als Sitzungsbenutzer neu gestartet worden (Autostart startet ihn nur bei der Anmeldung); die Originaldatei wurde zurückgespielt, ein Session-Agent läuft wieder. Auf Gerät 4 waren für die Ursachensuche vorübergehend `xfce4-screensaver`, `VBoxClient`, der Session-Agent und der Agentendienst beendet; alle wurden wieder gestartet (Dienst `active`, `benutzerinfo` auf beiden Geräten `success`). Das QA-Konto und die Hilfsdateien sind entfernt.

## Nachtrag 20.12.2026: Restliche Mischbetriebsfälle (Live-Ansicht/Fernsteuerung mit 0.7.2, Agent 0.8.0, Server 0.16.0)

Alle Aktionen über die echte Lehrkraftoberfläche (Dashboard im Browser, https://10.1.1.26:8443, temporäres Administratorkonto) oder die Lehrkraft-API. Bildschirmfotos der Oberfläche liegen nur lokal beim Prüfer (nicht im Repository).

**Korrektur einer früheren Aussage:** Die im Mischbetrieb erzeugten Bildschirmfotos (PNG 1280×800, 3057 Byte, 51 Bytewerte) waren schwarz: Auf beiden Testgeräten war der Bildschirmschoner aktiv (vgl. C17-008). Mit beendetem Bildschirmschoner zeigen Vorschau und Live-Ansicht den Xubuntu-Desktop. Der Befund „Bildinhalt nicht gesichtet“ ist damit geklärt, kein Fehler.

| ID | Prüfung | Beobachtung | Ergebnis |
| --- | --- | --- | --- |
| P17-MIX-LIVE-01 | Bewegte Vorschau und Live-Ansicht für Gerät 4 (Agent 0.7.2) und Gerät 3 (0.9.0) im Dashboard (Server 0.17.0) | Beide Kacheln „Live“ mit Desktopbild (WebRTC), `POST /api/live-sessions/…` je Kachel alle 15 s mit HTTP 200; Einzelansicht Gerät 4 nach wenigen Sekunden mit Bild und Schülerhinweis „Dein Bildschirm wird angesehen“. | BESTANDEN |
| P17-MIX-CTRL-01 | Fernsteuerung Gerät 4 (Agent 0.7.2; freigeschaltet über `/etc/schullinux-remote-control`, danach wieder entfernt) | Fähigkeit `control` erscheint nach wenigen Sekunden; „Fernsteuern“ → Bestätigung → „Du steuerst Terra-Test-1“ (Zähler 4:48); Rechtsklick im Videobild öffnet auf dem Gerät das Desktop-Kontextmenü (Bild bestätigt); Hinweis „Dein Gerät wird ferngesteuert“ sichtbar (im Bild als großes rotes Rechteck statt schmaler Leiste, rein optisch, P3); „Steuerung beenden“ beendet sauber. Ein erster Versuch endete nach rund zwei Minuten durch den Wächter „2 Minuten ohne Eingabe“; Bildschirmschoner schwärzte das Bild, nach Beenden des Schoners Wiederholung ok. | BESTANDEN |
| P17-MIX-A08-01 | Agent 0.8.0 (zentrales Update von Gerät 4, 0.7.2 → 0.8.0, `success` in 15 s) gegen Server 0.17.0 | Nach dem Update meldet der Agent zunächst nur 8 Fähigkeiten (`agent-restore`, `agent-update`, `heartbeat`, `internet-lock`, `live`, `logout`, `reboot`, `shutdown`); `benutzerinfo`, `nachricht`, `sperren`, `eingaben_sperren` werden mit `agent-unsupported` abgewiesen. Nach einiger Zeit (nicht genau gemessen, über eine Minute) meldet er 16 Fähigkeiten; dann `benutzerinfo`, `nachricht`, `sperren`, `entsperren`, `eingaben_sperren`, `eingaben_entsperren` alle `success` in 0,8 bis 0,9 s. Dieselbe Ursache wie die späte Fähigkeitsmeldung unter C17-007 (Schülersitzung unter `ProtectHome` nicht erkannt); die Korrektur steckt nicht in den signierten Paketen 0.8.0 und 0.9.0. | TEILWEISE (Funktion nach Anlaufzeit gegeben, Lehrkraftaktionen in der Anlaufzeit nicht verfügbar) |
| P17-MIX-A09-01 | Agent 0.9.0 aus dem signierten Paket (Gerät 4) | Update 0.8.0 → 0.9.0 `success`; kurz danach 17 Fähigkeiten; Rückstufung auf 0.8.0 `success`. Eine zweite Rückstufung scheitert mit `no-backup` („Keine Sicherung vorhanden“): jede Rückstufung verbraucht die Sicherung, es gibt nur eine Stufe. | BESTANDEN mit Anmerkung C17-012 |
| P17-MIX-S016-01 | Server **0.16.0** (Tag `v0.16.0`, ohne Tests und Dokumente, auf dem Testserver anstelle von 0.17.0, Datenbank vorher gesichert) mit Agent 0.9.0 (Gerät 3) und 0.8.0 (Gerät 4) | Dienst startet ohne Fehler auf der migrierten 0.17.0-Datenbank. Beide Agenten melden sich innerhalb von 13 s; Agent 0.9.0 verzichtet selbsttätig auf die 0.17.0-Fähigkeiten (`cert-renew/1`, `exam-close/1`), je 16 Fähigkeiten. `benutzerinfo`, `nachricht`, `sperren`, `entsperren`, `eingaben_entsperren` auf beiden Geräten `success` (0,4 bis 0,9 s), `eingaben_sperren` auf Gerät 4 `success`, auf Gerät 3 `failed` (dort läuft die Originaldatei ohne C17-008-Korrektur bei aktivem Bildschirmschoner). Vorschau im Dashboard funktioniert. | BESTANDEN |
| P17-MIX-S016-02 | Prüfungsende mit Einsammeln und Sperre unter Server 0.16.0 (Gerät 3 Agent 0.9.0 mit Manifest, Gerät 4 ohne) | Dauer 91,5 s (Manifestwartezeit 90 s). Gerät 3: `unvollständig`, „Manifest wurde nach dem Prüfungsende nicht erneuert“; Gerät 4: `unverifiziert`, „Kein Manifest vorhanden“. Die Datei wurde bei beiden eingesammelt, nichts wird fälschlich als „ok“ gemeldet; `closure` gibt es unter 0.16.0 nicht (404). Ob ein Client der 0.16-Linie hier `ok` liefert, wurde nicht geprüft; die Ursache (Zeitpunkt der Manifesterneuerung gegenüber dem Synchronisationszeitgeber) nicht abschließend geklärt. | TEILWEISE |
| P17-MIX-S016-03 | Rückkehr zu Server 0.17.0 | Verzeichnisse getauscht (Originalverzeichnis samt eingespielten Korrekturen unverändert, Prüfsumme geprüft), Dienst `active`, `pragma integrity_check` ok, die 5 Prüfungsabschlüsse bleiben erhalten, kein Traceback im Journal, Aktionen weiter erfolgreich. Gerät 3 meldete danach noch 16 statt 18 Fähigkeiten, weil der Agent nach dem älteren Server eine Stunde lang ohne die neuen Fähigkeiten sendet (`SLASH_BLOCK`); nach Neustart des Agenten 18. | BESTANDEN mit Anmerkung C17-013 |

**Anmerkung C17-012 (P3, Rückstufung):** Nach dem zweiten Update in Folge steht nur eine Sicherung zur Verfügung; jede erfolgreiche oder erneute Rückstufung löscht sie. Ein Gerät, das zweimal zentral aktualisiert wurde, kommt über `restore` nur eine Version zurück. Gerät 4 blieb deshalb nach den Tests auf Agent 0.8.0 statt auf 0.7.2 (Testumgebung geändert, kein Datenverlust). Dokumentation und Dashboard sollten die Einstufigkeit nennen.

**Anmerkung C17-013 (P3, Mischbetrieb nach Serverwechsel):** Nach einem Wechsel auf einen älteren Server und zurück bleibt ein Agent bis zu eine Stunde (oder bis zum Neustart) ohne `cert-renew/1` und `exam-close/1`. Ein Prüfungsende in dieser Zeit wird für dieses Gerät nur zeitlich geprüft (`unverifiziert`). Vorschlag: Sperre nach erfolgreicher Meldung mit dem neuen Format früher aufheben oder die Sperrdauer verkürzen.

**Anmerkung (P3, Oberfläche):** Im Dashboard-Kopf steht auch unter 0.17.0 und 0.16.0 „Management Center 0.15.0“ (`static/index.html`, fest eingetragen).

Zustand nach den Tests: Server 0.17.0 (Prüfsumme unverändert), Gerät 3 Agent 0.9.0 mit handinstalliertem Patch und Original-Session-Agent, Gerät 4 Agent 0.8.0 (siehe C17-012), Fernsteuerung auf Gerät 4 wieder gesperrt (Freigabedatei entfernt), Bildschirmschoner beider Geräte durch die Tests teils abgeschaltet beziehungsweise neu gestartet; QA-Konto, QA-Läufe, Hilfsdateien, Testabgaben und die Server-Zwischenverzeichnisse entfernt. Die beiden Prüfungen „QA Mischbetrieb“ und „QA Server016“ bleiben als Testdaten.

Nicht ausgeführt: Hochladen, Bibliothek und Kontingente, Lasttests, Browserkompatibilität, Prüfungsende mit Dateiverteilung und automatischem Ende, Nachweis der Korrekturen C17-007/-008/-011 in einem signierten Paket.

### Upload, Bibliothek und Kontingente (HTTPS 8443, Praxistest)

Prüfung von einem Mac im selben Netz über `https://10.1.1.26:8443` mit temporärem Administrator- und zwei temporären Lehrkraftkonten (danach gelöscht). Gemessener Durchsatz Mac → Server: etwa 28 KiB/s bei 6–35 ms Latenz. Der geplante 100-MiB-Upload in 8-MiB-Teilen war damit nicht durchführbar: 8 MiB überschritten den Client-Timeout von 240 s (siehe C17-006). Der Test lief deshalb mit 3 MiB in 1-MiB-Teilen. Die Logik ist dieselbe, die Größen sind kleiner. Große Dateien und 8-MiB-Teile sind auf einem schnellen Netz **nicht geprüft**.

| Prüfung | Ergebnis |
| --- | --- |
| Upload-Sitzung anlegen (Teilgröße 8 MiB vom Server) | bestanden |
| Teil 1 (1 MiB) empfangen, Stand bestätigt | bestanden |
| Teil mit falschem Offset | HTTP 409 `offset`, bestätigter Stand wird zurückgemeldet |
| Wiederaufnahme mit gleichem Inhalt | `resumed=true`, gleiche Sitzung, Stand 1 MiB |
| Teil in fremde Sitzung (andere Lehrkraft) | HTTP 403 |
| Abschluss, SHA-256 | `complete`, 100,3 s für 3 MiB |
| Falsche SHA-256 beim Abschluss | HTTP 422 `checksum`, Datei verworfen |
| Bibliothekseintrag, Suche, Version 2 | bestanden |
| Download Version 1 und 2 | SHA-256 stimmt in beiden Fällen |
| Integritätsprüfung (`verify`) | `ok` |
| Fremde Lehrkraft: Lesen / Suche | HTTP 404 / 0 Treffer |
| Persönliches Kontingent (64 MiB gesetzt, 64 MiB + 1 B angefragt) | HTTP 507 `quota`, Wert danach wiederhergestellt |
| Datei über Einzelgrenze (10^12 B) | HTTP 413 `file_max` |
| Reservierung bei offenem Upload / nach Abbruch | belegt, danach wieder 0 |
| Aufräumen | Reservierung 0, Kontingent wiederhergestellt, Konten gelöscht, `library/` leer |

Ergebnis: 23 von 23 Prüfungen bestanden. Nicht geprüft: gleichzeitige Uploads mehrerer Lehrkräfte, Server-Neustart während eines Uploads, Gesamtgrenze der Bibliothek, Ablauf offener Sitzungen, Lasttest. Bei 28 KiB/s ist ein 8-MiB-Teil nicht in 240 s übertragbar; ob der Server selbst die Zeitgrenze setzt, ist offen.

### Rollout des signierten Pakets 0.9.1 (C17-007, C17-008, C17-011)

Paket `agent-packages/0.9.1` (Commit `d354e05` auf `fix/c17-007-delivered-at`, mit dem Entwicklungsschlüssel `5ea374e86d65911c` signiert, SHA-256 `2cb58493…de41ce`) auf den Testserver kopiert, geprüft und freigegeben (`scan`/`approve` durch das QA-Konto), dann über den Aktualisierungsauftrag des Servers an Gerät 3 (0.9.0 mit Handpatch) und Gerät 4 (0.8.0) verteilt.

| Prüfung | Ergebnis |
| --- | --- |
| Verteilung 0.9.0 → 0.9.1 (Gerät 3) und 0.8.0 → 0.9.1 (Gerät 4) | beide Aufträge `success`, `status.json` `success`, Version 0.9.1 |
| Dateien auf den Geräten | `schullinux-agent` und `schullinux-session-agent` stimmen mit dem Paket überein (`9ff0b56c…`, `f596e47d…`) |
| C17-008: `eingaben_sperren`/`eingaben_entsperren` bei aktivem Bildschirmschoner | Gerät 3 und Gerät 4: `success`, 0,9 s / 1,3 s (vorher `ALREADY_GRABBED`) |
| C17-007: Fähigkeiten nach Neustart des Agenten (Gerät 3, eine Messung) | 9 nach 1 s, 18 nach 7 s (vorher etwa 107 s) |
| C17-011 | Aktualisierungsstatus nach dem Update auf beiden Geräten `success`; der Folgeauftrag nach einem Fehlschlag wurde in dieser Runde nicht erneut ausgelöst (Nachweis vom Handpatch, siehe C17-011) |

**Neuer Befund C17-014 (P3):** Das Update ersetzt `schullinux-session-agent`, startet den bereits laufenden Session-Agenten aber nicht neu. Er führt bis zur nächsten Anmeldung der Schülersitzung den alten Code aus (hier: Prozessstart 20:15/20:18, Update 21:53). Die Korrektur C17-008 wirkt damit erst nach einer neuen Anmeldung. Für die Prüfung habe ich den Session-Agenten manuell neu gestartet, zuerst ohne `XDG_SESSION_TYPE=x11` (dann fehlten `input-lock` und Fernsteuerung, 17 statt 18 Fähigkeiten), danach mit vollständiger Umgebung.

**Hinweis:** Gerät 4 meldet ohne `exam-close/1`: Die Fähigkeit hängt an einer vom Transfer-Installer angelegten Datei (`CLOSURE_CAPS_FILE`), nicht am Agentenpaket. Das Paket ist ein Testartefakt, das Installationspaket 0.16.0 wurde mit neu gebaut. Der Release-Schlüssel fehlt weiterhin (`check --release` meldet 0.9.1).

Nicht geprüft: Eingabesperre mit echten Tastendrücken und mit Sperr-/Anmeldebildschirm, Paket auf einem frisch installierten Client, mehrere Messungen der Fähigkeitsmeldung.

### Abbruchfälle beim Upload (HTTPS 8443, Praxistest)

Datei von 1,5 MiB in Teilen zu 512 KiB (wegen 28 KiB/s ins Netz), Prüfung von einem Mac aus, Neustart und `kill -9` auf dem Server über die Konsole. Temporäres Administratorkonto, danach gelöscht.

| Fall | Ergebnis |
| --- | --- |
| Verbindung mitten im Teil getrennt (150 KiB von 512 KiB gesendet) | bestätigter Stand bleibt 512 KiB, Sitzung `open`, kein halber Teil |
| Gleicher Teil nochmals gesendet | HTTP 409 `offset` mit bestätigtem Stand (in einem Lauf zunächst 409 `state`, siehe C17-015) |
| `systemctl restart schullinux` zwischen zwei Teilen | Sitzung bleibt offen, Stand unverändert, Anmeldung des Clients bleibt gültig |
| `kill -9` des Dienstes während eines Teils | nginx antwortet 502, systemd startet den Dienst neu (`Restart=on-failure`), Stand bleibt 512 KiB, Reservierung = Rest der Datei (1 MiB) |
| Wiederaufnahme nach Abbruch und Neustart, Abschluss | `resumed=true`, `complete`, Bibliothekseintrag, Download-SHA-256 stimmt |
| Sitzung abgelaufen (`expires_at` zurückgesetzt, `uploads.cleanup`) | `expired`, Teildatei gelöscht, Reservierung 0, weiterer Teil: HTTP 409 `state` |
| Nach allen Fällen | Reservierung unverändert gegenüber dem Start, `.sessions` und `library/` leer, Datenbank `ok` |

**C17-015 (P3):** Nach einem Verbindungsabbruch mitten im Teil bleibt die Sitzung mitunter kurz gesperrt, der Server antwortet dann HTTP 409 `state` („Für diesen Upload läuft bereits ein Abschnitt“). Gemessen: in 4 von 5 Wiederholungen sofort frei, einmal 61 s, im ersten Lauf mindestens 6 s. Danach klappt der Neuversuch ohne Datenverlust. Ein Client sollte 409 `state` daher als „später wiederholen“ behandeln. Die Ursache (vermutlich der blockierende Lesevorgang bis zur Zeitgrenze zwischen nginx und WSGI) habe ich nicht untersucht.

Nicht geprüft: Neustart oder Abbruch während der Prüfsummenbildung (`verifying`), Datenträger voll, gleichzeitige Uploads, Abbruch im Browser (nur das Protokoll, kein Browser-Client).

### Browserkompatibilität des Dashboards

**Geprüft:** Google Chrome (macOS, headless, über das DevTools-Protokoll) gegen den echten Testserver `https://10.1.1.26:8443` mit einem temporären Administratorkonto (danach gelöscht). Breiten 1280, 820 und 390 Pixel (390 mit Mobile-Emulation). **Nicht geprüft:** Safari (macOS und iPad), Firefox, Edge, echte Touchbedienung. Safari ließ sich nicht automatisieren: `safaridriver` verlangt „Remote-Automatisierung zulassen“ in den Safari-Einstellungen, das kann ohne Zutun des Anwenders nicht eingeschaltet werden. Firefox ist nicht installiert (keine globale Installation ohne Zustimmung).

| Prüfung (Chrome) | 1280 | 820 | 390 |
| --- | --- | --- | --- |
| Anmeldung | ok | ok | ok |
| 13 Ansichten wechselbar, Titel und sichtbare Ansicht stimmen | ok | ok | ok |
| JavaScript-Ausnahmen | 0 | 0 | 0 |
| Waagerechter Seitenüberlauf, Elemente außerhalb des Fensters | keiner | keiner | keiner |
| Fehlerhinweise der Oberfläche (`.state.error`) | nur Inhalt der Testdaten („Beim Start nicht erreicht …“) | gleich | gleich |
| Materialbibliothek per Oberfläche: Datei wählen, hochladen, Eintrag erscheint, Suche findet ihn | ok | nicht geprüft | ok |
| Alle 13 Navigationseinträge sichtbar | ja | ja | **nein** (2 von 13) |

Neue Ansichten (Dateiverwaltung mit Übertragungen/Bibliothek/Abgaben, Speicher und Aufbewahrung, Systemzustand, Prüfungsübersicht) laden ohne Fehler und zeigen die Testdaten.

**Befunde (alle P3):**
- **C17-016 Navigation auf schmalen Fenstern:** Bei 390 px ist die Navigation ein 72 px breiter, waagerecht scrollbarer Streifen (Inhaltsbreite 1546 px, ohne Menüknopf); nur zwei von 13 Einträgen sind sichtbar, der Rest nur durch Wischen im Streifen erreichbar. Der Seitentitel wird vom Aktualisieren-Knopf überdeckt („Dateiverwaltun…“), und das Dateifeld im Formular „Material hochladen“ ragt über die Karte hinaus. Auf 820 px (Tablet) ist alles sichtbar.
- **C17-017 Inline-Style gegen CSP:** `static/index.html` enthält ein `style="width:4rem"` an einem Eingabefeld (Parallelität der Agent-Updates). Die Content-Security-Policy (`style-src 'self'`) blockiert es, Chrome meldet bei jedem Laden einen Konsolenfehler und das Feld erhält nicht die vorgesehene Breite.
- **C17-018 Favicon:** `/favicon.ico` liefert 404 (ein Konsolenfehler je Seitenaufruf).

Nicht geprüft: Tastaturbedienung und Screenreader, Dunkelmodus, lange Listen, Fernsteuerung und Live-Ansicht in anderen Browsern (WebRTC), Dateiupload per Drag-and-drop.

### C17-014 – Korrektur und Nachweis (20.12.2026)

**Ursache:** Das Update ersetzt `schullinux-session-agent`, der Prozess in der Schülersitzung läuft aber weiter mit dem alten Code, bis sich die Sitzung neu anmeldet. Der Aufseher startet nur nach einem Absturz neu.

**Korrektur** (Commit `d220978`, Agent 0.9.2 im Paket `745c762`): Der Sitzungsagent merkt sich Datei und SHA-256 seiner Programmdatei und prüft alle 30 s, ob dort anderer Inhalt liegt. Dann beendet er sich im Leerlauf (keine Vorschau, Ansicht, Fernsteuerung, Bildschirm- oder Eingabesperre) geordnet mit Endekennung 75; der Aufseher startet den neuen Stand (höchstens fünf Neustarts je zehn Minuten). Keine zusätzlichen Rechte, kein Eingriff durch den Updater. Einschränkung: Wirkt erst für Sitzungen, die mit 0.9.2 gestartet wurden; die erste Sitzung nach dem Update auf 0.9.2 braucht eine Neuanmeldung (im Test: manueller Neustart des Session-Agenten).

**Tests:** 12 neue Tests (`SelfUpdateTest`), 11 schlagen ohne die Korrektur fehl; `tests.test_session_agent` 133 Tests OK, vollständige Suite `scripts/test.sh` 1236 Tests, Exit 0.

**Praxisnachweis** (Paket 0.9.2 über den Server auf Gerät 3 und 4; Wegwerfpaket 0.9.3, nur durch eine Kommentarzeile im Session-Agenten verschieden, nicht im Repository):

| Fall | Ergebnis |
| --- | --- |
| Update 0.9.1 → 0.9.2 (beide Geräte) | `success`, Fähigkeiten nach 12 s vollständig |
| Update 0.9.2 → 0.9.3 auf Gerät 3 **bei aktiver Bildschirmsperre** (240 s) | Datei 23:05:24 ersetzt; 90 s später läuft noch derselbe Kindprozess (Sperre bleibt unangetastet) |
| Sperre aufgehoben | Neustart 6 s später, neuer Kindprozess 23:07:10, Protokoll „Programmdatei wurde ersetzt, Sitzungsagent startet mit dem neuen Stand neu“ |
| Update 0.9.2 → 0.9.3 auf Gerät 4 ohne Sperre | Datei 23:08:14, Neustart 23:08:30 (16 s), keine Anmeldung |
| Wiederherstellung auf 0.9.2 (beide Geräte) | Datei 23:11:24, Neustart nach 9 s (Gerät 4) bzw. 18 s (Gerät 3), Testmarke entfernt |
| Danach `eingaben_sperren`/`eingaben_entsperren` (beide Geräte), Nachricht (Gerät 3) | `success` |

**Bewertung C17-014: BESTANDEN.** Nicht geprüft: Neuanmeldung der Schülersitzung nach dem Update (der erste Start mit 0.9.2 geschah manuell), Austausch während einer Fernsteuerung oder Vorschau (Leerlaufprüfung nur durch Tests belegt), mehrere gleichzeitige Sitzungen.

Aufräumen: QA-Konto, Wegwerfpaket 0.9.3 (Ordner und Datenbankzeile) und Hilfsdateien entfernt. Endzustand: Server 0.17.0 mit Korrekturen, Gerät 3 und 4 Agent 0.9.2 (Gerät 3: 18, Gerät 4: 17 Fähigkeiten, ohne `exam-close/1`), Session-Agenten laufen als `qa-sess-*`-Dienste.

## Nachtrag 21.12.2026: Praxisnachweis C17-009 und C17-010

Testserver 10.1.1.26, Geräte 3 und 4, Stand `6490200`. Eingespielt als Patch gegen den vorhandenen Serverstand (`app.py`, `exams_close.py`, `static/index.html`, `static/exam.js`, `static/extras.js`, `deployment/server/transfer-key.sh`; Sicherung `/var/backups/c17-009-fix-20261221`). Bedienung mit Chrome (headless) vom Mac über HTTPS 8443. Fehlerfall: Besitzer der SFTP-Schlüsseldatei auf root gesetzt (vorhanden, für den Dienst nicht lesbar), danach wiederhergestellt.

| Prüfschritt | Ergebnis |
|---|---|
| Ausgangslage: Verbindungsstatus, Dialog „Prüfung beenden“, `transfer-key.sh` | bereit, keine Warnung |
| Schlüssel gesperrt: Verbindungsstatus und Dialog | `ready=false`, Warnhinweis sichtbar |
| Schlüssel gesperrt: `transfer-key.sh` | Warnung „Für den Dienstnutzer fehlend oder nicht lesbar: identity_file“ |
| Schlüssel gesperrt: Prüfung mit Einsammeln beenden | Meldung „kein Archiv angelegt“ im Dialog, Prüfung `running`, Zahl der ZIP-Dateien unverändert (9), beide Geräte `fehler` mit Ursache |
| Rechte wiederhergestellt, erneut beenden | Prüfung `ended`, ein neues Archiv (10), Durchlauf 2: Gerät 3 `ok`, Gerät 4 `unverifiziert` (Client ohne `exam-close/1`, erwartet) |
| Browserfehler | keine Ausnahmen |

Beobachtungen:
- Der Serverstand wich vor dem Einspielen vom Repository ab: `VERSION="0.17.0"` und `UPLOAD_CHUNK_WAIT=2` (Repository: 8). Die zweite Abweichung stammt aus der C17-006-Untersuchung und steht in keinem Commit. Beide wurden belassen; vor der Freigabe ist zu entscheiden, welcher Wert gilt.
- Die Seitenleiste zeigt „Management Center 0.15.0“.

## Nachtrag 21.12.2026: Prozessabbruch, Rückstufungsschutz, automatisches Prüfungsende

Server 0.17.0 mit Stand `6490200`, Geräte 3 und 4 mit Agent 0.9.2. Der Sitzungsagent lief in diesem Test als vorübergehende systemd-Einheit, nicht aus der Anmeldung.

### Prozessabbruch (Gerät 3)

| Fall | Ergebnis |
|---|---|
| `kill -9` Root-Agent, unmittelbar danach Auftrag „Nachricht“ | BESTANDEN. Neustart durch systemd nach 10 s, Auftrag nach 13,7 s `success` |
| `kill -9` Sitzungsagent (Kindprozess, mit Schülerrechten) bei aktiver Bildschirmsperre | NICHT BESTANDEN (C17-019). Aufseher startet in wenigen Sekunden neu, das Vollbild-Sperrfenster ist aber weg und wird nicht wiederhergestellt. Der Sperrauftrag bleibt `success`, eine Meldung an die Lehrkraft gibt es nicht |
| `kill -9` Aufseher und Kindprozess | Kein Neustart (bis zur nächsten Anmeldung). Sperr- und Eingabesperraufträge werden sofort als `agent-unsupported` abgewiesen: kein falscher Erfolg |

### Rückstufungsschutz (Gerät 4)

| Fall | Ergebnis |
|---|---|
| Server: Verteilung 0.9.1 und 0.9.2 an Geräte mit 0.9.2 | BESTANDEN, beide „Bereits aktuell“, kein Auftrag |
| Server: Wiederherstellung ohne Sicherung | BESTANDEN, `failed` / `no-backup` |
| Client als root: signiertes Paket 0.9.1 und 0.9.2 | BESTANDEN, beide `not-newer` |
| Client als root: Untergrenze 0.9.2, Versionsangabe der installierten Datei vorübergehend 0.9.0, Paket 0.9.1 | BESTANDEN, `downgrade` |
| Nachbedingungen | Agentendatei (Prüfsumme), Prozess, Untergrenze unverändert; keine Sicherung angelegt; Agentenkonto kann die Untergrenze nicht schreiben |

### Automatisches Prüfungsende (Dauer 5 Minuten, Einsammeln und Sperren)

| Fall | Ergebnis |
|---|---|
| Ohne Störung | BESTANDEN. Ende 84 s nach Ablauf, Nachricht, Sperre und Abschluss-ID `success`, Gerät 3 `ok`, Gerät 4 `unverifiziert` (ohne `exam-close/1`, erwartet), Archiv |
| Server von vor dem Ablauf bis 3,5 Minuten danach angehalten | NICHT BESTANDEN (C17-020). Ende wird 1 s nach dem Start nachgeholt, die Agenten verbinden sich erst 78 s später. Nachricht und Sperre bei beiden Geräten abgewiesen und nie wiederholt, keine Abschluss-ID (Gerät 3 deshalb `unvollstaendig`). Prüfung `ended`, Dateien sind im Archiv |
| SFTP-Schlüssel für den Dienst gesperrt | BESTANDEN. Prüfung bleibt `running`, kein Archiv, Nachricht und Sperre genau einmal, keine Wiederholung in 3 Minuten. Karte zeigt „Das automatische Ende wurde nicht ausgeführt“; nach Wiederherstellung von Hand beendet, Gerät 3 `ok` |

### Neue Befunde

- **C17-019 (P2, Sicherheit):** Der Sitzungsagent läuft mit Schülerrechten und hält die Bildschirmsperre nur im Speicher. Wer ihn beendet, hebt die Sperre auf. Während der Sperre ist die Eingabe blockiert; nötig ist also ein vorher vorbereiteter Befehl (zum Beispiel zeitverzögertes `pkill`), dieser Weg selbst wurde nicht mit einer echten Schülereingabe nachgestellt. Korrekturauftrag: aktive Sperre außerhalb des Prozesses festhalten und nach dem Neustart wiederherstellen; Abbruch während einer Sperre an Server und Lehrkraft melden. Die Einstufung P2 ist ein Vorschlag des Prüfers.
- **C17-020 (P2):** Nachgeholtes automatisches Ende läuft vor der Wiederverbindung der Agenten. Korrekturauftrag: nach dem Serverstart auf die Agentenkanäle der Prüfungsgeräte warten (begrenzt) oder Nachricht und Sperre nachholen; Test dafür.
- **C17-021 (P3):** Die Prüfungskarte zeigt „Beim Start nicht erreicht“ für Geräte, deren Auftrag nur noch nicht bestätigt war (`ok: null`), obwohl die Nachricht ankam (`static/exam.js`, `failedNames`).

## Nachtrag 21.12.2026: Eingriff in das Sperrfenster (C17-022)

Gerät 3, Agent 0.9.3, Bildschirmsperre vom Server. Ein Programm mit Schülerrechten (`libX11`, aus der Sitzung des Schülerkontos gestartet) hat nur das Sperrfenster verändert, kein Prozess wurde beendet.

| Eingriff | Ergebnis |
| --- | --- |
| `XUnmapWindow` | NICHT BESTANDEN. Bildschirm nach 1, 5 und 30 s frei, Tastatur frei, Agentenprozess unverändert, Statusbericht meldet weiter `screen_lock: true` |
| `XDestroyWindow` | BESTANDEN. Der Kindprozess endet, wird neu gestartet, nach 5 s Sperre und Tastaturbindung wieder aktiv |

- **C17-022 (P2, Sicherheit):** `refresh()` in `client/schullinux-session-agent` legt nur fehlende Fenster an und hebt vorhandene an; ob sie noch sichtbar sind und die Eingabe binden, wird nicht geprüft. Die Lehrkraft sieht „gesperrt“, obwohl das Gerät frei ist. Die Wiederherstellung aus C17-019 greift nicht. Wie bei C17-019 ist ein vorher gestarteter, zeitverzögerter Befehl nötig; dieser Weg wurde nicht mit echter Schülereingabe nachgestellt. Korrekturauftrag: Sichtbarkeit, Lage und Eingabebindung laufend prüfen, Sperre wiederherstellen, tatsächlichen Zustand melden. Verschieben, Überdecken und Transparenz waren dabei noch nicht geprüft. Die Einstufung P2 ist ein Vorschlag des Prüfers.

**Nachprüfung der Korrektur (bis `6eabd80`, Gerät 3, beide Agentendateien vorübergehend eingesetzt, danach wieder 0.9.3):**

| Fall | Ergebnis |
| --- | --- |
| 12 s ohne Eingriff | BESTANDEN, Fenster unverändert, Tastatur gesperrt |
| Ausblenden, Verschieben, Transparenz, fremde Form, Umhängen (einzeln) | BESTANDEN, nach 2,5 s neues Sperrfenster und Tastatur gesperrt, Prozess unverändert |
| Ausblenden alle 50 ms über 45 s bzw. 30 s | Server meldet „nicht gesperrt“ (BESTANDEN). Die Meldung folgt um bis zu etwa 25 s verzögert, in beide Richtungen. Während des Eingriffs ist der Bildschirm nicht verlässlich gesperrt |
| Hinweisfenster der Eingabesperre ausblenden | BESTANDEN, Hinweis und Sperre der Tastatur nach 2,5 s wieder da |

Der erste Lauf am Gerät scheiterte (falsche Bibliothek für `XShapeQueryExtents`, von der Test-Attrappe nicht erkannt) und deckte die zu frühe Meldung „gesperrt“ im Root-Agenten auf; beides ist korrigiert. **Nachprüfung nach Rollout (21.12.2026, Gerät 3 und 4, 1280×800):** Paket 0.9.4 über den Server ausgerollt, beide Geräte nach höchstens 9 s `success` mit vollständigen Fähigkeiten; installierte Dateien stimmen mit dem Commit überein, die Sitzungsagenten haben sich ohne Neuanmeldung neu gestartet. BESTANDEN auf beiden Geräten: ohne Eingriff unverändert; alle fünf Einzeleingriffe nach 2,5 s rückgängig; Hinweisfenster der Eingabesperre wiederhergestellt; keine Fehler im Journal. Dauereingriff 60 s: Server meldet 17 s und 32 s nach Beginn „nicht gesperrt“, 18 s nach Ende wieder „gesperrt“.

Offen: skalierte Bildschirme und mehrere Monitore am Gerät, dauerhaft darübergelegtes fremdes Fenster.

## Nachtrag 21.12.2026: Neustart bei beendetem Aufseher und Warnung (Rest von C17-019)

Stand bis `8cc9592` (Agent 0.9.5, Server, Dashboard). Gerät 3, Root-Agent und Root-Helfer vorübergehend eingesetzt, danach wieder 0.9.4.

| Fall | Ergebnis |
| --- | --- |
| Aufseher und Kindprozess bei Bildschirmsperre beendet (zweimal) | BESTANDEN, Sperre nach 17 s und 14 s wieder aktiv; Einheit läuft als Benutzer 1001, `BindsTo=session-1.scope` |
| Warnung an die Lehrkraft (Gerätekarte, Meldung, Protokoll) | siehe Nachprüfung unten |
| Abmelden beendet den neu gestarteten Agenten | siehe Nachprüfung unten |

**Nachprüfung nach Einspielen (Server, Dashboard und Agent 0.9.5 auf Gerät 3 und 4; Chrome ohne Fenster gegen den Testserver):**

| Fall | Ergebnis |
| --- | --- |
| Hinweis auf der Gerätekarte, 1280 und 390 Pixel Breite | BESTANDEN, ohne Überlauf; verschwindet nach dem Entsperren |
| Einmalige Meldung in der Statuszeile | NICHT BESTANDEN (sofort von der Gerätezahl überschrieben); korrigiert, danach BESTANDEN |
| Protokolleintrag `sperre_unterbrochen` | BESTANDEN |
| Zeit bis zur Warnung | 18 s und 45 s; Wiederherstellung selbst nach 14 s. Ursache der 45 s: Meldung vor der lokalen Prüfung zusammengestellt |
| Abmelden durch die Lehrkraft mit neu gestartetem Agenten | BESTANDEN, Einheit endet, keine Restprozesse; nach Neuanmeldung genau Aufseher und Kindprozess |

Die verspätete Meldung und die nur zufällige Warnung nach einem einzelnen Eingriff ins Fenster sind im Code behoben (bis `f634f91`, Agent 0.9.6, automatisierte Tests); Rollout und Messung am Gerät siehe unten.

**Messung mit Agent 0.9.6 (Gerät 3 und 4, über den Server ausgerollt, installierte Dateien stimmen mit dem Commit überein), je drei Durchläufe:**

| Eingriff | Protokolleintrag am Server | Sichtbar im Dashboard |
| --- | --- | --- |
| Aufseher und Kindprozess beendet (Gerät 3; 10 s Schonfrist) | 12, 12, 14 s | 15, 23, 32 s |
| Sperrfenster einmal ausgeblendet (Gerät 4) | 4, 2, 3 s | 15, 2, 12 s |

BESTANDEN: alle sechs Eingriffe führten zur Warnung, die nach dem Entsperren verschwand. Die Serveruhr ist nicht per NTP synchronisiert; die Protokollzeiten sind auf etwa ±3 s genau. Der Rest bis zur Anzeige ist der Abfrageabstand des Dashboards (etwa 20 s).

## Nachtrag 21.12.2026: Abgelaufenes Zertifikat

Gerät 3, Agent 0.9.6. Für den vorhandenen Geräteschlüssel wurde mit der Test-CA ein Zertifikat mit Gültigkeit bis 01.12.2026 ausgestellt und in der Datenbank als aktives Zertifikat eingetragen (Gerät über den Ablauf hinweg ausgeschaltet). Der Ablauf während einer offenen Verbindung wurde nicht nachgestellt.

| Fall | Ergebnis |
| --- | --- |
| Verbindung mit abgelaufenem Zertifikat | BESTANDEN, Server bricht im TLS-Handschlag ab (`SSLCertVerificationError`), Agent bleibt aktiv ohne Neustartschleife, wiederholt mit wachsendem Abstand |
| Keine Selbsterneuerung, verständlicher Grund | BESTANDEN, Journal nennt Ablauf und Registrierungscode; kein neuer Antrag |
| Anzeige | BESTANDEN mit Einschränkung C17-023: „Abgelaufen, gültig bis 1.12.2026“, `abgelaufen: 1`; Aktion wird mit `agent-unsupported` abgewiesen |
| Neuanmeldung mit Registrierungscode | BESTANDEN, Gerät 3 behält ID und Raum, altes Zertifikat widerrufen (`reenroll`), neues gültig bis 2029, Sperren erfolgreich |
| Derselbe Code ein zweites Mal | BESTANDEN, abgewiesen |

- **C17-023 (P3):** Neben „Abgelaufen“ stand „Fehler: Antrag widerrufen“ aus einem früheren Test (`certlife.py`, Anzeige). Korrekturauftrag: Fehler nur zeigen, wenn er jünger ist als das aktive Zertifikat.

## Nachtrag 21.12.2026: Serverabsturz während der Zertifikatsbestätigung

Gerät 3, Agent 0.9.6. `certlife.py` auf dem Testserver vorübergehend um eine einmalige Abbruchstelle ergänzt (`kill -9` des Dienstes in `confirm_renewal`), danach zurückgesetzt (Prüfsumme wie im Repository). Fälligkeit hergestellt durch ein Zertifikat mit 30 Tagen Restlaufzeit; das Alter früherer Anträge in der Testdatenbank wurde um zwei Tage erhöht (Grenze ein Antrag je 24 h).

| Fall | Ergebnis |
| --- | --- |
| Absturz in der Transaktion vor dem `commit` | BESTANDEN: Transaktion zurückgerollt (altes Zertifikat `active`, neues `pending`), Dienst nach etwa 1 s neu gestartet, Agent bestätigt nach gut 80 s erfolgreich, altes `retiring` |
| Absturz nach dem `commit`, vor der Antwort | BESTANDEN: neues Zertifikat serverseitig `active`; Agent erhält mit dem alten Paar 409 „abgelöst“, wiederholt die Bestätigung nach etwa 75 s (idempotent) und tauscht das Paar |
| Datenbank nach beiden Abstürzen | BESTANDEN, `integrity_check` ok, genau ein aktives Zertifikat |

Beobachtung: Im zweiten Fall meldet sich das Gerät bis zur Wiederholung etwa 75 s nicht (Anzeige „getrennt“ möglich). Das ist kein Befund, ließe sich aber durch sofortiges Bestätigen nach einem 409 verkürzen.

## Nachtrag 21.12.2026: Client-Neustart während der Zertifikatserneuerung

Gerät 3, Agent 0.9.6, Root-Agent vorübergehend um drei Haltestellen ergänzt (danach Original mit gleicher Prüfsumme). Neustart jeweils hart über `sysrq b`, ohne Herunterfahren und ohne Dateisystemabgleich; das ersetzt keine Prüfung mit gezogenem Netzstecker.

| Neustart | Zustand davor | Ergebnis |
| --- | --- | --- |
| Neues Zertifikat gespeichert, Bestätigung nicht gesendet | Server `pending`, Client altes Paar und `.new` | BESTANDEN, 9 s nach dem Start erneuert |
| Server hat bestätigt, Austausch nicht begonnen | Server neues `active`, Client noch altes Paar und `.new` | BESTANDEN, 9 s nach dem Start erneuert |
| Mitten im Austausch | neuer Schlüssel an seinem Platz, altes Zertifikat | BESTANDEN, Paar beim Start vervollständigt, Schlüssel und Zertifikat passen, keine Reste |

In allen Fällen startete Agent und Sitzungsagent ohne Eingriff, der Server führt genau ein aktives Zertifikat, `integrity_check` ok.

## Nachtrag 21.12.2026: Neustart während des Einsammelns

Gerät 3 (Agent 0.9.6, `exam-close/1`, Profilreset aktiv) und Gerät 4. Testdateien bis 95 MiB; der Upload von Gerät 3 war für die Fälle 1 und 4 mit `tc` auf 16 Mbit/s gedrosselt. Client-Neustart hart über `sysrq b`.

| Fall | Ergebnis |
| --- | --- |
| 1: Client-Neustart, während der Server die große Datei liest | Erster Versuch korrekt `fehler` (Zeitüberschreitung, Datei fehlt), Sperre nach dem Start wiederhergestellt |
| 2: danach „erneut einsammeln“ | **FEHLGESCHLAGEN**: Gerät 3 `ok` (vollständig), im Archiv dieses Versuchs keine Datei des Geräts |
| 3: Client-Neustart während der laufenden Prüfung, danach normales Beenden | **FEHLGESCHLAGEN**: Abschluss `done`, Gerät `ok`, Prüfung als gesichert geführt (`secured`), Archiv **leer**, obwohl zwei Abgaben vorlagen |
| 4: Neustart des Serverdienstes während der Übertragung | BESTANDEN: Abschluss `unknown`, Prüfung bleibt `running`, keine automatische Wiederholung, Sperre bleibt, erneutes Einsammeln holt alle Dateien |

**C17-024 (P1, Datensicherheit):** Der Profilreset beim Start verschiebt `~/Abgabe` und den Austauschordner `abgabe/` nach `/var/lib/schulprofil/abgaben/` (nur root) und entfernt das Manifest. Der nächste Abgleich im frischen Profil schreibt ein vollständiges Manifest mit null Dateien und gültiger Abschluss-ID. Der Server kann das nicht von „nichts abgegeben“ unterscheiden und meldet „vollständig“. Bei Fall 2 verdrängt dieses Ergebnis in der Geräteansicht den Fehler des ersten Versuchs. Die Lehrkraft kann das Archiv bestätigen; die Sicherung auf dem Gerät wird nach 14 Tagen gelöscht. Bis dahin sind die Dateien mit `schulprofil zurueckholen` wiederherstellbar. Der Hinweis auf den Profilreset erscheint heute nur bei Geräten ohne Abschluss-ID.

Korrekturauftrag: Ein Profilreset seit Prüfungsbeginn muss dem Server bekannt werden (etwa als vom Reset gesetzte, für den Schüler nicht schreibbare Markierung im Manifest), und das Gerät darf dann nie `ok` werden. Der Hinweis muss die Sicherung auf dem Gerät nennen. Regressionstests für beide Fälle.

**C17-025 (P3):** Nach dem Serverneustart behalten die Gerätezeilen des Abschlusses den Zwischenstand `fetched` statt `unknown`, weil `storage.reconcile` den Abschluss vor `exams_close.recover` auf `unknown` setzt. Die Anzeige („nicht eingesammelt“) und das erneute Einsammeln stimmen. Ein Arbeitsordner mit Teildatei bleibt zunächst liegen; die Aufbewahrung sieht solche Reste vor (Ablauf nicht praktisch geprüft).

Beobachtung: Aus `~/Abgabe` gelöschte Dateien bleiben bis zum Profilreset im Austauschordner und werden bei der nächsten Prüfung erneut eingesammelt.

## Nachtrag 21.12.2026: Nachprüfung C17-024

Korrektur `b092f9e`. Server: `app.py` und `exams_close.py` eingespielt (Sicherung `/var/backups/c17-024-20261221`). Gerät 3: `setup.sh profil`, danach Transfer-Installer. Gerät 4 unverändert.

| Fall | Ergebnis |
| --- | --- |
| Neuer Transfer-Installer mit altem Profilreset | BESTANDEN: bricht mit Hinweis ab |
| Gegenprobe ohne Neustart | BESTANDEN: `ok`, beide Dateien im Archiv |
| Neustart während der Prüfung, dann Beenden (nur Gerät 3) | BESTANDEN: `unvollstaendig` mit Hinweis auf die Sicherung, kein leeres Archiv, Prüfung bleibt `running` |
| Danach `schulprofil zurueckholen` und erneut beenden | BESTANDEN: beide Dateien im Archiv, Gerät bleibt `unvollstaendig`, Prüfung beendet |
| Neustart während der Übertragung, dann erneut einsammeln | BESTANDEN: erster Versuch `fehler`, zweiter `unvollstaendig`, nie `ok` |

Grenzen: Clients brauchen neuen Profilreset und Abgleich (sonst höchstens `unverifiziert`; dieser Fall ist nur automatisiert geprüft). Ohne zurückgeholte Dateien lässt sich eine Prüfung mit ausschließlich solchen Geräten nur ohne Einsammeln beenden (Meldung nennt den Grund nur in der Gerätezeile; praktisch in der Oberfläche nicht angesehen). Voraussetzung ist eine nicht stark springende Client-Uhr zwischen Reset und Abgleich. Das neu gebaute `.deb` wurde nicht installiert.

## Nachtrag 21.12.2026: Prüfungsende mit Dateiverteilung

Geräte 3 (aktueller Abgleich) und 4 (älterer Client-Stand ohne `Arbeitsdateien`). Zwei Dateien über den Abschnitts-Upload („Übung 1 (Teil A).txt“, 20 MiB Zufallsdaten), Prüfung mit `file_ids`, manuelles Ende mit Einsammeln und Sperre.

| Fall | Ergebnis |
| --- | --- |
| Verteilung beim Start | BESTANDEN: auf beiden Geräten in `Unterricht` mit gleicher SHA-256; Gerät 3 zusätzlich Kopie in `Arbeitsdateien` (Original 0444, Ordner 0555) |
| Ende mit Einsammeln | BESTANDEN: Archiv enthält nur Abgaben, keine verteilten Materialien; Gerät 3 `ok`, Gerät 4 `unverifiziert` |
| Datei nur in `Arbeitsdateien` | wird nicht eingesammelt (entspricht dem Konzept: nur der Abgabeordner zählt) |
| Gerät 4 beim Verteilen nicht erreichbar (Transferschlüssel kurz entfernt) | BESTANDEN: Prüfung startet, `file_results` nennt Gerät 4 mit „Connection closed“; Gerät 3 erhält die Dateien |
| Zweite Prüfung ohne Neustart dazwischen | **FEHLGESCHLAGEN**: ihr Archiv enthält die Abgabe der ersten Prüfung |

**C17-026 (P2, Datenschutz):** `~/Abgabe` und der Austauschordner werden erst beim Profilreset geleert. Folgt auf demselben Rechner ohne Neustart eine weitere Prüfung (bei Autologin auch mit anderen Schülern), landen die früheren Abgaben in deren Archiv; die Lehrkraft erhält Arbeiten, die nicht zu ihrer Prüfung gehören. Praktisch nachgewiesen mit „Lösung terra-test-01.txt“. Vorschlag zur Entscheidung: beim Prüfungsstart vorhandene Abgaben auf dem Gerät wegsichern, oder bereits eingesammelte Dateien kennzeichnen; nichts still löschen.

**C17-027 (P3):** Verteilte Dateien heißen beim Schüler wie auf dem Server, mit 32-stelliger Kennung davor (`2819…-_bung 1 _Teil A_.txt`), Umlaute und Klammern werden zu `_`. Wird dieselbe Datei erneut verteilt, liegen beide Fassungen ununterscheidbar nebeneinander.

Beobachtung: Die Startnachricht nennt den Abgabeordner nicht; der Hinweis darauf erscheint nur beim Ende mit Speicherphase. Automatisches Ende wurde mit Verteilung nicht gesondert geprüft.

## Nachtrag 21.12.2026: Nachprüfung C17-026

Stand `9245dc3`/`0f455dc`. Server: `app.py`, `agent_server.py`, `static/exam.js` und Agentenpaket 0.9.7 eingespielt (Sicherung `/var/backups/c17-026-20261221`). Gerät 3: Agent 0.9.7 über das zentrale Update, Transfer-Skripte über den Installer. Gerät 4 blieb unverändert. Paket mit Entwicklungsschlüssel signiert (Testartefakt).

| Fall | Ergebnis |
| --- | --- |
| Prüfung 1: Start mit zwei alten Dateien in `~/Abgabe` auf Gerät 3 | bestanden: 2 weggesichert, Archiv enthält nur die neue Abgabe |
| Prüfung 2 ohne Neustart | bestanden: Abgabe aus Prüfung 1 weggesichert (root, 0700), Archiv enthält nur `pruefung2.txt` |
| Arbeitsdateien und Synchronisation nach dem Start | bestanden: `Arbeitsdateien` unverändert, neue Abgabe wird übertragen |
| Rückholung der Sicherung (`schulprofil zurueckholen`) | bestanden |
| Gerät 4 mit altem Stand | wie erwartet: nichts weggesichert, alte Dateien im Archiv, Gerät `unverifiziert`, Warnzeile in der Prüfungskarte |
| Warnzeile bei 1280×900 und 390×844 (Headless Chrome) | sichtbar, kein horizontales Scrollen |

Grenzen: Sicherungen ohne Profilreset werden nicht automatisch gelöscht. Ein erneuter Start mit denselben Geräten verschiebt auch bereits abgelegte Abgaben. Geräte, die beim Start fehlen oder später dazukommen, werden nicht geleert. Ein Neustart zwischen den Prüfungen und `frueher-…`-Dateien nach einer Rückholung wurden nicht erneut geprüft.

**C17-028 (P3):** Im Agentenbetrieb zeigt die Prüfungskarte dauerhaft „Beim Start nicht erreicht“, obwohl die Nachricht ankam. Beim Start stehen die Aufträge auf `pending`, die Karte wertet das als Fehlschlag und liest das Ergebnis nicht nach. Nachgewiesen an „QA C26 Zweite“: beide Aufträge `success`. Stammt nicht aus der C17-026-Korrektur. Die Fehlwarnung kann dazu führen, dass Lehrkräfte auch die echte Warnung zu alten Abgaben übersehen.

## Nachtrag 21.12.2026: Nachprüfung C17-028

Stand `842f36b`, auf dem Testserver eingespielt (`app.py`, `static/exam.js`; Sicherung `/var/backups/c17-028-20261221`). Offene Aufträge wurden durch Anhalten des Agentendienstes auf Gerät 4 erzeugt. Karte in Headless Chrome ohne Neuladen beobachtet.

| Fall | Ergebnis |
| --- | --- |
| Erreichtes Gerät 3 | bestanden: keine Warnung |
| Agent auf Gerät 4 angehalten | bestanden: „Rückmeldung zur Startnachricht steht noch aus“, nach Ablauf des Auftrags „Beim Start nicht erreicht“ |
| Agent kommt vor Ablauf zurück | bestanden: Hinweiszeile verschwindet ohne Warnung |
| Nachladen | bestanden: Fokus auf der Schaltfläche bleibt, Karte wird nicht neu aufgebaut |
| „Hinweis senden“ an beide Geräte | bestanden: „Hinweis an 2 von 2 Geräten übergeben“ |
| Ältere Prüfung „QA C26 Zweite“ (zuvor falsche Warnung) | bestanden: Ergebnisse auf erreicht nachgelesen |
| 1280×900 und 390×844 | kein horizontales Scrollen, keine Skriptfehler |

## Nachtrag 21.12.2026: Abbruch während eines laufenden Auftrags (Gerät 3)

Agent 0.9.7, Server mit Stand `842f36b`. Root-Agent jeweils mit `SIGKILL` beendet, während der Auftrag nachweislich lief. Damit das Zeitfenster sicher getroffen wird, wurde vorher der ausführende Prozess gebremst (Sitzungs-Agent: CPU-Limit) oder angehalten (Helfer, Synchronisation).

| Fall | Ergebnis |
| --- | --- |
| Vorschaubild | bestanden: `unknown`, ID in `seen.json`, keine zweite Ausführung |
| Nachricht | bestanden: erst `delivered`, nach der Anzeigemeldung `running`, ohne Lesebestätigung nach 10 Minuten `unknown`; Verwerfen wird abgelehnt |
| Bildschirmsperre | Status bestanden (`unknown`), Sperre wurde trotzdem verhängt; **C17-029** |
| Entsperren danach | bestanden: `success`, Bildschirm frei |
| Prüfungsstart, Helfer beim Wegsichern | bestanden: Datei vollständig gesichert, Server meldet „Wegsichern nicht bestätigt“ (vorsichtig) |
| Prüfungsende, vor Beginn des Einsammelns | bestanden: `unverifiziert`, Datei im Archiv. Die Sperre wurde nicht ausgeführt und als `unknown` geführt |
| Prüfungsende, während der Synchronisation | bestanden: Gerät schreibt die Abschluss-ID, Server meldet `unverifiziert`, kein falsches `ok` |
| Erneutes Einsammeln danach | bestanden: `ok` mit Abschluss-ID |
| `kill -9` Server während eines zugestellten Auftrags | bestanden: `unknown` („Server wurde neu gestartet“), das spätere Ergebnis wird als `success` übernommen |

Alle Agentenabbrüche: Neustart durch systemd nach 10 Sekunden. Nicht geprüft: Abbruch während Abmelden, Neustart, Herunterfahren, Internetsperre und Programmstart.

**C17-029 (P3, Sicherheit, Einstufung ist ein Vorschlag):** Wird der Root-Agent zwischen Zustellung und Antwort einer Sperre beendet, verhängt der Sitzungs-Agent die Sperre, der Agent merkt sie sich aber nicht (`held.json` leer). Wird danach der Sitzungs-Agent beendet, bleibt der Bildschirm offen (Gegenprobe ohne Abbruch: Sperre wird wiederhergestellt). Voraussetzung ist ein Absturz in einem Fenster von Sekundenbruchteilen; Schüler können den Root-Agenten nicht beenden. Die Lehrkraft sieht `unknown`, keinen Erfolg. Vorschlag: die Sperre vor der Übergabe an den Sitzungs-Agenten festhalten.

**C17-028** ist ein Doppel von C17-021 (gleiche Ursache). Beide sind mit `842f36b` behoben.

## Nachtrag 21.12.2026: Agentenupdate mit unverträglichem Paket, vollem Datenträger und widerrufenem Schlüssel (Gerät 4)

Server 0.17.0, Gerät 4 mit Agent 0.9.6. Eigens gebaute Testpakete 0.9.90 bis 0.9.94, mit dem Entwicklungsschlüssel bzw. einem Wegwerfschlüssel signiert.

| Fall | Ergebnis |
| --- | --- |
| `min_server` 0.18.0, Verteilung über den Server | bestanden: Auftrag bleibt wartend, „Version passt nicht zum Server“ |
| `min_agent` 0.9.99, Verteilung über den Server | bestanden: „Agent zu alt für dieses Paket“ |
| Beide Pakete direkt im Updater auf dem Client | bestanden: `server-incompatible` und `agent-too-old`, Agent unverändert |
| 20 MiB frei | bestanden: `failed`, Code `space`, Agent 0.9.6 läuft |
| 0 MiB frei | bestanden: `failed`, Agent 0.9.6 läuft; Meldung siehe C17-030 |
| Zweiter Schlüssel vor dem Widerruf | Paket 0.9.93 wird verifiziert |
| Paket 0.9.92 mit `revoke_keys`: Server | bestanden: 0.9.93 `revoked`, Freigabe und Verteilung abgelehnt |
| 0.9.92 auf Gerät 4 verteilt | bestanden: `success`, Schlüssel entfernt und in der Widerrufsliste |
| Danach 0.9.93 auf dem Client, Schlüsseldatei von Hand wieder eingelegt | bestanden: `signature`, Agent unverändert |
| Rückstufung auf 0.9.6 | bestanden: `success`, ausgetauschte Dateien mit denselben Prüfsummen wie vorher |

Nach den gescheiterten Versuchen lief das nächste Update ohne Neustart des Agenten durch.

- **C17-030 (P3):** Ist der Datenträger ganz voll, sieht die Lehrkraft Code `failed` und die Systemmeldung `[Errno 28] No space left on device: …` statt „Nicht genug freier Speicherplatz“.
- **C17-031 (P3, aus dem Quelltext, nicht praktisch geprüft):** Der Server leitet Widerrufe nur aus den Paketen ab, die gerade in `agent-packages` liegen (`agent_update.scan`). Wird das widerrufende Paket entfernt, würde ein neues Paket des widerrufenen Schlüssels wieder angenommen. Clients mit installiertem Widerruf lehnen es weiterhin ab.

Nicht geprüft: Stromausfall während der Installation, Neustart des Clients während `checking`, mehrere Geräte mit Anhalten bei gehäuften Fehlern, manipulierte Sicherung beim Rollback. Grenzen: Der Widerruf betraf einen Wegwerfschlüssel, nicht den Wechsel des Release-Schlüssels; die Anzeige im Dashboard wurde nicht angesehen.

## Nachtrag 21.12.2026: Stromausfall am Server

Server 0.17.0 (Stand `842f36b`), VM unter VirtualBox. Der Ausfall wurde in der VM mit `echo b > /proc/sysrq-trigger` erzeugt: sofortiger Kernelneustart ohne Synchronisieren und Aushängen. Kein Ausschalten am Hypervisor; dessen Schreibzwischenspeicher blieb unberührt. Sechs Neustarts (die Fälle 1 und 2 in einem Abbruch; zwei Versuche zu Fall 5 kamen vor Beginn des Schreibens und trafen nichts). Die Weboberfläche war jeweils nach rund 13 Sekunden wieder erreichbar; `integrity_check` nach den Fällen 2 und 3 und am Ende `ok`.

| Fall | Ergebnis |
| --- | --- |
| 1. Direkt nach bestätigtem Upload (25 MB) | bestanden: Datei vollständig, gleiche Prüfsumme |
| 2. Direkt nach Prüfungsende mit `ok` (20 MB) | **NICHT BESTANDEN (C17-032)**: Archiv 0 Byte |
| 3. Mitten in einem Upload (80 MB) | bestanden: alle bestätigten 33 MiB erhalten, Fortsetzung ergibt eine identische Datei |
| 4. Direkt nach normalem Einsammeln (ohne Prüfung) | **NICHT BESTANDEN (C17-032)**: Archiv 0 Byte |
| 5. Während das Prüfungsarchiv geschrieben wird (360 MB) | bestanden: Prüfung bleibt `running`, Durchlauf `unknown`, nichts gesichert; erneutes Einsammeln ergibt ein vollständiges Archiv mit gleichen Prüfsummen |

**C17-032 (P1, Datenverlust):** Das Sammelarchiv wird nicht auf den Datenträger geschrieben (`fsync`), bevor die Datenbank den Erfolg festhält (`exams_close.py`, Schreiben von `.zip.part` und Umbenennen; gleiches Muster in `app.py` beim Einsammeln). Nach einem Ausfall kurz nach Abschluss ist das Archiv leer, obwohl:
- der Abschluss `done`, das Gerät `ok` und die Prüfung gesichert ist,
- der Download mit Status 200 und 0 Byte antwortet,
- erneutes Einsammeln abgelehnt wird („Alle gewählten Geräte sind bereits gesichert“),
- beim normalen Einsammeln der Auftrag `completed` mit `gesichert` bleibt.

Die Abgaben liegen dann nur noch auf den Geräten (beziehungsweise in deren Sicherung bis zur Löschung nach Profilreset). Weil die Prüfung als gesichert gilt, gibt nichts der Lehrkraft Anlass, sie dort zu holen. Korrekturvorschlag: Teildatei und Verzeichnis vor dem Datenbankeintrag mit `fsync` schreiben, für alle Archivpfade; beim Start und vor dem Download fehlende oder leere Archive erkennen.

Nicht geprüft: aus A6 der zugestellte Agentenauftrag beim Ausfall und die Reservierungen nach dem Abgleich; außerdem Ausfall während Datenbankmigration oder Update, Bibliothek, andere Dateisysteme. Die nach dem Neustart fehlgeschlagene Einheit `vboxadd.service` gehört zur VirtualBox-Gasterweiterung und schlug schon bei früheren Starts fehl.

## Nachtrag 21.12.2026: Nachprüfung C17-032

Stand `930e899` auf dem Testserver (`app.py`, `exams_close.py`, `storage.py`; Sicherung `/var/backups/c17-032-20261221`). Gleiches Verfahren wie beim ersten Lauf (`sysrq b` in der VM).

| Fall | Ergebnis |
| --- | --- |
| Serverstart mit den zwei leeren Archiven aus dem ersten Lauf | bestanden: beide erkannt und protokolliert, „QA Strom A“ steht auf `fehler`, heiles Archiv unberührt |
| Download der beiden Archive | bestanden: 409 mit Erklärung |
| Stromausfall direkt nach Prüfungsende (20 MB) | bestanden: Archiv vollständig, gleiche Prüfsumme |
| Stromausfall direkt nach normalem Einsammeln (20 MB) | bestanden: Archiv vollständig, gleiche Prüfsumme |

Je ein Durchlauf. Erneutes Einsammeln eines beschädigten Archivs ist nur durch automatisierte Tests belegt (auf Gerät 3 waren inzwischen neue Prüfungen gelaufen, siehe C17-033). Die Anzeige im Dashboard wurde nicht angesehen. Die übrigen Grenzen des ersten Laufs gelten weiter.

## Nachtrag: C17-033 behoben (21.12.2026)

Korrektur `f673294`: Der Server merkt sich vor dem Wegsichern je Gerät die zuletzt begonnene Prüfung. Hat auf einem Gerät inzwischen eine andere Prüfung begonnen, lehnt „erneut einsammeln“ es ab und nennt den Grund; beginnt die neue Prüfung während des Abholens, werden die geholten Dateien verworfen und das Gerät als `fehler` gewertet. Auch ein abgebrochener oder das Gerät nicht erreichender Start sperrt (bewusst vorsichtig).

Automatisiert: 1309 Tests (236 übersprungen) und Browsertest erfolgreich.

Praktisch (Testserver, Gerät 3 und 4; der Fehlschlag auf Gerät 3 wurde durch kurzzeitiges Entfernen des Transferschlüssels erzwungen):

| Fall | Ergebnis |
| --- | --- |
| Alte Prüfung erneut einsammeln, während die neue läuft | nur Gerät 4 eingesammelt, Gerät 3 ausgenommen |
| Dasselbe nach Ende der neuen Prüfung | ebenso |
| Ausschließlich Gerät 3 wählen | 400 mit Name der neueren Prüfung und Hinweis `sudo schulprofil abgaben`; derselbe Hinweis in der Gerätezeile |
| Neue Prüfung beginnt während des Abholens (Übertragung 30 s angehalten) | Gerät 3 `fehler`, kein neues Archiv |
| Alte Abgabe am Gerät | in der Root-Sicherung auf Gerät 3 vorhanden, Inhalt stimmt |

Die Archive der alten Prüfungen enthielten keine Datei der neuen. Je ein Durchlauf; die Anzeige im Dashboard wurde nicht angesehen.

## Nachtrag: Netzverlust und Adresswechsel am Client (A2, A3; 21.12.2026)

**Grenze:** Gerät 3 ist eine VM mit virtueller Netzwerkkarte ohne WLAN. Geprüft wurden die Netzfolgen eines Wechsels (Verbindung weg, neue Adresse), nicht Funk, Anmeldung am Zugangspunkt oder Roaming. Server mit Stand `f673294`, Agent 0.9.7. Je ein Durchlauf.

| Fall | Ergebnis |
| --- | --- |
| 20 s getrennt, Bildschirm gesperrt, Nachricht und Bildschirmfoto während des Ausfalls | Nachricht nach Rückkehr genau einmal ausgeführt; Foto während des Ausfalls ohne Bild (Fehlerliste), danach normal; Entsperren erfolgreich |
| 25 s getrennt mitten im Einsammeln (40 MB) | Übertragung lief nach Rückkehr weiter, `ok`, SHA-256 gleich |
| 120 s getrennt mitten im Einsammeln | 502 „Von keinem Gerät …“ nach 74 s, kein Archiv, Prüfung läuft weiter; Sperre blieb (`held.json`, nach Rückkehr `screen_lock` wahr); zweiter Abschluss `ok`, SHA-256 gleich |
| Neue Adresse 10.1.1.231 | Agent nach etwa 68 s neu verbunden; Nachricht (nach Wiederverbindung), Sperren, Bildschirmfoto, Entsperren erfolgreich; Einsammeln scheitert mit 502 (Geräteadresse bleibt 10.1.1.100), kein falsches `ok` |
| Abschluss 20 s nach Rückkehr zur alten Adresse | Agent noch nicht neu verbunden (erst nach etwa 57 s): Nachricht, Sperre und Abschlussauftrag `unknown`, Abschluss nach 181 s `unvollstaendig` mit vorhandener Datei; erneutes Einsammeln `ok` |

**A2: bestanden.** **A3: teilweise.** Keine Doppelausführung und kein falsches `ok`, aber ein Prüfungsabschluss erzeugte drei Aufträge `unknown` statt höchstens eines (C17-034).

Ein erster Versuch mit `ip addr` zählt nicht: NetworkManager trug die alte Adresse binnen Sekunden wieder ein. Die wiederholte Prüfung setzte die Adresse zur Laufzeit über `nmcli device modify`; das gespeicherte Profil blieb unverändert. Testdateien, die drei dabei entstandenen Sicherungen und der Test-Admin sind entfernt; die Testprüfungen „QA34“ bis „QA37“ verbleiben auf dem Server.

## Nachtrag: Lasttest auf der Laptop-VM (21.12.2026)

**Grenze:** Server, Gerät 3 (Lastgenerator und echtes Gerät) und die anderen VMs laufen auf einem Laptop; der Server hatte 2 vCPU und 4 GB. Die Messwerte gelten nur für diesen Aufbau und sind **keine Hardwareabnahme**. A9 und Bedingung 3 bleiben auf Zielhardware mit getrenntem Lastgenerator offen. Vom Mac aus ging es nicht: Zum Server kamen über WLAN nur etwa 20 KB/s an (Gerät 3 zum Server etwa 400 MB/s).

Aufbau: 23 simulierte Geräte (echter Agentenkanal mit mTLS, eigener SFTP-Endpunkt je Gerät) und Gerät 3, 3 Lehrkräfte; Stand `f673294` mit Version 0.17.0. Gerät 4 war aus. Ein erster 30-Minuten-Lauf wurde nicht gewertet: Danach reagierte der Server nicht mehr (Anmeldung HTTP 500, kein SSH), der Laptop-Betrieb stand still; Neustart behob es.

| Messgröße | Teil 1: 30 min Mischlast | Teil 2: 8 min Stoßtest | Schwelle |
| --- | --- | --- | --- |
| Server-CPU (Mittel / p95 / Spitze) | 8,2 % / 34 % / 49 % | 8,4 % / 34 % / 49 % | Mittel unter 70 % |
| Arbeitsspeicher belegt (Spitze), Swap | 24 %, 0 | 25 %, 0 | unter 80 % |
| Freier Platz (Minimum) | 47 % | 35 % | mindestens 25 % |
| Threads / offene Dateien / RSS des Dienstes | 22–31 / 48–78 / 79–87 MB, nicht wachsend | 22–31 / 52–78 / 81–93 MB | nicht wachsend |
| Abfragen von Übersicht, Prüfungen, Übertragungen (p95) | unter 0,05 s | – | unter 2 s |
| `POST /api/action` (p95) | 0,9 s (Spitze 30 s) | 15,5 s | unter 2 s |
| Sammelaktion bis zum letzten Gerät | p50 1,7 s, p95 7–36 s, Spitze 93 s | p95 4–6 s, Spitze 93 s | – |
| HTTP 5xx | 5 (`/api/action` 3, `/api/jobs` 2) | 7 | keine unerwarteten |
| Geräteaufträge, doppelt ausgeführt | 4476, 0 doppelt; 23 `unknown` | 997, 0 doppelt; 5 `unknown` | keine Doppelausführung |

**Abgaben und Dateien, Teil 1:** 7 Prüfungen mit Einsammeln, je 2 MiB je simuliertem Gerät: 6 vollständig, alle Prüfsummen stimmten (23 von 23); in der 7. meldete der Server ein Gerät als `fehler` (Verbindung geschlossen), die übrigen 22 stimmten. Keine verlorene Abgabe, kein falsches `ok`. 7 Verteilungen (20 MiB an 24 Geräte): 6 vollständig (23 von 23 korrekt), eine `partial` mit 16 von 23.

**Stoßtest (C17-003):** 57 Uploads zu je 40 MiB, in Runden zu je 8 gleichzeitig von 3 Lehrkräften, während Verteilungen und Aktionen liefen: alle 57 erfolgreich, 1–6 s je Upload, kein 429 bei den Abschnitten, kein Verhungern. Mit dem Stand `UPLOAD_CHUNK_WAIT = 8` des Branches. **Bestanden für diesen Aufbau.**

**Nicht bestanden: keine unerwarteten 5xx.** In beiden Teilen trat `sqlite3.OperationalError: database is locked` auf (Teil 1: 6 Tracebacks, 19 getrennte Agentenkanäle; Teil 2: 10 Tracebacks, 9 getrennte Kanäle): HTTP 500 bei `/api/action` und `/api/jobs`, Aufträge wegen getrennter Kanäle `unknown`. Die Sperre gibt die Anwendung nach 15 s auf (`busy_timeout`). Was sie so lange hält, ist nicht untersucht. Naheliegend, nicht belegt: langsame `fsync`-Zeiten der virtuellen Platte unter Upload-Last. → **C17-037**, Schwere offen; zu klären auf Zielhardware (Platte, `iostat`, `PRAGMA`-Einstellung).

**Unabhängig von der Hardware:** C17-036 (Dateiname mit 32-stelligem Vorsatz, auf Gerät 3 bestätigt). Zu C17-006: Die damals gemessenen rund 20 KiB/s entsprechen der Rate der Strecke vom Prüfrechner zum Server, nicht der Anwendung.

Zurückgebaut (21.12.2026): simulierte Geräte, Testkonten, Testadmin, Hosteinträge, SSH-Konfiguration, `known_hosts`-Einträge, `per_address`, Testuploads, `/root/qa`, Lastgenerator auf Gerät 3. Datenbank `integrity_check` ok. Testprüfungen „LAST *“ samt Archiven bleiben auf dem Server. `app.py` auf dem Server entspricht jetzt dem Branch; Sicherung unter `/var/backups/last-20261221`.

## Nachtrag: C17-037 untersucht (21.12.2026)

Änderung im Entwicklungszweig (`fix(db)`): Lesepfade (`GET /api/jobs`, Statusabfrage) führen `sweep()` nur noch aus, wenn etwas fällig ist; Schreibvorgänge, die länger als 1 s auf die Datenbanksperre warten oder daran scheitern, und Sperren, die länger als 1 s gehalten werden, stehen mit Aufrufstelle im Journal (ohne Parameter). Auf dem Testserver (Laptop-VM, 2 Kerne) wurde der 8-Minuten-Stoßtest dreimal wiederholt:

| Lauf | Stand | Tracebacks `database is locked` | HTTP 500 | Kanäle wegen Datenbankfehler geschlossen |
|---|---|---|---|---|
| vorher | ohne Änderung | 10 | 7 | 9 |
| 1 | `sweep` aus dem Lesepfad, Wartezeiten protokolliert | 14 | 11 | 37 |
| 2 | zusätzlich Haltezeit protokolliert | 14 | 11 | 35 |
| 3 | zusätzlich Commit-Zeit getrennt | 9 | 6 | 18 |

Die Entlastung von `sweep` hat die Fehlerzahl nicht verringert (Schwankung zwischen den Läufen größer als jede Wirkung). **Ursache aus Lauf 3:** Alle 15 gemessenen Sperren über 1 s bestanden fast vollständig aus dem Commit (bis 13,4 s) bei 0,00 s Rechenzeit des Threads. Eine Transaktion hält also die Sperre, während sie auf den Datenträger wartet (`synchronous=FULL`, `fsync`). Im Leerlauf dauert `fsync` auf dem Server 2–3 ms. Die Wartezeiten treten nur auf, solange gleichzeitig große Uploads laufen (jeder 8-MiB-Abschnitt wird mit `fsync` gesichert, `uploads.py`) und die VM-Platte gesättigt ist; die übrigen Schreiber (Heartbeats, Aufträge, Anmeldung) stauen sich dahinter bis zur Wartegrenze von 15 s. CPU lag im Mittel bei 5–6 %, RAM bei 24 %.

**Bewertung:** Der Mechanismus (gemeinsamer `fsync`-Stau) ist belegt, das Ausmaß hängt vom Datenträger ab; ob er auf der Zielhardware auftritt, ist offen. Folgen auf der VM: einzelne HTTP 500 bei Aktionen, Anmeldung und Upload-Beginn, getrennte Kanäle (Geräte verbinden sich neu), einzelne Aufträge `unknown`; nie doppelt ausgeführt. Vorläufig P2, solange die Zielhardware nicht gemessen ist. Mögliche Abhilfen, noch nicht umgesetzt: `SCHULLINUX_SQLITE_SYNCHRONOUS=NORMAL` (im WAL-Betrieb gegen Beschädigung sicher, kann die zuletzt bestätigten Transaktionen kosten, siehe Kommentar in `enable_wal`), Uploads mit geringerer gleichzeitiger `fsync`-Last, Datenbank auf eigenem Datenträger.

Der Testserver läuft nach dem Test mit dem Entwicklungsstand von `app.py` und `agent_server.py` (Sicherung: `/var/backups/last2-20261221`); Lasttestgeräte, Konten, Hosts, `qamon`, `/root/qa` und `~/qalast` auf Gerät 3 sind zurückgebaut. Sechs offene Upload-Sitzungen aus abgebrochenen Testuploads bleiben bis zur 24-h-Bereinigung.

## Nachtrag: Hinweise der Lehrkraft im Dashboard (22.12.2026)

Prüfung am Testserver im Browser (Übersicht „✉ Nachricht“ und Prüfung „Hinweis senden“) mit Gerät 3 (online) und Gerät 4 (ausgeschaltet); Anmeldung als Administrator (Lehrkraftrolle nicht gesondert geprüft).

| Fall | Ergebnis |
|---|---|
| Nachricht an Gerät 3 und 4 (Sonderzeichen, `<b>`, Anführungszeichen, Umlaute) | BESTANDEN. Ergebnis „1 erfolgreich angezeigt, 1 Gerät offline“; Auftrag `success` nach 1 s; Text unverändert im Auftrag, Absender = Konto; Audit-Eintrag vorhanden |
| Mit „Bestätigung verlangen“ | BESTANDEN mit Einschränkung: „angezeigt, wartet auf Bestätigung“, Auftrag `running`; am Gerät ein Fenster des Sitzungsagenten (560×146) vorhanden. Nach 10 min `unknown` (C17-039) |
| Prüfung: „Hinweis senden“ (Eingabefeld 200 Zeichen) | BESTANDEN. Auftrag `success`, Meldung „Hinweis an 1 von 2 Geräten übergeben“ ohne Namen (C17-040) |
| Server: leer, nur Leerzeichen, Text fehlt oder keine Zeichenkette | BESTANDEN. HTTP 400 „Nachricht fehlt“ |
| 1000 Zeichen / 1001 Zeichen | BESTANDEN. angenommen / 400 „höchstens 1000 Zeichen“ |
| Steuerzeichen (BEL, NUL, CR LF) | BESTANDEN. 400 „enthält Steuerzeichen“; Zeilenumbruch und Tabulator sind erlaubt |
| Unbekannte Gerätekennung | Hinweis: HTTP 200 mit leerer Ergebnisliste, kein Fehler |
| Darstellung des Fensters am Gerät | NICHT BEURTEILT. Bildschirmaufnahmen der Test-VM (Dashboard und `xwd`) sind schwarz; nur das Vorhandensein des Fensters wurde bestätigt |

Nicht geprüft: Schülerbestätigung (kein Eingabegerät an der VM), Lehrkraftrolle und Rechte, Safari/Firefox, Bedienung per Tastatur und Screenreader. Testkonto und Prüfung wurden zurückgebaut; der Sitzungsagent von Gerät 3 wurde beendet, um das Fenster zu schließen.

## Nachtrag: C17-038 und C17-040 behoben (22.12.2026)

Änderung im Entwicklungszweig: Die Version in der Seitenleiste wird von `/api/health` geladen; der Prüfungshinweis nennt nicht erreichte Geräte. Browsertest und Gesamtlauf erfolgreich (1303 Unittests, 236 übersprungen). Am Testserver (Dateien eingespielt, Sicherung `/var/backups/ui-20261222`): Anzeige „Management Center 0.17.0“; Hinweis bei laufender Prüfung: „Hinweis an 0 von 2 Geräten gesendet. Nicht erreicht: Terra-Test-02, Terra-Test-1“, rot dargestellt. Gerät 3 war dabei nicht erreichbar, weil ich zuvor dessen Sitzungsagenten beendet hatte und die grafische Sitzung danach fehlte (`graphical: false`); nach Neustart von LightDM waren die Sitzungsagenten wieder da. Beobachtung: Ein beendeter Sitzungsagent, dessen Anmeldesitzung verschwindet, wird erst mit der nächsten Anmeldung ersetzt (bekanntes Verhalten, siehe C17-019/020). Testkonto und Prüfung zurückgebaut.

## Nachtrag: C17-039 behoben (22.12.2026)

Entscheidung (Empfehlung, nicht vom Auftraggeber im Detail vorgegeben): eine angezeigte, nicht bestätigte Nachricht ist kein „unklares Ergebnis“. Der Server schließt sie nach 10 Minuten als `success` mit `unconfirmed: true` ab; das Dashboard zeigt „angezeigt, nicht bestätigt“; ein später Klick zählt noch. Alle anderen laufenden Aufträge ohne Ergebnis werden weiter `unknown`. Am Testserver (Sicherung `/var/backups/c39-20261222`): Nachricht mit Bestätigung an Gerät 3, nach 10 min `status: success`, `executed: true`, `unconfirmed: true`. Die Darstellung im Dashboard ist im Browsertest geprüft, nicht an der echten Auftragsliste. Spätere Bestätigung am Gerät nur im Unit-Test geprüft (kein Eingabegerät an der VM). Gesamtlauf: 1304 Unittests (236 übersprungen), Browsertest erfolgreich. Gerät 3: LightDM neu gestartet, um das offene Fenster zu schließen.

## Nachtrag: C17-037, Upload-Abschnitte begrenzt (22.12.2026)

Änderung im Entwicklungszweig: höchstens zwei Upload-Abschnitte schreiben gleichzeitig (`SCHULLINUX_UPLOAD_WRITERS`); weitere warten bis 8 s, dann 429. Vierter Stoßtest (8 min, Laptop-VM): Tracebacks `database is locked` 7, HTTP 500 5, wegen Datenbankfehler geschlossene Kanäle 10 (vorher 9–14, 6–11, 18–37), Sperren über 1 s gehalten 6 (vorher 15–19), alle Uploads am Ende erfolgreich, kein 429 bei Upload-Abschnitten; `PUT /api/uploads` p95 0,75 s (vorher 1,5 s), Maximum 9,3 s (vorher 20 s). `POST /api/action` weiter bis 17,9 s, zwei HTTP 500, fünf Aufträge `unknown`, keiner doppelt ausgeführt. Haltezeiten (bis 8,4 s) bestehen weiter aus dem Commit, jetzt bei Anmeldung, Audit und Heartbeat. **Bewertung:** gemildert, nicht beseitigt; ein Lauf, Streuung groß. Der Testaufbau hat deutlich schlechtere Netzwerk- und Datenträgerleistung als der Live-Betrieb; C17-037 bleibt bis zur Messung auf Zielhardware P2 (vorläufig). Testserver und Gerät 3 danach zurückgebaut (sechs offene Upload-Sitzungen aus abgebrochenen Testuploads bleiben bis zur 24-h-Bereinigung).

## Nachtrag: C17-036 behoben (21.12.2026)

Korrektur im Entwicklungszweig (`fix(files): verteilte Uploads ohne Speichercode im Dateinamen`): `exec_distribute` (Dateiverteilung) und `_distribute_files` (Dateien beim Prüfungsbeginn) übergeben dem Gerät den Dateinamen ohne den 32-stelligen Speichercode. Zwei Tests (Verteilung und Prüfungsablauf) schlagen ohne die Korrektur fehl und bestehen mit ihr; der alte Prüfungstest erwartete den Namen mit Code. Vollständiger Lauf: 1310 Tests (236 übersprungen) und Browsertest erfolgreich. Bereits verteilte Dateien behalten ihren Namen.

**Nachprüfung am Testserver (21.12.2026):** Patch eingespielt (Sicherung `/var/backups/c17-036-20261221`), Dienst aktiv, keine Tracebacks.

| Fall (Gerät 3) | Ergebnis |
|---|---|
| Upload `qa-verteilung.txt`, Verteilung an Gerät 3 | BESTANDEN. Zustand `done`; in `/srv/schullinux-transfer/unterricht` und `~/Unterricht` heißt die Datei `qa-verteilung.txt`, Inhalt korrekt |
| Upload `qa-pruefungsstart.txt`, Prüfungsstart mit Datei | BESTANDEN. Prüfung läuft (201); im Transferordner heißt die Datei `qa-pruefungsstart.txt` |
| Datei des Prüfungsstarts in `~/Unterricht` | NICHT BEURTEILT. Zum Prüfzeitpunkt (rund 1 min nach Start) dort noch nicht synchronisiert; nicht weiter abgewartet |

Prüfdaten, QA-Admin und Testdateien anschließend entfernt, Prüfung beendet.

## Nachtrag 21.12.2026: Nachprüfung C17-019 und C17-020

Stand `406564d`. Server: `app.py` als Patch eingespielt (Sicherung `/var/backups/c17-019-fix-20261221`). Agent 0.9.3 (Entwicklungsschlüssel) über den Server an Gerät 3 und 4 verteilt, beide `success`, Fähigkeiten vollständig nach 15 s.

| Fall (Gerät 3) | Ergebnis |
|---|---|
| Sitzungsagent mit Schülerrechten beendet, Bildschirmsperre aktiv (zweimal) | BESTANDEN. Sperrfenster nach 2,7 s und 2,5 s wieder da |
| Dasselbe bei Eingabesperre | BESTANDEN. Server meldet `input_lock: true`, Protokoll „wiederhergestellt“; Dauer nicht gemessen (kein Vollbildfenster) |
| Root-Agent und Sitzungsagent gleichzeitig beendet | BESTANDEN mit Einschränkung: Sperre erst nach 15,1 s wieder da (systemd-Neustart nach 10 s) |
| Entsperren durch die Lehrkraft, 15 s später | BESTANDEN, keine Sperre |
| `schullinux-unlock` am Gerät während der Sperre, 15 s später | BESTANDEN, keine Sperre |

Nicht wiederholt: Abbruch auch des Aufsehers (unverändert: kein Sitzungsagent bis zur nächsten Anmeldung). Eine Meldung an die Lehrkraft gibt es weiterhin nicht.

| Fall (Geräte 3 und 4) | Ergebnis |
|---|---|
| Automatisches Ende, Server 30 s vor dem Ablauf für 4 Minuten angehalten | BESTANDEN. Agenten 78 s nach dem Start verbunden, Ende 3 s später; Nachricht, Sperre und Abschluss-ID `success`, Gerät 3 `ok`, Gerät 4 `unverifiziert` (erwartet) |

### Gesamtbewertung

**Urteil (Stand 23.12.2026): BLOCKIERT.** Offen sind C17-045 (P1, nur für ein Release), C17-037 (P2) und C17-003 (P2, nur noch auf Zielhardware) sowie die Bedingungen unten. „Nicht ausgeführt“ zählt nicht als bestanden. Das Urteil wechselt auf **FREIGABEFÄHIG MIT AUFLAGEN**, sobald die Bedingungen erfüllt sind; ein Befund P2 oder höher bleibt dann nicht offen.

Geprüft wurde über mehrere Stände; die Korrekturen sind in `main`. Testumgebung: Testserver Debian 13 (VM), zwei Ubuntu-26.04-Testclients (Geräte 3 und 4), Pakete mit dem Entwicklungsschlüssel `5ea374e86d65911c` signiert. Korrekturen und ein Teil der Nachprüfungen stammen von derselben Instanz (Claude); für diese gibt es keine unabhängige Zweitprüfung.

**Pflichtprüfungen**

| Pflichtprüfung | Stand | Anmerkung |
| --- | --- | --- |
| HTTPS-Upload, Wiederaufnahme, SHA-256 | **bestanden an der Schnittstelle** | 100 MiB in 8-MiB-Teilen (23.12.). Offen: über das Dashboard im Browser. |
| Dateiübertragung, Bibliothek, Kontingente | **teilweise** | Bibliothek, Quote, Einzelgrenze, Reservierungen, Einsammeln (nach C17-049) bestanden. Verteilung an viele Geräte im Lasttest an der Netzgrenze der VM gescheitert; Gesamtgrenze nicht geprüft. |
| Zertifikatserneuerung, Widerruf, Wiederanmeldung | **bestanden** | Grundablauf, Abbruchfälle, abgelaufenes Zertifikat, Serverabsturz, Client-Neustart. |
| Prüfungsabschluss, Archiv, Datensicherheit | **teilweise** | Mischbetrieb, Archiv, Nachsammeln, automatisches Ende, Neustarts bestanden; 24 überwiegend simulierte Geräte `ok`. Offen: viele echte Geräte. |
| Profil-Reset mit Sicherung der Abgaben | **bestanden** | Gerät 4 mit Neustart (23.12.). |
| Agent-Update, Rückstufung, Mischbetrieb | **teilweise** | Update, Rückstufung, Fehlerpfade, voller Datenträger, widerrufener Schlüssel, Rollout bis 0.9.14 bestanden. Offen: Stromverlust am Client. |
| Serverneustart, Netzunterbrechung, Prozessabbruch | **teilweise** | Serverneustart, Stromausfall Server, Prozessabbruch, Adresswechsel bestanden. Offen: echter WLAN-Funkwechsel. |
| Browserkompatibilität | **teilweise** | Chrome (1280/820/390 px) bestanden. Safari (Mac, iPad) und Firefox von Andreas anhand der Prüfliste abgearbeitet (23.12.2026), in den Server-Logs nur teilweise belegt (Nachtrag „Browserprüfung“). Edge nicht geprüft. |
| Lasttest | **teilweise** | 25 Geräte (überwiegend simuliert) auf VMs; keine Hardwareabnahme. |
| Kompatibilität mit v0.16.0 | **bestanden** | Stand 21.12.2026; nach den späteren Änderungen nicht wiederholt. |
| Async-Server als künftiger Standard | **nicht bewertet** | Empfehlung: Thread-Server bleibt Standard. |
| Bestehende Unterrichtsfunktionen erhalten | **bestanden (Stichprobe)** | |

**Befunde**

| ID | Einstufung | Gegenstand | Stand |
| --- | --- | --- | --- |
| C17-001 | – | Version und Paketidentität | von der Entwicklung behoben; Update und Rückfall am echten Server bestanden (P17-UPDATE-01, P17-ROLLBACK-01) |
| C17-002 | – | Praktische Pflichtnachweise | Gegenstand dieser Abnahme, siehe oben |
| C17-003 | P2 | Upload-Zeitlimits bei belegten Plätzen (100/200 Clients) | am Testserver nachgeprüft (Nachtrag), Zielhardware offen |
| C17-004 | – | Versionierte Sperrdatei | behoben |
| C17-005 | P2 | Wiederherstellungsauftrag meldete `restored` als Fehler | **behoben**, Commit `99f51e2`, Praxis (Gerät 3, Gerät 4) bestanden |
| C17-006 | war P1, jetzt P3 | HTTPS-Chunk-Upload ohne Antwort | Ursache Messaufbau (langsames Netz); 100 MiB im schnellen Netz an der Schnittstelle bestanden (23.12.2026); Auflage offen: Zeitlimit der Oberfläche bei langsamen Strecken |
| C17-007 | war P1 | Zustellzeit/Fähigkeitsmeldung nach Agentenstart (107 s) | **behoben**, Commits `9b37b52`, `b05446b`, Agent 0.9.1; Praxis: Fähigkeiten nach 7 s (eine Messung), Konsistenz von `delivered_at` bestanden |
| C17-008 | P2 | Eingabesperre scheitert bei aktivem Bildschirmschoner | **behoben**, Commit `1c4336e`, Agent 0.9.1; Praxis auf beiden Geräten bestanden; nicht geprüft: Sperr-/Anmeldebildschirm, echte Tasten |
| C17-009 | P3 | Leeres Archiv und Prüfung `ended`, wenn alle Geräte scheitern | behoben, praktisch nachgewiesen (21.12.2026) |
| C17-010 | P3 | Installer behält unlesbare `transfer.json` ohne Prüfung | behoben, praktisch nachgewiesen (21.12.2026) |
| C17-011 | P2 | Agent nimmt nach nach der Übergabe gescheitertem Update keine Aufträge an | **behoben**, Commit `f52c727`, Agent 0.9.1; Praxis mit Handpatch bestanden, im Rollout 0.9.1 nicht erneut ausgelöst |
| C17-012 | P3 | Rückstufung nur einstufig | offen |
| C17-013 | P3 | Fähigkeiten `/`-Block nach Serverwechsel bis zu 1 h | offen |
| C17-014 | P3 | Update startet den laufenden Session-Agenten nicht neu | **behoben**, Commit `d220978`, Agent 0.9.2; Praxis (Update, Sperre, Wiederherstellung) bestanden; erste Sitzung nach 0.9.2 braucht noch eine Anmeldung |
| C17-015 | P3 | Upload-Sitzung nach Verbindungsabbruch kurz gesperrt (bis 61 s) | behoben (`7dba793`), am Testserver praktisch nachgewiesen |
| C17-016 | P3 | Navigation auf 390 px kaum bedienbar, Titel/Dateifeld überlappen | offen |
| C17-017 | P3 | Inline-Style von der CSP blockiert | behoben (siehe C17-042, `9dceb91`) |
| C17-018 | P3 | `/favicon.ico` liefert 404 | behoben (`20ae5a0`), am Testserver praktisch nachgewiesen |
| C17-019 | P2 | Beenden des Sitzungsagenten hebt die Bildschirmsperre auf | behoben: Sperre wird wiederhergestellt, Sitzungsagent neu gestartet und die Lehrkraft gewarnt (Agent 0.9.6), praktisch nachgewiesen |
| C17-020 | P2 | Nachgeholtes automatisches Ende ohne Nachricht und Sperre (Agenten noch nicht verbunden) | behoben, praktisch nachgewiesen |
| C17-021 | P3 | Falsche Warnung „Beim Start nicht erreicht“ | behoben (`842f36b`), auf dem Testserver nachgewiesen (= C17-028) |
| C17-022 | P2 | Ausgeblendetes Sperrfenster bleibt weg, Server meldet weiter gesperrt | behoben (Agent 0.9.4), nach Rollout auf Gerät 3 und 4 praktisch nachgewiesen |
| C17-023 | P3 | Geräteverwaltung zeigt beim Zertifikat den Fehler eines früheren, verworfenen Erneuerungsantrags weiter an | behoben (`20ae5a0`), am Testserver praktisch nachgewiesen |
| C17-024 | P1 | Nach Client-Neustart (Profilreset) gilt eine leere Abgabe als vollständig | behoben (`b092f9e`), auf Gerät 3 praktisch nachgewiesen; seit 23.12.2026 auf beiden Testgeräten auf Stand `main` |
| C17-025 | P3 | Gerätezustand des Abschlusses nach Serverneustart bleibt `fetched` | behoben (`cb8ce1f`), am Testserver praktisch nachgewiesen |
| C17-026 | P2 | Abgaben der vorigen Prüfung landen ohne Neustart im Archiv der nächsten | behoben (`9245dc3`), auf Gerät 3 praktisch nachgewiesen; seit 23.12.2026 auf beiden Testgeräten auf Stand `main` |
| C17-027 | P3 | Verteilte Dateien mit Kennung im Namen, ohne Umlaute, Doppel bei erneuter Verteilung | behoben, auf Testserver und Gerät 3 nachgeprüft |
| C17-028 | P3 | Prüfungskarte meldet im Agentenbetrieb erreichte Geräte als „nicht erreicht“ | behoben (`842f36b`), auf dem Testserver praktisch nachgewiesen |
| C17-029 | P3 | Nach Agentenabbruch während einer Sperre wird sie nicht festgehalten | behoben (`f2bff8d`, Agent 0.9.8), auf Gerät 3 praktisch nachgewiesen |
| C17-030 | P3 | Voller Datenträger beim Update meldet `failed` mit Systemmeldung | behoben (`336dfea`, Agent 0.9.12), auf Gerät 3 praktisch nachgewiesen |
| C17-031 | P3 | Server-Widerruf hängt am Verbleib des widerrufenden Pakets | behoben (`c1b9d6a`), am Testserver praktisch nachgewiesen |
| C17-032 | P1 | Sammelarchive nach Stromausfall leer, gelten weiter als gesichert | behoben (`930e899`), auf dem Testserver praktisch nachgewiesen |
| C17-033 | P2 | Erneutes Einsammeln nach einer späteren Prüfung ordnet deren Abgaben der älteren zu (aus dem Quelltext) | behoben (`f673294`), am Testserver nachgeprüft |
| C17-034 | P3 | Nach einem Adresswechsel zeigt der Server den Agenten rund eine Minute weiter als „verbunden“; Aufträge in dieser Zeit enden `unknown` und werden nicht wiederholt, ein Prüfungsabschluss dauert dann 3 min und wird `unvollstaendig` | behoben (PING-Prüfung vor Zustellung, 5 s Stille) und auf Gerät 3 verifiziert |
| C17-035 | P3 | Einsammeln und Verteilen nutzen die eingetragene Geräteadresse; bekommt das Gerät eine neue, scheitern sie, während Liveaktionen weiter funktionieren. Voraussetzung (feste Adresse oder Name) ist nicht dokumentiert, die Oberfläche weist nicht darauf hin | dokumentiert (`docs/FILE_TRANSFER.md`, Abschnitt „Adressen der Geräte“) und praktisch bestätigt (siehe Nachtrag: Einsammeln scheitert ehrlich, Wiederholung nach Rückkehr der Adresse vollständig); Oberflächenhinweis im Gerätedialog, in der Abgabenübersicht und im Dialog „Prüfung beenden“ umgesetzt und am Testserver geprüft (siehe Nachtrag) |
| C17-036 | P2 | Über Hochladen verteilte Dateien heißen auf dem Gerät `<32 Zeichen>-Name` (Schülerordner `~/Unterricht`); gleiches Verhalten auf `main`, Bibliotheksverteilung nicht betroffen | behoben und am Testserver nachgeprüft (siehe Nachtrag) |
| C17-037 | P2 (vorläufig) | Unter Last (25 Geräte, 3 Lehrkräfte) `database is locked`: HTTP 500 bei Aktionen und Auftragsabfragen, Agentenkanäle werden getrennt, Aufträge `unknown`; in beiden Läufen auf der Laptop-VM reproduziert, Ursache offen | **offen**: Ursache eingegrenzt (Commit-`fsync` unter gleichzeitigen Uploads), Upload-Abschnitte auf 2 begrenzt; im Lauf vom 22.12. kein `database is locked` mehr, Abstand zur Fehlergrenze gering; Zielhardware offen |
| C17-038 | P3 | Das Dashboard zeigt in der Seitenleiste fest „Management Center 0.15.0“ (`static/index.html`), unabhängig von der Serverversion | behoben, am Testserver nachgeprüft (Anzeige 0.17.0) |
| C17-039 | P3 | Nachricht mit „Bestätigung der Schüler verlangen“: Ohne Bestätigung am Gerät wird der Auftrag nach 10 Minuten `unknown` („Kein eindeutiges Ergebnis“), obwohl das Fenster angezeigt wurde (`executed: true`); für die Lehrkraft nicht von einem Fehler zu unterscheiden | behoben, am Testserver nachgeprüft |
| C17-040 | P3 | Hinweis an Prüflinge: Ergebnis „Hinweis an 1 von 2 Geräten übergeben“ nennt das nicht erreichte Gerät nicht (der Prüfungsstart nennt es) | behoben, am Testserver nachgeprüft |
| C17-041 | Umgebung | Gerät 3: virtuelle Platte meldete unter rund 500 MB Testschreiblast E/A-Fehler, Wurzeldateisystem `emergency_ro`; Produktfehler nicht belegt, nach Neustart wieder in Ordnung | geklärt als Prüfumgebung (keine Wiederholung bei 2 × 40 MiB) |
| C17-042 | P3 | `static/index.html` enthielt ein Inline-`style`-Attribut (Feld „Gleichzeitig“ der Agentenverwaltung); die eigene CSP (`style-src 'self'`) blockiert es, bei jedem Laden eine Konsolenfehlermeldung, die Breite wurde nicht angewendet | behoben (Klasse `au-narrow`, Test gegen Inline-Stile), am Testserver nachgeprüft (Konsole leer) |
| C17-043 | Prozess | Der Entwicklungszweig `fix/c17-007-delivered-at` enthält den Abnahmekandidaten `c51f7ea` (C17-001, C17-003, C17-004: Release-Dateien, Platzreservierung für kurze Aufrufe in `transfers.py`) nicht; ein Gesamtabgleich Repository gegen Testserver zeigte, dass der Server bis dahin die Platzreservierung hatte und der Zweig sie nicht | erledigt: zusammengeführt (`7f79ce9`, 1321 Tests), C17-003 am Testserver neu geprüft |
| C17-044 | Umgebung | Der Testserver (emulierte VM auf dem Mac) liefert nach außen nur rund 0,12 MB/s (TCP, 2,4 MB in 20 s), in Richtung Server rund 8 MB/s; Verteilungen von 20 MiB und Archiv-Downloads scheitern bzw. dauern Minuten | Umgebungsgrenze, kein Produktfehler belegt; Verteilen und Herunterladen auf Zielnetz wiederholen |
| C17-045 | P1 (nur für ein Release) | Alle Agentenpakete 0.7.0 bis 0.9.7 und beide Installationspakete (0.14.2, 0.16.0) sind ausschließlich mit dem Entwicklungsschlüssel `5ea374e86d65911c` signiert; `deployment/release-keys.txt` ist leer, `deployment/trust/` enthält nur den Entwicklungsschlüssel. `check --release` und `debcheck --release` schlagen fehl (0.9.7, 0.16.0 und Vertrauensanker) | **offen**: Release-Schlüssel `ab3e0e03b98a5a20` erzeugt und freigeschaltet (23.12.2026), noch kein Paket damit signiert, Entwicklungsschlüssel nicht widerrufen |
| C17-046 | P3 | `agentpkg.py check` bricht bei beschädigtem `package.tar.gz` mit Traceback (`tarfile.ReadError`) statt mit einer Fehlermeldung ab (Exit 1, Paket wird abgelehnt) | behoben, Regressionstest |
| C17-047 | P3 | Nach dem Übergang meldet `check --release` für jedes noch im Ordner liegende, mit dem Entwicklungsschlüssel signierte ältere Paket (hier 0.9.8) "Signatur stimmt mit keinem vertrauenswürdigen Schlüssel überein" und endet mit Exit 1; nur ein Ordner mit dem Release-Paket besteht (Exit 0) | behoben im Code (Hinweis und `docs/RELEASING.md`) |
| C17-048 | P3 | Abgebrochene SFTP-Übertragungen lassen `.part-*`-Dateien in der Ablage des Geräts liegen (Gerät 3: 5 Dateien, zusammen rund 35 MB, aus den Abbruchtests); weder Server noch Abgleich räumen sie auf | behoben, auf Gerät 3 nachgeprüft |
| C17-049 | P1 | Größenprüfung vor dem Abruf verwirft jede Datei (`sftp` zeigt `?` als Linkanzahl) | behoben (`aab501b`), am Testserver nachgeprüft |
| C17-050 | P3 | Abschnitt mit falschem Offset bekommt teilweise 502 von Nginx statt 409 | behoben (`4aa1879`), am Testserver nachgeprüft |
| C17-051 | P3 | Abgelaufene Teildatei wird erst als verwaist gelöscht (nur bei Frist unter 24 h spürbar) | behoben (`4aa1879`), am Testserver nachgeprüft |
| C17-052 | P3 | Root-Helfer endet mit `BrokenPipeError`, wenn der Aufrufer die Verbindung schon geschlossen hat; die Instanz bleibt als fehlgeschlagene Unit stehen | behoben (`4aa1879`, Agent 0.9.15), auf Gerät 3 nachgestellt und nachgeprüft |
| C17-053 | P2 | `scripts/update.sh` behält bei jedem Update eine Vollkopie aller Daten (auf dem Testserver je rund 3,1 GB, samt Abgaben) und löscht alte nie; unter 2 GB freiem Platz (Reserve) wird jeder Upload abgelehnt | behoben (`scripts/update.sh`), Update-Test lokal und auf dem Testserver (Linux, temporäres Verzeichnis, 23.12.2026) bestanden; ein echtes Update mit dem neuen Skript steht aus |
| – | P3 | Hinweisfeld der Fernsteuerung als großes Quadrat; Client-Paket 0.13.2 ohne `--reenroll`; Anmeldeziel 8443 in der Doku | offen, seit dem Erstbefund nicht erneut geprüft |

**Bedingungen für FREIGABEFÄHIG MIT AUFLAGEN**

| Nr. | Bedingung | Stand 23.12.2026 |
| --- | --- | --- |
| 1 | Korrekturen in `main`; Server und Agent mit dem Release-Schlüssel gebaut und signiert (`check --release`, `debcheck --release` fehlerfrei) | Korrekturen in `main`; Signatur **offen** (C17-045) |
| 2 | Prüfungsabschluss geprüft, C17-026 auf allen Geräten ausgerollt, C17-033 behoben | erfüllt für die beiden Testgeräte (Gerät 3 auf Stand `main`; Gerät 4 ebenso bis auf die Änderung an C17-052) |
| 3 | C17-003 am echten Server bestätigt und Lasttest mit 25 Geräten bestanden | C17-003 erfüllt (Testserver); Lasttest auf Zielhardware **offen** |
| 4 | Safari (Mac, iPad) und Firefox geprüft; C17-016 für Tablets bewertet | **teilweise**: laut Andreas alle Punkte abgearbeitet, Menü noch unübersichtlich (später); Einzelergebnisse nicht erfasst, mehrere Schritte nicht in den Logs belegt |
| 5 | Upload von 100 MiB in 8-MiB-Teilen im schnellen Netz | erfüllt an der Schnittstelle (23.12.); Zeitlimit der Oberfläche nicht geprüft |

**Auflagen nach der Freigabe (P3, nicht blockierend):** C17-012, C17-013, C17-016, Zeitlimit der Oberfläche (C17-006) und die Kleinbefunde.

**Nächste Schritte:** Lasttest und C17-037 auf Zielhardware; C17-053 bei einem echten Update nachprüfen; in den Logs nicht belegte Browser-Schritte; beim Ausrollen auf weitere Geräte den Stand je Gerät prüfen; zuletzt mit dem Release-Schlüssel signieren. Oberflächenarbeit (C17-016) nur mit REA. Keine Veröffentlichung, keine Produktivinstallation und kein Pushen ohne ausdrückliche Freigabe.

### Nachtrag 22.12.2026: C17-034 behoben und geprüft

Fix: Vor einer ungefragten Zustellung sendet der Server ein PING, wenn der Kanal länger als 5 s nichts gehört hat; ohne Antwort in 3 s wird der Kanal verworfen und der Auftrag bleibt `pending`. Test auf Gerät 3 (Adresse zur Laufzeit von 10.1.1.100 auf 10.1.1.231 gewechselt, automatische Rücknahme nach 150 s): Der Server löste den Auftrag „entsperren“ im Moment, in dem 10.1.1.100 nicht mehr antwortete, aus. Ergebnis: `success`, `executed true`, nach 8,8 s (vorher `unknown` nach rund 90 s). Der Kanal wurde einmal als nicht antwortend verworfen (Protokoll), keine Tracebacks, Gerät danach wieder mit 10.1.1.100 verbunden. Nicht wiederholt: Prüfungsabschluss im Adresswechsel, mehrere Geräte gleichzeitig.

### Nachtrag 22.12.2026: Prüfungsabschluss beim Adresswechsel (nach dem Fix C17-034)

Aufbau: laufende Prüfung auf Gerät 3, Adresse zur Laufzeit von 10.1.1.100 auf 10.1.1.231 gewechselt (automatische Rücknahme nach 150 s); der Abschluss mit Einsammeln und Sperre wurde ausgelöst, sobald 10.1.1.100 nicht mehr antwortete. Ergebnis: Abschluss in 7 s angenommen, Abschlussvorgang `done` nach 6 s, Gerät `ok` (Abgabe-Abschluss mit Manifest verifiziert), Aufträge `abgabe-abschluss` (4 s), `screen-lock` (2 s) und Nachricht (1 s) `success`, Bildschirm gesperrt. Vor dem Fix: drei Aufträge `unknown`, Dauer 3 min, `unvollstaendig`. Nach der Rücknahme der Adresse Gerät wieder verbunden, Entsperren erfolgreich, keine Tracebacks. Nicht geprüft: mehrere Geräte gleichzeitig, Adresswechsel mitten im Einsammeln (Dateiübertragung per SFTP nutzt die eingetragene Adresse, siehe C17-035). Der erste Versuch scheiterte am Prüfaufbau (Skript auf dem Gerät gelöscht, Einheit `qa-sw` blieb als fehlgeschlagen stehen), nicht am Produkt.

### Nachtrag 22.12.2026: mehrere Geräte gleichzeitig beim Adresswechsel (simuliert)

Es steht nur ein echtes Gerät zur Verfügung (Gerät 4 ausgeschaltet); der Fall wurde deshalb mit simulierten Agentenkanälen gegen den echten Server (`manage.py serve`, temporäre Datenbank, echtes mTLS, Loopback) geprüft. **Simulation, keine echte Netzumstellung.** Aufbau: 12 Kanäle verbunden und 9 s still; 8 davon verstummen (lesen und senden nichts mehr, Verbindung bleibt offen, wie bei einem Adresswechsel ohne Verbindungsabbau) und bauen nach 12 s eine neue Verbindung auf; sofort danach eine Sammelaktion „Nachricht“ an alle 12.

| | ohne Prüfung (`PROBE_AFTER` 9999) | mit Fix (5 s) |
|---|---|---|
| Dauer bis alle Aufträge abgeschlossen | 89,8 s | 12,2 s |
| Aufträge | 4 `success`, 8 `unknown` | 12 `success` |
| Zustellung an die 4 gesunden Geräte | sofort | 0,1 s |
| Zustellung an die 8 verstummten Geräte | an tote Verbindung, nie empfangen | nach der Neuverbindung (11,9 s) |
| Empfang je Gerät | 0 (stumm), 1 (gesund) | genau 1 |

Keine Doppelzustellung, gesunde Geräte werden durch die Prüfung nicht verzögert. Nicht geprüft: echte Funkumgebung, Prüfungsabschluss mit mehreren Geräten im Adresswechsel, mehr als 12 Kanäle. Prüfskript: Scratchpad der Sitzung (nicht im Repository).

### Nachtrag 22.12.2026: Prüfungsabschluss mit mehreren Geräten im Adresswechsel (simuliert)

Wie beim vorigen Nachtrag mit 12 simulierten Agentenkanälen gegen den echten Server (`manage.py serve`, temporäre Datenbank, echtes mTLS, Loopback; **Simulation**, nur ein echtes Gerät vorhanden). Ablauf: Prüfung mit 12 Geräten gestartet; 12 s später verstummen 8 Kanäle (Verbindung offen, keine Lese- oder Sendeaktivität), sie verbinden sich nach 14 s neu; sofort danach Abschluss mit Einsammeln und Sperre. Die Simulationsgeräte beantworten `abgabe-abschluss` wie der Agent (Manifest mit Abschluss-ID). Die SFTP-Dateiübertragung ist in dieser Umgebung nicht eingerichtet, daher scheitert das Einsammeln erwartungsgemäß für alle Geräte („Dateiübertragung ist nicht konfiguriert“); geprüft wird der Teil über den Agentenkanal.

| | ohne Prüfung (`PROBE_AFTER` 9999) | mit Fix (5 s) |
|---|---|---|
| Anfrage „Prüfung beenden“ kehrt zurück nach | 90,6 s | 14,7 s |
| alle Aufträge abgeschlossen nach | 100,7 s | 14,7 s |
| `abgabe-abschluss` (12) | 9 `success`, 3 `unknown` | 12 `success` |
| `screen-lock` (12) | 4 `success`, 8 `unknown` | 12 `success` |
| Nachrichten (24) | 16 `success`, 8 `unknown` | 24 `success` |
| `abgabe-beginn` (12) | 4 `success`, 8 `unknown` | 12 `success` |
| doppelt zugestellt | 0 | 0 |

Mit dem Fix erreichen alle Aufträge ihr Gerät genau einmal; die Wartezeit entspricht der Neuverbindung der verstummten Geräte (14 s). Offen/nicht geprüft: Einsammeln über SFTP bei geänderter Adresse (C17-035, dokumentierte Voraussetzung feste Adresse), echte Funkumgebung, mehr als 12 Geräte. Auffällig: Im Lauf ohne Fix endeten auch acht `abgabe-beginn`-Aufträge als `unknown`; die Ursache dafür wurde nicht weiter untersucht (der Lauf ohne Fix dient nur dem Vergleich). Prüfskript: Scratchpad der Sitzung (nicht im Repository).

### Nachtrag 22.12.2026: Adresswechsel mitten im Einsammeln (Gerät 3): teilweise geprüft, Gerät danach ausgefallen

Aufbau: Prüfung auf Gerät 3, nach dem Start Abgabedateien (zufällige Daten, 240 bis 490 MB in `~/Abgabe`, bis in den SFTP-Chroot synchronisiert), Abschluss mit Einsammeln und Sperre. Ein Beobachter auf dem Gerät erkannte die erste SFTP-Verbindung des Servers und entfernte 3 bis 6 s später per `ip addr del` die Adresse 10.1.1.100 (zusätzlich 10.1.1.231).

| Lauf | Dateien | Dauer des Abschlusses | Ergebnis |
|---|---|---|---|
| 1 | 3 × 80 MiB | 17 s | `ok`, Archiv mit allen drei Dateien |
| 2 | 4 × 95 MiB + 1 × 90 MiB | 151 s | `ok`, Archiv mit allen fünf Dateien, SHA-256 aller Dateien identisch mit den Quelldateien |
| 3 | 3 × 90 MiB | 45 s | `ok`, vollständig |

**Einschränkung:** Der Test hat den beabsichtigten Fall (Adresse dauerhaft weg, Einsammeln scheitert) **nicht** hergestellt. Gerät 3 bezieht die Adresse per DHCP (Profil `netplan-enp0s3`, Methode `auto`); NetworkManager setzte 10.1.1.100 nach kurzer Zeit wieder, auch nach 150 s und 420 s Sollausfall war 10.1.1.100 neben 10.1.1.231 vorhanden (Lauf 3: Ping auf 10.1.1.100 beim Nachprüfen erfolgreich). Gesichert ist daher nur: Bei kurzer Unterbrechung der Adresse während der Übertragung wird das Einsammeln verzögert (Lauf 2: 151 s), schließt aber vollständig und prüfsummengleich ab; keine Teilarchive, kein falsches `ok`, keine Löschung auf dem Gerät. Die dauerhafte Adressänderung (C17-035) bleibt unter diesem Aufbau ungeprüft. Auch die Messungen zu C17-034 oben beruhen auf einer Adresse, die für einige Sekunden bis Minuten fehlte; die Aussage für den Kanal (verstummter Kanal wird erkannt, Auftrag bleibt `pending`) bleibt davon unberührt.

**Befund C17-041 (Prüfumgebung, kein Produktfehler belegt):** Während der Läufe (rund 500 MB Schreiblast durch meine Testdateien, davon ein Teil zeitgleich zu Synchronisation und Einsammeln) meldete Gerät 3 E/A-Fehler der virtuellen Platte (`I/O error, dev sda`, `Aborting journal on device sda2-8`, danach `emergency_ro`): Das Wurzeldateisystem ist schreibgeschützt, `~/Abgabe` nicht beschreibbar, journald schreibt nicht mehr. Ursache nicht geklärt (Laptop-VM, Plattenspeicher des Hosts), Gerät benötigt Neustart und Dateisystemprüfung. Hinweis für die Zielhardware: Dateisystemfehler schlagen auf einem Gerät hart durch; die Synchronisation (`schullinux-transfer-sync`) sollte dann `complete=false` im Manifest melden (nicht geprüft). Server: zwei bekannte `database is locked`-Fehler in `agent_update.loop` („Updateplanung fehlgeschlagen“, C17-037) in dieser Zeit.

Aufräumen: QA-Administrator und Prüfungen beendet; Testdateien (`qb-*`, `qc-*`, `qd-*`) liegen noch auf Gerät 3 (Dateisystem schreibgeschützt).

### Nachtrag 22.12.2026: Adresswechsel vor dem Einsammeln, Wiederholung mit fester Adresse (Gerät 3, nach Neustart): bestanden

Aufbau: Gerät 3 neu gestartet (Dateisystem wieder `rw`, C17-041 nicht erneut aufgetreten). Prüfung gestartet, zwei Dateien mit Zufallsdaten (2 × 40 MiB) in `~/Abgabe`. Die Adresse wurde dauerhaft gewechselt: `nmcli device modify enp0s3 ipv4.method manual ipv4.addresses 10.1.1.231/24 …`; 10.1.1.100 war danach nicht mehr erreichbar (Ping 8 von 8 Mal ohne Antwort, 10.1.1.231 antwortete). Dann Prüfung mit Einsammeln und Sperre beendet; nach 240 s Rücknahme mit `nmcli device reapply`.

| Schritt | Ergebnis |
|---|---|
| Agent während des Wechsels | `verbunden` (neuer Kanal über 10.1.1.231) |
| Abschluss beenden (Einsammeln, Sperre, Nachricht) | nach 9 s Antwort `502` „Von keinem Gerät konnten Abgaben eingesammelt werden. Es wurde kein Archiv angelegt.“ |
| Abschlussübersicht | Zustand `failed`, Gerät 3 `fehler` („Connection closed“), kein falsches `ok`, kein leeres Archiv |
| Aufträge `abgabe-abschluss`, `screen-lock`, `message` | alle `success` nach 1 bis 2 s (Liveaktionen folgen der neuen Adresse, Fix C17-034 wirksam) |
| Rückkehr der Adresse, erneutes Einsammeln (`closure/recollect`) | nach 57 s `done`, Gerät 3 `ok` (Verifikation `abschluss-id`), Versuch 2 |
| Inhalt des Archivs | beide Dateien vorhanden, SHA-256 identisch mit den Quelldateien (`3ae8aae0f783…`, `190ab3d4c611…`) |
| Entsperren nach dem Test | `success` in 0,7 s |

Damit ist C17-035 praktisch bestätigt: Bei geänderter Adresse scheitert das Einsammeln sichtbar und ohne Datenverlust, die Abgaben bleiben auf dem Gerät und lassen sich nach Rückkehr der Adresse vollständig nachholen. Die dokumentierte Voraussetzung (feste Adresse oder Name) bleibt nötig. Offen: Oberflächenhinweis (der Wechsel mitten in der Übertragung ist im folgenden Nachtrag geprüft). Aufräumen: QA-Administrator entfernt, Testdateien gelöscht (`~/Abgabe` leer), Adresse zurück auf 10.1.1.100, Server ohne Traceback.

### Nachtrag 22.12.2026: Adresswechsel mitten in der SFTP-Übertragung (Gerät 3): bestanden

Aufbau: Prüfung gestartet, danach 4 × 80 MiB Zufallsdaten in `~/Abgabe`. Ein Wächter auf dem Gerät erkannte die erste SFTP-Verbindung des Servers und setzte 3 s später die Adresse dauerhaft auf 10.1.1.231 (`nmcli device modify … ipv4.method manual`); Rücknahme nach 300 s mit `nmcli device reapply`. Ein erster Lauf war ungültig (Dateien vor dem Prüfungsstart angelegt, der Start räumte sie weg, das Einsammeln hatte nichts zu übertragen) und wurde wiederholt.

| Schritt | Ergebnis |
|---|---|
| Wechsel | 3 s nach Erkennung der SFTP-Verbindung, 10.1.1.100 danach nicht erreichbar |
| Abschluss beenden | nach 66 s `502`: „Von keinem Gerät konnten Abgaben eingesammelt werden. Es wurde kein Archiv angelegt.“ |
| Abschlussübersicht | `failed`, Gerät 3 `fehler`: „qg-1.bin: Zeitüberschreitung; qg-2 bis qg-4: nicht mehr abgerufen; alle vier: fehlt“ |
| Reste auf dem Server | kein Teilarchiv, keine `.part`-/`.tmp`-Dateien |
| Quelle auf Gerät 3 | unverändert, Abgaben nicht verloren |
| Erneutes Einsammeln nach Rückkehr der Adresse | nach 94 s `done`, Gerät 3 `ok`, Versuch 2 |
| Archiv | vier Dateien, SHA-256 identisch mit den Quelldateien (`ecce1fdb9b98…`, `f5000481228a…`, `6c87c77ce248…`, `e98669fbc513…`) |

Ergebnis: Ein Adresswechsel mitten in der Übertragung führt nicht zu einem falschen „ok“, nicht zu einem Teilarchiv und nicht zu Datenverlust; die Wartezeit bis zum Fehler beträgt 66 s. Die Wiederholung ist vollständig. C17-035 bleibt als dokumentierte Voraussetzung (feste Adresse oder Name) bestehen. Aufräumen: QA-Administrator entfernt, Entsperren `success`, Testdateien gelöscht, Adresse zurück auf 10.1.1.100, Server ohne Traceback.

### Nachtrag 22.12.2026: Hinweis zu festen Adressen im Dashboard (C17-035): am Testserver geprüft

Umsetzung (Commit auf `fix/c17-007-delivered-at`, `static/admin.js`, `static/exam.js`, `static/style.css`): Hinweis unter „Hostname oder IP-Adresse“ im Gerätedialog, Hinweis in der Abgabenübersicht bei Verbindungsfehlern, Ursache im Dialog „Prüfung beenden“ bei HTTP 502. Dateien mit Sicherung (`/var/backups/hint-20261222`) auf den Testserver eingespielt, Prüfung im echten Browser (Anmeldung als temporärer QA-Administrator, danach entfernt).

| Stelle | Ergebnis |
|---|---|
| Gerätedialog (1280 px) | Hinweis unter dem Adressfeld, `aria-describedby` gesetzt, Textfarbe `rgb(66, 82, 107)` der Klasse `hint`, kein Überlauf |
| Gerätedialog (375 px, iPhone-SE-Format) | Dialog 337 px breit, Hinweis 305 px, kein horizontaler Überlauf, Abstand zum Feld 5 px nach Korrektur (vorher zu weit unter dem Feld) |
| Abgabenübersicht, echte Altdaten | Bei einem Lasttest-Abschluss mit „LAST-22: Connection closed“ erscheint der Hinweis und nennt nur LAST-22; die übrigen 28 Abschlüsse zeigen ihn nicht |
| Dialog „Prüfung beenden“ | Mit der echten 502-Antwort (im Browser nachgestellt, weil die Adresse zum Zeitpunkt schon zurück war): Text „… kein Archiv angelegt. Häufige Ursache: Das Gerät ist unter der eingetragenen Adresse nicht erreichbar …“, Rolle `alert`, Knopf wieder bedienbar |

Beobachtung beim Test: Scheitert das Beenden auf **allen** Geräten (502), bleibt die Prüfung „laufend“; die Abgabenübersicht erscheint nur für beendete Prüfungen. Die Lehrkraft sieht den Grund deshalb nur im Dialog, nicht in der Übersicht; dafür dient der dritte Hinweis. Ein erster Versuch des Fehlerfalls auf Gerät 3 scheiterte an meinem Aufräumen (Wächterskript gelöscht), der zweite lief durch (Abschluss nach 66 s `502`, `Zeitüberschreitung`). Die Browserkonsole meldete beim Laden der Anmeldeseite zwei CSP-Hinweise zu Inline-Stilen (`style-src 'self'`); sie stammen nicht von dieser Änderung (Zeitpunkt vor jeder Dialognutzung), die Ursache wurde nicht untersucht. Nicht geprüft: Safari und Firefox.

### Nachtrag 22.12.2026: Lasttest auf dem emulierten Testserver und C17-042

**Aufbau und Grenzen.** Server: Debian-VM (2 vCPU, 3,9 GB, `systemd-detect-virt` = `qemu`) als emulierte VM auf dem Mac, Stand des Entwicklungszweigs `9dceb91` (alle Quelldateien per SHA-256 gegen das Repository abgeglichen, danach eingespielt, Sicherung `/var/backups/last4-20261222`). Lastgenerator auf Gerät 3 (Python-Simulation: 23 Geräte mit echtem Agentenkanal über mTLS und je eigenem SFTP-Endpunkt, Gerät 3 echt, 3 Lehrkräfte). Die Messwerte gelten nur für diesen Aufbau und sind keine Hardwareabnahme.

**Fehlerhafter erster Lauf (nicht gewertet für Dateiübertragungen).** Meine SSH-Konfiguration für die simulierten Geräte hatte falsche Rechte („Bad owner or permissions“); alle Verteilungen und Abschlüsse scheiterten deshalb mit „Connection closed“, die erste Prüfung blieb offen. Rechte korrigiert, der Lauf vollständig wiederholt. Der erste Lauf bleibt für die Datenbankwerte gültig (0 Tracebacks, 0 `database is locked`, 0 HTTP 500).

| Messgröße | Teil 1: 30 min Mischlast (Wiederholung) | Teil 2: 8 min Stoßtest | Schwelle |
| --- | --- | --- | --- |
| Server-CPU (Mittel / p95 / Spitze) | 48,9 % / 81,0 % / 94,1 % | 53,2 % / 86,7 % / 99,5 % | Mittel unter 70 % |
| Arbeitsspeicher belegt (Spitze), Swap | 33,5 %, 0 | 33,6 %, 0 | unter 80 % |
| Freier Platz (Minimum) | 39 % | 32 % | mindestens 25 % |
| Threads / offene Dateien / RSS | 23 bis 25 / 66 bis 76 / 97 bis 102 MB, nicht wachsend | 17 bis 30 / 13 bis 85 / 97 bis 104 MB | nicht wachsend |
| Übersicht, Gerätestatus, Aufträge, Übertragungen (p95) | 0,22 s bis 0,72 s | 1,6 s bis 2,3 s | unter 2 s |
| `GET /api/exams` (p95) | 3,5 s (Spitze 8,2 s) | 10,1 s (Spitze 28,5 s) | unter 2 s: **nicht erreicht** |
| `POST /api/action` (p95) | 2,8 s (Spitze 6,4 s) | 3,2 s | unter 2 s: **nicht erreicht** |
| Sammelaktion bis zum letzten Gerät | p50 7,1 bis 7,5 s, p95 11 bis 13 s, Spitze 94 s | p50 7 bis 8 s, Spitze 100 s | – |
| HTTP 5xx, Tracebacks, `database is locked`, wegen Datenbankfehlern geschlossene Kanäle | **0 / 0 / 0 / 0** | **0 / 0 / 0 / 0** | keine |
| Wartezeiten auf die Datenbank über 1 s (protokolliert) | 1661, längste 8,3 s, keine gescheitert | 515, längste 7,5 s, keine gescheitert | – |
| Geräteaufträge, doppelt ausgeführt | 3989 Aufträge, 4081 Ausführungen, 0 doppelt; 7 `unknown` (Geräte, die planmäßig neu verbanden) | 956 Aufträge, 4 `unknown`, 0 doppelt | keine Doppelausführung |

**Prüfungsabschlüsse (Teil 1):** 3 Prüfungen mit 24 Geräten, Abschluss nach 54 bis 69 s, in jedem Fall 24 von 24 Geräten `ok`; bei den zwei vom Generator nachgeprüften stimmten alle 23 Prüfsummen. **Stoßtest (C17-003):** 40 Uploads zu je 40 MiB aus 8 gleichzeitigen Verbindungen von 3 Lehrkräften: 36 erfolgreich (9 bis 48 s je Upload), 4 abgelehnt mit 429 „Zu viele offene Uploads“ (Grenze 3 offene Uploads je Lehrkraft, eine Lehrkraft hatte zusätzlich die Verteilungs-Datei offen; Absicht der Grenze, kein Datenverlust); 5 Upload-Abschnitte erhielten 429 „busy“ (Schreibplatzgrenze 2, Wartezeit 8 s überschritten) und wurden wiederholt.

**Verteilungen (Teil 1): nicht bestanden, aber umgebungsbedingt.** Alle 4 Verteilungen von 20 MiB an 24 Geräte endeten `failed` (88 von 96 Teilaufträgen „Zeitüberschreitung“, übrige „Connection closed“). Messung: Server nach Gerät 3 über reines TCP 2,4 MB in 20 s (0,12 MB/s), umgekehrt rund 8 MB/s; eine einzelne 20-MiB-Übertragung ohne Last dauerte 28 s, das Limit je SFTP-Aufruf liegt bei 60 s. Dieselbe Ursache verlängert die Archiv-Downloads (48 MB in rund 500 s). **C17-044.** Die Auswertung von Verteilen und Herunterladen steht auf einem Netz mit mindestens 10 MB/s aus.

**Bewertung C17-037:** In diesem Aufbau nicht mehr aufgetreten (zuvor 6 bis 10 Tracebacks und 9 bis 19 getrennte Kanäle je Teil), obwohl der Aufbau mit Mittel 49 % CPU deutlich stärker ausgelastet war als im Lauf vom 21.12. (8 %). Die Wartezeiten auf die Datenbank sind nicht verschwunden (bis 8,3 s, `busy_timeout` 15 s wurde nie erreicht): Der Abstand zur Fehlergrenze ist gering. Auf Zielhardware zu bestätigen. **Fehlgeschlagene Schwellen:** `POST /api/action` und `GET /api/exams` (p95) liegen im emulierten Aufbau über 2 s; die Zielhardware ist schneller, die Messung ist dort zu wiederholen.

**Weitere Befunde.** C17-042 (siehe Tabelle): Beim Laden der Oberfläche erschienen zwei CSP-Konsolenfehler, Ursache war ein Inline-Stil in `index.html`; behoben, am Testserver ohne Fehlermeldung geladen. **C17-043:** Beim Abgleich des Serverstands mit dem Repository fiel auf, dass `fix/c17-007-delivered-at` den Commit `c51f7ea` nicht enthält (der Zweig wurde vor dem Abnahmekandidaten abgezweigt); `transfers.py` und `app.py` unterscheiden sich entsprechend. Der Lasttest lief mit dem Stand des Zweigs, also ohne die Platzreservierung für kurze Aufrufe; ein Verhungern der Uploads trat im Stoßtest nicht auf (`PUT /api/uploads` p50 4,9 s, Spitze 14 s, alle Abschnitte nach Wiederholung angenommen). Ob der Zweig vor einer Freigabe mit dem Kandidaten zusammengeführt wird, ist deine Entscheidung.

**Aufräumen.** Simulierte Geräte und `lasttest1` bis `lasttest3` gelöscht, `/etc/hosts`, SSH-Zuordnung, `agent.json` und `known_hosts` wie vor dem Test (Datenbank `integrity_check` ok, 2 Geräte, keine laufende Prüfung), QA-Zugang entfernt, Dienst aktiv, keine Tracebacks. Auf dem Testserver bleiben die eingespielten Dateien des Entwicklungszweigs (`app.py`, `transfers.py`, `static/index.html`, `static/style.css`, `static/admin.js`, `static/exam.js`). Archive der Testprüfungen liegen weiter unter `/var/lib/schullinux/collections` (freier Platz 7,4 GB).

## Nachtrag: Signatur der Agentenpakete (22.12.2026)

**Prüfung (lesend, ohne Bau, ohne Schlüssel).** `agentpkg.py check` und `debcheck` meldeten für alle 12 Agentenpakete (0.7.0 bis 0.9.7) und beide Installationspakete (0.14.2, 0.16.0) eine gültige Signatur mit dem Schlüssel `5ea374e86d65911c`; dieser steht als einziger in `deployment/trust/` und in `deployment/dev-keys.txt` (Entwicklung, lokal). `deployment/release-keys.txt` enthält nur Kommentare. Im Arbeitsbaum liegt kein privater Schlüssel (`git ls-files` ohne `*.key`).

**Release-Sperre.** `check --release` meldet 2 Fehler: den Entwicklungsschlüssel als Vertrauensanker und 0.9.7 mit Entwicklungsschlüssel signiert. `debcheck --release` meldet 0.16.0 als mit Entwicklungsschlüssel signiert (Exit 1 in beiden Fällen). Damit ist ein Release nach `docs/RELEASING.md` derzeit nicht möglich (C17-045). Das ist die beabsichtigte Wirkung der Sperre, kein Fehler der Pakete; die Ablösung braucht die Freigabe von Andreas und liegt nicht in dieser Prüfung. Ich habe keinen Schlüssel erzeugt und nichts neu signiert.

**Manipulationstests auf Kopien (Scratchpad, Repository unberührt).** Alle Veränderungen wurden abgelehnt (Exit 1): ein Byte in `package.tar.gz` (Tar-Fehler, aber nur als Traceback, C17-046), ein Byte in `manifest.sig` und ein geändertes Feld in `manifest.json` (beide "Signatur stimmt mit keinem vertrauenswürdigen Schlüssel überein"), ein Byte im `.deb` ("Signatur ungültig").

**Tests.** `test_release_keys`, `test_updater`, `test_agent_update`, `test_clientpkg`: 90 Tests, alle OK (28 s).

**Auf den Testgeräten** wurde die Signaturprüfung bereits praktisch geprüft (Updates 0.9.x auf Gerät 3 und 4, Rückstufung und Fehlerpfade, siehe frühere Nachträge). Nicht geprüft: Verhalten mit einem echten Release-Schlüssel, Widerruf des Entwicklungsschlüssels auf einem Testgerät, Übergangspaket mit `trust-<id>.pub`.

**Gesamturteil bleibt BLOCKIERT** (C17-045 kommt als Release-Voraussetzung hinzu).

## Nachtrag: Release-Schlüssel-Übergang (22.12.2026)

**Aufbau.** Vollständig in einer Kopie des Repositories im Scratchpad mit einem Wegwerf-Release-Schlüssel (`keygen --role release`, privater Teil außerhalb der Kopie). Das echte Repository, `deployment/release-keys.txt` und `deployment/trust/` blieben unverändert (`git status` sauber); der Entwicklungsschlüssel in `~/.schullinux-signing` wurde nur zum Signieren des Übergangspakets benutzt. Der Client lief mit dem echten Updater im Testmodus (temporäre Wurzel, Attrappen für `systemctl`), Ausgangslage: nur der Entwicklungsschlüssel ist vertraut.

| Schritt | Erwartung | Ergebnis |
| --- | --- | --- |
| Release-Bau mit neuem Schlüssel vor Eintrag in die Erlaubnisliste | abgelehnt | abgelehnt ("steht nicht in deployment/release-keys.txt") |
| Release-Bau mit Entwicklungsschlüssel | abgelehnt | abgelehnt |
| Übergangspaket 0.9.8 (Entwicklungsschlüssel, enthält `trust-<R>.pub`) | Client vertraut danach beiden Schlüsseln | success; Vertrauen {Dev, R}, nichts widerrufen |
| Release-Bau mit Widerruf, Dev-`.pub` liegt noch in `deployment/trust/` | abgelehnt | abgelehnt ("zuerst entfernen") |
| Endpaket 0.9.9 (Release-Schlüssel, `--revoke` Dev, Dev-`.pub` entfernt) | Client vertraut nur R, Dev widerrufen | success; Vertrauen {R}, widerrufen {Dev} |
| 0.9.8 und das echte Altpaket 0.9.7 (Dev) nach dem Widerruf | abgelehnt | beide `failed signature`, Agent bleibt auf 0.9.9 |
| Dev-`.pub` wieder in den Vertrauensordner kopiert, Dev-Paket erneut | bleibt abgelehnt | `failed signature`; Widerruf bleibt bestehen |
| `check --release` im Ordner nur mit 0.9.9 | OK | OK (Exit 0) |
| Installationspaket mit Release-Schlüssel, `debcheck --release` | OK, nur R als Vertrauensanker | OK; im Paket nur `trust/<R>.pub` |

**Bewertung.** Der Ablauf aus `docs/UPDATE_SECURITY.md` funktioniert technisch von Ende zu Ende, auch der dauerhafte Widerruf und der Schutz vor Rückstufung auf Dev-signierte Pakete. Offene Beobachtung: C17-047 (Prozesshinweis). Nicht geprüft: echter Release-Schlüssel, Aufbewahrung und Signaturstation, Übergang auf einem realen Testgerät (Gerät 3 und 4 würden den Entwicklungsschlüssel verlieren), Serverseitiges Abweisen widerrufener Schlüssel bei der Verteilung.

**C17-045 bleibt offen**, bis Andreas einen echten Release-Schlüssel freigibt. **Gesamturteil bleibt BLOCKIERT.**

## Nachtrag: Stand der übrigen P3-Befunde (22.12.2026)

Nachprüfung gegen den Entwicklungszweig `fix/c17-007-delivered-at` (`22d268e`) im Quelltext, bei C17-018 zusätzlich am Testserver. Es wurde nichts geändert. Kein P3-Befund hat auf diesem Zweig bisher eine Korrektur oder einen Changelog-Eintrag.

| Befund | Stand | Beleg | Vorschlag |
| --- | --- | --- | --- |
| C17-012 Rückstufung einstufig | offen | `make_backup` legt je Update eine Sicherung an, `restore` verbraucht sie (`no-backup`) | Als Eigenschaft dokumentieren oder zwei Sicherungen halten |
| C17-013 Fähigkeiten bis 1 h gesperrt nach Serverwechsel | offen | Sperre/Wiederholung des Agenten bei fehlerhafter Antwort 3600 s (`retry_at`) | Sperre nach erster erfolgreicher Meldung aufheben |
| C17-015 Upload 409 `state` nach Abbruch | offen | `uploads.py:210` | Antwort mit `retry_after`, Client-Hinweis; Sperre nach Verbindungsabbruch lösen |
| C17-016 Navigation 390 px | offen (nicht neu gemessen) | `style.css` unverändert: Navigation bleibt waagerechter Streifen ohne Menüknopf | Menüknopf oder zweizeilige Navigation (nur mit REA) |
| C17-017 Inline-Stil | **behoben** | C17-042, Test in `test_app.py` | – |
| C17-018 `/favicon.ico` | offen, am Testserver bestätigt | HTTP 404 `application/json`, kein `<link rel=icon>` | Favicon ausliefern oder `<link rel="icon" href="data:,">` |
| C17-023 alter Erneuerungsfehler | offen | `certlife.py`: Fehler wird nur nach `remaining_ok` gefiltert, nicht nach Alter gegenüber dem aktiven Zertifikat | Fehler nur zeigen, wenn jünger als das aktive Zertifikat |
| C17-025 Zustand `fetched` nach Serverneustart | offen | `storage.reconcile` setzt Abschluss auf `unknown`, Geräte-Items nicht (`transfer_job_items` nur für `transfer_jobs`) | Geräte-Zeilen der Abschlüsse im selben Schritt auf `unknown` setzen |
| C17-027 Dateinamen bei Verteilung | offen | Kennung vor dem Namen, Umlaute werden `_` (Quelltext der Verteilung unverändert) | Namen mit Umlauten erhalten, Kennung entfernen oder Doppel kennzeichnen |
| C17-029 Sperre nach Agentenabbruch | offen | `held.json` wird erst nach der Antwort geschrieben (`save_held`) | Sperre vor der Zustellung vormerken |
| C17-030 voller Datenträger | offen | nur `UpdateError("space")` bei Vorprüfung; `OSError` Errno 28 fällt in `failed` mit Systemtext (`schullinux-updater` Zeilen 584-644) | `OSError` ENOSPC auf Code `space` abbilden |
| C17-031 Server-Widerruf | offen | `agent_update.scan` leitet Widerruf nur aus aktuell vorhandenen Paketen ab, keine dauerhafte Liste | Widerruf in der Datenbank festhalten |
| C17-046, C17-047 | offen | siehe Tabelle | – |

**Einordnung.** Aus Sicherheitssicht sind C17-029 und C17-031 die wichtigsten (beide setzen einen Absturz im Sekundenfenster beziehungsweise das Entfernen eines Pakets voraus); die Bedienbarkeit betrifft C17-016, C17-018 und C17-023. Keiner der Befunde ist ein Release-Blocker. **Gesamturteil bleibt BLOCKIERT.**

## Nachtrag: Korrekturen C17-029 und C17-031 (22.12.2026)

**C17-031** (`c1b9d6a`): Widerrufene Schlüssel werden in der Tabelle `agent_revoked_keys` dauerhaft gespeichert. Regressionstest (ohne Korrektur rot), `scripts/test.sh` Exit 0. Nicht am Testserver nachgeprüft.

**C17-029:** Der Agent hält Bildschirm- und Eingabesperre vor der Übergabe an den Sitzungs-Agenten fest und stellt sie nach einem Abbruch wieder her, ohne „unterbrochen“ zu melden. Regressionstest (ohne Korrektur rot), Agententests grün. Die Korrektur ist noch nicht committet: `scripts/test.sh` verlangt, dass das signierte Agentenpaket zu `client/` passt; dafür braucht es ein neues Testpaket (Entwicklungsschlüssel) und die Freigabe von Andreas. Nicht auf einem Testgerät nachgeprüft.

**Gesamturteil bleibt BLOCKIERT.**

**Ergänzung.** Mit Freigabe von Andreas wurde Agent 0.9.8 als Testpaket gebaut (Entwicklungsschlüssel, nicht für ein Release, C17-045 bleibt offen) und C17-029 committet. `check`, `debcheck` und `scripts/test.sh` (1308 Tests, Exit 0) bestanden.

## Nachtrag: C17-029 und C17-031 praktisch nachgeprüft (22.12.2026)

**C17-031, Testserver** (`agent_update.py` von `c1b9d6a`, Sicherung `/var/backups/c29-20261222`). Mit zwei Wegwerf-Schlüsseln, vorübergehend als Vertrauensanker: 0.9.90 (Schlüssel A) eingelesen; 0.9.91 (Schlüssel B, widerruft A) zieht 0.9.90 zurück, Freigabe HTTP 400. Nach Entfernen von 0.9.91 wird ein neues Paket 0.9.92 (Schlüssel A) abgewiesen, auch nach Dienstneustart. Danach Testpakete, Schlüssel und Datenbankzeilen entfernt; kein Traceback, `integrity_check` ok.

**C17-029, Gerät 3.** Update 0.9.7 auf 0.9.8 über den Server `success`. Ein Wächter hat beim Erscheinen von `pending` in `held.json` den Sitzungs-Agenten angehalten und den Root-Agenten mit `kill -9` beendet. Nach dem Abbruch stand die Sperre vorgemerkt in `held.json`; nach dem Neustart des Agenten war das Sperrfenster da und `pending` entfernt. Anschließend Sitzungs-Agent beendet: Er wurde neu gestartet und die Sperre wiederhergestellt (vor der Korrektur blieb der Bildschirm offen). Entsperren danach `success`, `held.json` leer.

**Einschränkungen.** Ein Durchlauf mit getroffenem Zeitfenster (frühere Versuche trafen es wegen Fehlern im Prüfskript nicht). Der Auftrag stand nach 35 s auf `delivered`; der spätere Endzustand wurde nicht gelesen. Der Fall „Sperre kam nie beim Sitzungs-Agenten an“ ist nur automatisiert geprüft, ebenso die Eingabesperre. Gerät 3 bleibt auf 0.9.8, Gerät 4 auf 0.9.6.

**Gesamturteil bleibt BLOCKIERT.**

## Nachtrag: C17-018 und C17-023 behoben (22.12.2026)

`20ae5a0`: `/favicon.ico` antwortet mit 204 (kein eigenes Symbol, keine Änderung an der Oberfläche). Die Geräteverwaltung zeigt einen gescheiterten Erneuerungsantrag nur, wenn er nach der Aktivierung des jetzigen Zertifikats entstand. Beide Regressionstests schlagen ohne Korrektur fehl; `scripts/test.sh` Exit 0 (1309 Tests, 236 übersprungen). Noch nicht am Testserver nachgeprüft.

**Gesamturteil bleibt BLOCKIERT.**

**Praktische Nachprüfung am Testserver** (`app.py`, `certlife.py` von `20ae5a0`, Sicherung `/var/backups/c23-20261222`). `/favicon.ico` vorher 404, nachher 204 (auch von außen über 8443). Für C17-023 ein simuliertes Gerät mit fast abgelaufenem Zertifikat (nur Datenbankzeilen, danach gelöscht): vor dem Einspielen zeigte `/api/agents` den Fehler auch für den alten Antrag, danach nur noch für einen Antrag nach der Aktivierung. Kein Traceback. Nicht geprüft: die Darstellung im Browser.

## Nachtrag: C17-025 und C17-030 praktisch nachgeprüft (22.12.2026)

**C17-025, Testserver.** Simulierte Zeilen (Abschluss `collecting` mit fremder Dienstlaufkennung, Gerätezeile `fetched`), dann echter Dienstneustart; kein laufendes Einsammeln, keine echte Prüfung. Vor dem Einspielen: Abschluss `unknown`, Gerät `fetched`. Mit `storage.py` von `cb8ce1f`: beide `unknown`. Zeilen danach gelöscht, Sicherung `/var/backups/c25-20261222`, kein Traceback.

**C17-030, Gerät 3.** Update auf 0.9.9 über den Server `success`. Danach Updater direkt aufgerufen, Wurzeldateisystem bis auf einen festen Rest gefüllt (einschließlich Root-Reserve), Wegwerfpakete 0.9.10 und 0.9.11 (nicht im Repository); alter Updater (0.9.8) und neuer (0.9.9, im ersten Durchlauf; danach 0.9.10 mit gleichem Updater) im Wechsel.

| Frei | alter Updater | neuer Updater |
| --- | --- | --- |
| 0 bis 16 KiB | Abbruch vor dem geschützten Abschnitt: `failed` mit `[Errno 28]`, ohne Code, Status nicht geschrieben | gleich |
| 24, 32, 40 KiB | `failed`, Code `failed`, `[Errno 28] …` | `failed`, Code `space`, „Nicht genug freier Speicherplatz“ |
| 48 KiB | `failed`, Code `failed` | Update gelang (`success`) |

**Bewertung.** C17-030 ist nur teilweise behoben: Bei ganz voller Platte scheitern schon `State()` beziehungsweise `mkdtemp` außerhalb des `try`, dort wirkt die Korrektur nicht. Welche Meldung die Lehrkraft in diesem Fall über den Server sieht, wurde nicht geprüft. Vorschlag: den frühen Fehler in `main` ebenfalls auf `space` abbilden und Platz für die Statusmeldung vorhalten.

Gerät 3 wurde mit `restore` auf 0.9.9 zurückgestellt (verbunden, 40 GiB frei). Gerät 4 unverändert 0.9.6.

**Gesamturteil bleibt BLOCKIERT.**

**Ergänzung zu C17-030.** `336dfea` (Agent 0.9.12): Schlagen schon Statusmeldung oder Arbeitsordner wegen voller Platte fehl, meldet der Updater `space` für den laufenden Auftrag und überschreibt dafür den belegten Block der vorhandenen `status.json`. Regressionstest (ohne Korrektur rot, simulierter Fehler), `scripts/test.sh` Exit 0 (1312 Tests). Das Überschreiben ohne neuen Block ist auf ext4 erwartet, auf dem Gerät aber noch nicht gemessen.

## Nachtrag: C17-030 mit Agent 0.9.12 auf Gerät 3 nachgemessen (22.12.2026)

Update 0.9.9 auf 0.9.12 über den Server `success`. Updater direkt aufgerufen, Platte bis auf den Rest gefüllt (einschließlich Root-Reserve), Wegwerfpaket 0.9.13 (nicht im Repository).

| Frei | Updater 0.9.9 | Updater 0.9.12 |
| --- | --- | --- |
| 0 KiB | Statusdatei nicht geschrieben (alter Auftrag bleibt stehen) | `failed`, `space`, zum Auftrag |
| 4 KiB | Statusdatei nicht geschrieben | `failed`, `space`, zum Auftrag |
| 16 und 24 KiB | `failed`, `space` | `failed`, `space` |

Der Weg bis zur Anzeige bei der Lehrkraft wurde nicht geprüft (bei voller Platte kann der Agent das Paket schon nicht laden). Agent danach aktiv, 40 GiB frei.

**Beobachtung zur Testumgebung.** Der erste Versuch des Updates auf 0.9.12 scheiterte mit `Permission denied`: ein abgebrochener früherer Prüflauf (zur C17-030-Messung) hatte unter `update/` einen Ordner mit Eigentümer `root` zurückgelassen, den der Agent nicht löschen kann. Ordner entfernt, danach `success`. Im Produktbetrieb legt nur der Agent selbst dort Ordner an; ein fremder, nicht löschbarer Eintrag blockiert aber jedes weitere Update (Härtung möglich: Fehler beim Aufräumen alter Reste nicht abbrechen).

## Nachtrag: C17-015 und C17-046 behoben (22.12.2026)

**C17-015.** Ein zweiter Abschnitt während eines laufenden erhält 429 `upload_busy` statt 409 `state`. Bei der Analyse zeigte sich, dass der Browser 409 ohne `received` als endgültig behandelt und den Upload verwirft (`static/files.js`); 429 wiederholt er. Die Wiederholungen des Browsers dauern zusammen rund 31 s, die Sperre im ungünstigsten Fall rund 61 s: dann endet der Upload fortsetzbar (Datei erneut wählen), ohne verworfen zu werden. Die Sperrdauer selbst ist unverändert. Nicht am Testserver nachgeprüft.

**C17-046.** `agentpkg.py check` meldet beschädigte Pakete als `FEHLER … Paket beschädigt` (Exit 1).

Regressionstests schlagen ohne Korrektur fehl; `scripts/test.sh` Exit 0. Ein erster Lauf hatte einen zufälligen Fehlschlag in `test_config_contains_no_secrets` (sucht „csrf“ auch in zufälligen Base64-Werten), Wiederholung bestanden.

## Nachtrag: C17-015 am Testserver nachgeprüft (22.12.2026)

Über Nginx 8443 einen Abschnitt nach 300 000 Byte angehalten (Verbindung offen) und denselben Abschnitt erneut gesendet; vor und nach dem Einspielen von `uploads.py` (`7dba793`, Sicherung `/var/backups/c15-20261222`).

| | vorher | nachher |
| --- | --- | --- |
| zweiter Versuch nach 5 s (64 KiB und 1 MiB) | 409 `state` | 429 `upload_busy` |
| Upload wieder möglich | nach rund 61 s | nach rund 61 s |

Ein einzelner Vorlauf mit 1-MiB-Abschnitt lieferte statt 409 ein 502 von Nginx: der Server antwortet, ohne den Körper zu lesen (`writev() failed … sending request to upstream`). Der Browser wiederholt 502, verwirft also nichts; mit größeren Abschnitten kann das auch nach der Korrektur auftreten. Die Sperrdauer von rund 61 s ist länger als die rund 31 s Wiederholungen des Browsers; dann muss die Datei erneut gewählt werden (aus dem Code abgeleitet, nicht im Browser geprüft). Die Sitzungen dieser Prüfung sind gelöscht. Im Protokoll steht ein Traceback: Läuft der hängende Abschnitt in den Lese-Timeout, wird `TimeoutError` aus `put_chunk` nicht abgefangen (Antwort 500 an einen nicht mehr wartenden Client). Das ist unabhängig von der Korrektur und noch offen. Außerdem stehen 11 offene Sitzungen `qa-last-*` aus den früheren Lasttests auf dem Testserver (verfallen nach 24 h).

**Ergänzung.** Der Traceback beim Lese-Timeout ist im Code behoben (Lese-Timeout und Verbindungsabbruch gelten als unvollständiger Abschnitt, 400). Regressionstest ohne Korrektur rot, `scripts/test.sh` Exit 0. Am Testserver nachgeprüft, direkt am Anwendungsport 8000 (`uploads.py` von `5c9a10f`, Sicherung `/var/backups/c60-20261222`): hängender Abschnitt vorher 500 mit `TimeoutError`-Traceback, nachher 400 ohne Traceback; der Abschnitt ließ sich danach in beiden Fällen erneut senden. Über Nginx 8443 schloss in diesem Durchlauf Nginx nach 60 s zuerst, dort trat vorher wie nachher kein Traceback auf.

## Nachtrag: C17-027 und C17-047 behoben (22.12.2026)

**C17-027.** Die vorangestellte Kennung war seit C17-036 entfernt. Jetzt bleiben auch Umlaute, Klammern, `+` und `,` erhalten: eine gemeinsame Namensregel (`uploads.valid_name`, dieselben Zeichen wie bei Abgaben, höchstens 120 Zeichen und 220 Bytes) gilt für Upload, Verteilung und Aufbewahrung. Namen aus der Bibliothek werden vor dem Senden bereinigt (vorher scheiterte die Verteilung bei Umlauten an `safe_filename`, aus dem Code abgeleitet). Zum „Doppel bei erneuter Verteilung“ siehe den Praxistest unten.

**C17-047.** `check --release` nennt bei nicht mehr prüfbaren Altpaketen den Ausweg; `docs/RELEASING.md` verlangt das Entfernen vor Phase 1. Die Prüfung selbst bleibt streng.

`scripts/test.sh` Exit 0 (1316 Tests).

**Praxistest (Testserver mit `app.py`/`uploads.py` aus `715cca7`, Gerät 3, Agent 0.9.12).** Verteilt wurden „QA Übung für Käfer (Teil 1)+2, Lösung.txt“ (Upload) und „QA Prüfblatt Größe.txt“ (Bibliothek). Beide Aufträge: `ok`, `size+sha256`; beide Namen kamen unverändert in `~/Unterricht` und `~/Arbeitsdateien` an. Nach Bearbeitung der Arbeitskopie und erneuter Verteilung unter gleichem Namen: `~/Unterricht` trägt die neue Fassung, die bearbeitete Arbeitskopie bleibt erhalten, kein Doppel. Kein Traceback im Dienst. Testdateien, Bibliothekseintrag und Testkonto entfernt. Sicherung am Server: `/var/backups/c27-20261222`.

## Nachtrag: C17-048 auf Gerät 3 (22.12.2026)

Der Abgleich entfernt `.part-<12 Hex>`-Dateien im Austauschordner, die seit einer Stunde nicht beschrieben wurden (`f517ca1`). Er liegt im Clientpaket, nicht im Agentenpaket.

| Schritt | Ergebnis |
| --- | --- |
| Vorher | fünf Reste (6,0 bis 8,1 MB, zuletzt beschrieben 17:23 bis 18:12, Prüfzeit 22:58) |
| `install-transfer-client.sh` | verweigert: „Schüler vor Installation abmelden“ (Sitzung aktiv); nichts geändert |
| Ersatz nur des Skripts `/usr/local/libexec/schullinux-transfer-sync` unter der Abgleichsperre | alle fünf Reste entfernt, frisch angelegte Kontrolldatei `.part-000000000000` bleibt, Dienst `success`, keine Fehlermeldung |

Nicht geprüft: der Installationsweg selbst bei abgemeldetem Schüler, und das Verhalten während einer laufenden Übertragung am Gerät (nur durch den Test und die Kontrolldatei abgedeckt). Sicherung: `/var/backups/c48-20261222` auf Gerät 3; Kontrolldatei entfernt.

## Nachtrag: C17-003 am Testserver mit zusammengeführtem Stand (22.12.2026)

Drei Verteilaufträge an je 10 nicht erreichbare Testgeräte (10.255.255.x), währenddessen Upload-Abschnitte zu 32 KiB.

| Stand | Aufträge gleichzeitig | Upload-Abschnitt |
| --- | --- | --- |
| vorher (`715cca7`, ohne `c51f7ea`) | 3 laufen | 429 „Es laufen bereits 4 Dateiübertragungen“ nach 8,2 s |
| nachher (`7f79ce9`) | 2 laufen, 1 wartet | 3 von 3 angenommen, je 0,3 s |

Die Aufträge enden erwartungsgemäß `failed` (Geräte nicht erreichbar); kein Traceback. Der Server meldet 0.17.0. Testgeräte, Uploads und Testkonto entfernt; Sicherung `/var/backups/c3-20261222`. Nicht geprüft: Zielhardware, Prüfungsabschluss auf dem reservierten Platz in diesem Lauf.


Manifest Agent 0.9.0: Der Testserver hat die Fassung aus `c51f7ea` eingetragen und liegen (`9688f4e5b992`), der Zweig behält die ältere (`2d078443a256`). Wird der Paketordner des Zweigs dort eingespielt, ist laut Code für 0.9.0 „Manifest weicht von der bereits freigegebenen Version ab“ zu erwarten; neuere Pakete sind nicht betroffen.

## Nachtrag: Release-Schlüssel erzeugt (23.12.2026)

Auf Auftrag von Andreas mit `agentpkg.py keygen --role release` erzeugt, Kennung `ab3e0e03b98a5a20`, Signaturprobe mit dem Paar bestanden; Kennung in `deployment/release-keys.txt` freigeschaltet (`scripts/test.sh` Exit 0, 1321 Tests).

- Privater Teil: `~/.schullinux-signing/release-signing.key` auf dem Entwicklungsrechner, Rechte 0600, **ohne Passwort, ohne Zweitkopie**; lesbar für jedes Programm des Kontos, auch Agenten. Das erfüllt `docs/UPDATE_SECURITY.md` (offline, eigene Signaturstation) noch nicht.
- Öffentlicher Teil: liegt neben dem privaten Schlüssel, noch nicht in `deployment/trust/` (sonst weicht das vorhandene `.deb` von `client/` ab).
- **C17-045 bleibt offen:** noch kein Paket mit dem Release-Schlüssel signiert, Entwicklungsschlüssel nicht widerrufen.

## Nachtrag: `main` (`cc85de3`) auf dem Testserver, Härtungen geprüft (23.12.2026)

Eingespielt mit `scripts/update.sh` (Sicherung `/var/backups/schullinux-CFn1qMkw`), Gerät 3 per Agenten-Update.

| Härtung | Ergebnis |
| --- | --- |
| Nginx-Upload-Route auf `Connection "close"` | alte Route migriert, `nginx -t` ok, `--check` Exit 0; 3 Abschnitte zu 8 MiB über 8443 angenommen (0,2 bis 0,6 s) |
| Wiederherstellung verlangt erwartete Version | Gerät 3: 0.9.14 → zurück auf 0.9.12 `success`; manipulierte Zielversion 9.9.9 → `failed`, Code `version` |
| Kurze Pause nach Agentenstart | keine Verschlechterung (0.9.12: 0,7 bis 1,4 s; 0.9.14: 0,7 bis 1,2 s); ein Nutzen ist in diesem Aufbau nicht messbar |
| Größenprüfung vor dem Einsammeln | **durchgefallen, C17-049** |

### C17-049 (P1) – Einsammeln verwirft jede Datei

`sftp_submission_size` (aus `8290dbd`, über `main` übernommen) erwartet in `ls -ln` eine Zahl als Linkanzahl. OpenSSH auf dem Testserver gibt `?` aus (`-rw-r-----    ? 994      977             9 Dec 23 07:43 abgabe/...`). Folge: Jede Abgabe wird mit „Dateigröße vor dem Abruf nicht feststellbar“ abgelehnt, auch eine Datei mit 9 Byte; der Auftrag endet `failed`. Betroffen sind Einsammeln und nach Quelltext auch Prüfungsabgaben (gleiche Funktion, nicht separat geprüft). Die Dateien bleiben auf dem Gerät. Die Unittests bildeten die Ausgabe mit einer Zahl nach. Status: behoben (Nachprüfung unten).

Testdateien, Testkonto und Arbeitsverzeichnisse entfernt. Gerät 3 läuft mit 0.9.14, Gerät 4 unverändert.

**Behoben und nachgeprüft (`aab501b`, 23.12.2026).** Das Muster lässt `?` zu; Regressionstest mit den echten Zeilen (schlägt ohne die Korrektur fehl), `scripts/test.sh` Exit 0 (1325 Tests). Am Testserver: manuelles Einsammeln holt die 9-Byte-Datei ab und verwirft die 101-MiB-Datei „vor dem Abruf“; Prüfungsende mit Einsammeln `ok`, Zusammenfassung „vollständig“, Archiv enthält die Schülerdatei; kein Traceback. Testdateien und Testkonto entfernt, die Testprüfung „QA C17-049“ bleibt in der Historie. Sicherung: `/var/backups/c49-20261223`.

## Nachtrag: Gerät 4 auf Agent 0.9.14 (23.12.2026)

| Prüfung | Ergebnis |
| --- | --- |
| Update 0.9.6 → 0.9.14, Wiederherstellung auf 0.9.6, erneutes Update | jeweils `success` (14 bis 20 s); Wiederherstellung meldet die erwartete Version |
| Nachricht, Sperren, Entsperren | `success`, 0,8 bis 1,3 s |
| Bildschirmfoto | gültiges PNG |
| Manuelles Einsammeln | `done`, Teilauftrag `ok` (vorhandene Testdateien) |
| Dienst nach dem Update | `active`, keine Fehlermeldung im Journal |
| Nachricht nach Dienstneustart, angenommen/erledigt (je 3 Läufe) | 0.9.6: 7,4 bis 7,6 s / 8,4 bis 8,6 s; 0.9.14: 6,5 bis 7,4 s / 7,4 bis 8,4 s (kleiner Unterschied, wenige Läufe) |
| Nachricht im Moment des Neustarts (0,3 s danach, 5 Läufe) | Server nimmt sie noch an, Endstand `unknown`, keine Wiederholung |

**Korrektur zur Messung auf Gerät 3** (Zeile „Kurze Pause nach Agentenstart“ weiter oben): Das Messskript startete den Dienst sofort statt kurz vor dem Auftrag (Fehler in der Zeitberechnung). Die dort genannten 0,7 bis 1,4 s sagen über die Zustellung nach einem Neustart nichts aus; maßgeblich ist die Messung auf Gerät 4.

Nicht geprüft: Der Dateiabgleich auf Gerät 4 ist älter (kommt mit dem Clientpaket, nicht mit dem Agenten-Update); C17-048 ist dort also nicht wirksam.

## Nachtrag: Profilwerkzeug und Dateiabgleich auf Gerät 4 (23.12.2026)

Ausgangslage: Profilwerkzeug vom 13.12. (ohne Sperre und ohne Sicherung der Abgaben, Reset aktiv), Dateiabgleich in einer Fassung, die keinem Commit entspricht; der Abgleichdienst scheiterte unmittelbar vor der Installation bei jedem Lauf (`~/Unterricht` fehlte).

Mit Freigabe: Sicherung `/var/backups/c4-20261223` (81 MB), LightDM angehalten, `setup.sh profil` und `install-transfer-client.sh` ausgeführt (beide rc 0), LightDM gestartet (Schüler automatisch wieder angemeldet). Beide Dateien sind identisch mit `main`; Fähigkeiten `exam-close/1` und `exam-start/1` vorhanden.

| Prüfung | Ergebnis |
| --- | --- |
| Verteilen | `done`, `size+sha256`; Datei in `~/Unterricht` und `~/Arbeitsdateien` |
| Manuelles Einsammeln | `ok`, Schülerdatei im Archiv |
| Prüfungsbeginn | vorhandene Abgaben in die Sicherung unter `/var/lib/schulprofil/abgaben` verschoben |
| Prüfungsende mit Einsammeln | `ok`, „vollständig“, Schülerdatei im Archiv |
| Abgleichdienst | `success`, seit der Installation kein Fehler |

Testdateien und Testkonto entfernt. Nicht geprüft: ein Profil-Reset mit dem neuen Werkzeug (er läuft beim nächsten Neustart des Geräts, weil er aktiv ist) und C17-048 auf diesem Gerät mit einem echten Rest.


## Nachtrag: Profil-Reset mit Neustart auf Gerät 4 (23.12.2026)

Vor dem Neustart je eine Testdatei in `~/Abgabe`, `~/Arbeitsdateien` und `~/Dokumente` des Schülerkontos angelegt. Neustart um 09:25, `schulprofil.service` lief um 09:26:00 bis 09:26:02 mit `success`.

| Prüfung | Ergebnis |
| --- | --- |
| Sicherung | neuer Ordner `20261223T082601Z-HblN4k`, 9 Dateien |
| Abgabe | Testdatei unter `home/` und (Kopie aus dem Abgleichordner) `austausch/` |
| Arbeitsdateien | Testdatei und ältere Testdateien unter `arbeit/` |
| Dokumente | Testdatei entfernt, nicht gesichert (so vorgesehen) |
| Schülerprofil | keine Testdatei mehr in Home und Abgleichbereich, `Abgabe`, `Arbeitsdateien`, `Unterricht` neu angelegt, Home `schueler 700` |
| Zugriff auf die Sicherung | Ordner `root 700`, Schülerkonto kann nicht lesen |
| Danach | Dienste `active`, Abgleich `success`, keine fehlgeschlagene Unit, Gerät meldet sich beim Server |

Damit ist der Profil-Reset mit dem neuen Werkzeug auf Gerät 4 bestanden. Nicht geprüft: C17-048 auf diesem Gerät mit einem echten Rest.

Das Testsystem war nach dem Neustart etwa 45 Minuten heruntergefahren; deshalb wurde erst danach ausgewertet.

## Nachtrag: Upload 100 MiB in 8-MiB-Abschnitten (23.12.2026)

Testserver mit Stand `main`, Nginx HTTPS 8443, Client auf dem Mac im selben kabelgebundenen/lokalen Netz; eigener Python-Client gegen die API (nicht das Dashboard im Browser). 100 MiB Zufallsdaten, temporäres Administratorkonto. Damit ist Szenario 10 und Freigabebedingung 5 auf Ebene der Schnittstelle geprüft.

| Prüfung | Ergebnis |
| --- | --- |
| 100 MiB + 1 Byte | 413 `file_max` |
| 4. offener Upload | 429 `uploads_open` |
| Sitzung | 201, Abschnittsgröße 8 MiB; Nginx: `proxy_request_buffering off`, `client_max_body_size 9m` |
| Übertragung | 32 MiB in 0,9 s; nach der Wiederaufnahme 60 MiB in 7,1 s |
| Verbindungsabbruch mitten im Abschnitt | Stand bleibt beim letzten vollständigen Abschnitt; derselbe Abschnitt wird sofort angenommen |
| Serverneustart bei offener Sitzung | Sitzung und Anmeldung bleiben; vor dem Ende keine fertige Datei sichtbar, Teildatei `0600` |
| Erneutes Anlegen mit gleichem Namen, Größe, SHA-256 | 200 `resumed`, gleiche Sitzung, Stand 40 MiB |
| Abschluss | `consumed`; Datei auf dem Server 104857600 Byte, SHA-256 gleich, `0600` |
| Falsche SHA-256 | 422 `checksum`, Sitzung `failed`, Teildatei gelöscht |
| Ablauf (Frist in der Datenbank vorgezogen, Änderungszeit auf 25 h gesetzt) | Sitzung `expired`, Reservierung 0, Teildatei nach dem Abgleich gelöscht |
| Serverprotokoll | keine Tracebacks, kein `database is locked` |

**C17-050 (P3, offen):** Ein Abschnitt mit falschem Offset bekommt teilweise 502 (HTML von Nginx) statt 409 mit `received` (8 MiB: 2 von 6, 1 MiB: 1 von 6, 64 KiB: 0 von 6). Der Server antwortet, ohne den Körper zu lesen (`writev() failed … sending request to upstream`), bereits oben als Beobachtung notiert. Laut Quelltext (`static/files.js`) wiederholt der Browser nach 502 und fragt den Stand neu ab; Datenverlust entsteht nicht.

**C17-051 (P3, offen):** `storage_tick` setzt eine abgelaufene Sitzung in `storage.reconcile` auf `expired`, bevor `uploads.cleanup` sie sieht; die Teildatei fällt dann erst unter die Regel für verwaiste Dateien (älter als 24 h) und wird als `orphan` protokolliert. Mit der Standardfrist von 24 h geschieht das im selben Lauf; nur bei kürzer eingestellter Frist bleibt die Datei länger liegen.

Testkonto, Testdateien und `/root/qa` entfernt. Nicht geprüft: Dashboard im Browser (Dateiauswahl nach Browserneustart, Zeitlimit der Oberfläche), echter WLAN-Ausfall, natürlicher Ablauf nach 24 h.

## Nachtrag: Gerät 3 mit `main` abgeglichen (23.12.2026)

Prüfsummen auf Gerät 3 gegen `main`: Profilwerkzeug, seine Unit und LightDM-Ergänzung, Dateiabgleich, Agent, Sitzungsagent, Updater, Root-Helfer sowie die vom Installer erzeugten Units, die sshd- und die polkit-Regel sind gleich; dieselben erzeugten Dateien sind auch auf Gerät 4 gleich. Keine Neuinstallation und keine Abmeldung nötig.

Abweichend war nur das Einrichtungspaket `schullinux-client` (0.13.2). Das mit dem Entwicklungsschlüssel signierte Testpaket 0.17.0 wurde installiert (`dpkg` rc 0, Prüfsumme vorher verglichen; das Paket hat keine Installationsskripte); Dienste `active`, laufende Komponenten unverändert. Gerät 4 bleibt beim Paket 0.14.0.

**C17-052 (P3, offen):** Auf Gerät 3 standen zwei Instanzen `schullinux-helper@…` seit 07:42 und 07:43 (vor der Paketinstallation) auf `failed`, Exit 120. Für eine zeigt das Journal `BrokenPipeError` beim Schreiben der Antwort (`schullinux-helper`, Zeile 292). Vermutlich wurde der Aufrufer in dieser Zeit beendet (Agenten-Neustarts aus den Prüfungen); nicht nachgestellt.

## Nachtrag: C17-050, C17-051 und C17-052 behoben (23.12.2026)

- **C17-050:** Ein Abschnitt eines angemeldeten Kontos, der vor dem Ende abgelehnt wird, wird zu Ende gelesen (höchstens 64 MiB; ein verstummter Client wird nicht erneut abgewartet). Ablehnungen wegen Anmeldung oder CSRF antworten weiter sofort.
- **C17-051:** `uploads.cleanup` löscht die Teildatei einer Sitzung im Zustand `expired` sofort und protokolliert `expired`.
- **C17-052:** Der Root-Helfer fängt eine geschlossene Verbindung beim Schreiben der Antwort ab; die Aktion selbst ist dann bereits ausgeführt. Agent 0.9.15 und `schullinux-client_0.17.0_all.deb` als Testpakete (Entwicklungsschlüssel) neu gebaut.

Drei neue Regressionstests schlagen ohne die Korrektur fehl; `scripts/test.sh` Exit 0 (1327 Tests, 236 übersprungen). Nicht am Testserver oder an den Geräten nachgeprüft.

## Nachtrag: C17-050 bis C17-052 praktisch nachgeprüft (23.12.2026)

Auf den Testserver wurden nur die geänderten Dateien aus `afe5040` eingespielt (`app.py`, `uploads.py`, `client/`, Agentenpaket 0.9.15, Einrichtungspaket; Sicherung `/var/backups/c50-20261223`, Prüfsummen gleich). `scripts/update.sh` wurde nicht verwendet: Es kopiert 3,1 GB Daten bei 4,7 GB freiem Platz.

| Befund | Prüfung | Ergebnis |
| --- | --- | --- |
| C17-050 | falscher Offset über Nginx 8443, je 20 Versuche mit 8 MiB und 1 MiB | 40 von 40 mal 409 (vorher teilweise 502); Stand unverändert; normaler Upload von 16 MiB `consumed` |
| C17-051 | Sitzung mit 8 MiB Teildatei, Frist vorgezogen, Dienstneustart | `expired`, Teildatei gelöscht, Löschprotokoll `upload_sessions`/`expired` |
| C17-052, Gerät 3, alter Helfer | dreimal Anfrage senden und Verbindung sofort schließen | 3 fehlgeschlagene Instanzen, `BrokenPipeError` |
| C17-052, Gerät 3, Agent 0.9.15 | dieselbe Probe | 0 fehlgeschlagene Instanzen, 3 mal Meldung „nicht zustellbar“ |

Gerät 3: Agent 0.9.14 → 0.9.15 über den Server `success` (19 Fähigkeiten), Einrichtungspaket 0.17.0 neu installiert, Dienste `active`. Testkonto und Testdateien entfernt, kein Traceback. Gerät 4 bleibt auf Agent 0.9.14 und Paket 0.14.0.

## Nachtrag: Browserprüfung Safari, iPad und Firefox (23.12.2026)

Durchgeführt von Andreas anhand von `docs/PRUEFLISTE_BROWSER_0.17.0.md`. Rückmeldung am Ende: alle Punkte abgearbeitet, die Menüstruktur sei noch etwas unübersichtlich (kann später geändert werden), Firefox funktioniere wie gewollt. Einzelergebnisse je Schritt und die iPad-Tabelle zu C17-016 wurden nicht erfasst.

Zwischenbefunde im Verlauf:

- **Firefox-Anmeldung (Mac):** zunächst mehrfach `401`, Safari vom selben Rechner und Firefox auf Gerät 3 meldeten sich erfolgreich an. Später Anmeldung `200`, Liveansicht und eine Aktion in Firefox. Ursache vermutlich ausgefülltes altes Passwort oder Tippfehler; nicht belegt.
- **Alle Uploads abgelehnt (`507`):** 1,6 GB frei, Reserve 2 GB. Ursache C17-053; ältere Sicherung `/var/backups/schullinux-CFn1qMkw` mit Zustimmung gelöscht, danach 4,7 GB frei.
- Zum Zeitpunkt des Tests war auf dem Testserver vermutlich nicht mehr der reine `main`-Stand eingespielt (Aufruf von `/setup/package` um 13:26 Uhr); nicht verglichen.

In den Server-Logs nach Freigabe des Speichers belegt (Safari, Mac): Bibliotheks-Upload (10 kB), Prüfen und Verteilen, Liveansichten, Prüfungsstart, Einsammeln, Prüfungsende; keine Tracebacks. Einzelne Fehlantworten bei Liveansichten (`504` zweimal, `400` einmal) und Bildschirmabrufen (`502` zweimal); nicht untersucht.

**Nicht in den Logs belegt:** großer Upload, WLAN-Ausfall während des Uploads, Fortsetzen nach Schließen des Browsers, ZIP-Download, Archiv-Bestätigung, Abmelden; vom iPad kein schreibender Aufruf nach Freigabe des Speichers.

## Nachtrag: Abschließende Stabilisierung (24.12.2026, nur automatisch geprüft)

**Urteil unverändert: BLOCKIERT.** Auf keinem Gerät ausgeführt. Die Änderungen nach `e5267ff` (Veyon entfernt, Menü, Datenbank-Schreibreihenfolge, Prüfungsende) entwerten die früheren praktischen Nachweise für die betroffenen Bereiche.

| ID | Einstufung | Gegenstand | Stand |
| --- | --- | --- | --- |
| C17-016 | P3 | Navigation auf 390 px | behoben (Menü neu), Gerät offen |
| C17-037 | P2 | `database is locked` | Ursache ergänzt (busy-handler lässt Wartende verhungern), faire Schreibreihenfolge; ext4/Zielhardware **offen** |
| C17-045 | P1 (nur Release) | Release-Signatur | vorbereitet; Signieren **offen** |
| C17-054 | P1 | Prüfungsende meldet Erfolg trotz nicht gesperrter Geräte | behoben, praktisch offen |
| C17-055 | P2 | Verbindungen ab Python 3.13 nicht geschlossen (im Zweig eingeführt und behoben) | behoben |
| C17-056 | P3 | Update-Warnung prüft nur Vorhandensein der `agent.json` | behoben |
| C17-057 | P2 | Ein-Anfrage-Upload ohne `fsync` vor der Buchung | behoben |
| C17-058 | P2 (nur Release) | Server behielt entfernte Prüfschlüssel; Release-Bau lieferte Entwicklungsschlüssel mit aus | behoben |
| C17-059 | P3 | Wartezeit auf die Schreibsperre im Grenzfall 30 s statt 15 s | **offen** |
| C17-060 | P3 | `GET /api/exams` nimmt die Schreibsperre, solange Prüfungsaufträge offen oder `unknown` sind | **offen** |

**Zusätzlich praktisch zu prüfen**
1. Update eines Bestands mit gespeichertem `control_mode=legacy` und eines ohne wirksame `agent.json`; danach Rückstufung auf v0.16.0.
2. Prüfungsende mit Sperre bei einem getrennten Gerät: Meldung und Karte nennen es; automatisches Ende ebenso.
3. Alle Unterrichtsaktionen mit angemeldetem Schüler, am Anmeldebildschirm und bei getrenntem Agenten.
4. Wake-on-LAN mit vorhandener `veyon.json`.
5. Menü auf Safari (Mac, iPad) und Firefox.
6. Stoßtest für C17-037 mit `iostat -xt 1` und Zählung von `database is locked` im Journal (Soll 0).

## Nachtrag: Testserver mit dem Kandidaten `e3f84b6` (24.12.2026, durch Claude auf Freigabe von Andreas)

**Gesamturteil unverändert: BLOCKIERT.** Ausgeführt von der Entwicklung, keine unabhängige Abnahme. Aufbau: Debian-VM `10.1.1.26`, zwei echte Agenten 0.9.15, Async-Agentenserver. Protokolle außerhalb des Repositories im Übergabeverzeichnis (`testserver-update-e3f84b6*.log`, `testserver-stosstest-C17-037.log`).

| Nr | Prüfung | Beobachtet | Ergebnis |
| --- | --- | --- | --- |
| P17-UPDATE-02 | Update des installierten 0.17.0-Zwischenstands auf `e3f84b6` mit `scripts/update.sh` | Erster Lauf ohne Änderung abgebrochen (4870 MB frei, 5094 MB nötig). Nach Löschen der Sicherung `schullinux-TmnyjH3k` (Freigabe Andreas) und mit `SCHULLINUX_BACKUP_KEEP=100`: Update erfolgreich, Sicherung `schullinux-VqUTtyzV`; Health 0.17.0, `integrity_check` ok, `nginx -t` ok, Prüfsumme von `app.py` wie im Kandidaten, `presentation.js` entfernt, Bestandszahlen unverändert, beide Agenten verbunden | BESTANDEN |
| P17-STOSS-037-01 | 486 s Stoßtest: 23 simulierte Geräte (WebSocket-Kanal, mTLS), 3 Test-Lehrkräfte, 22 Runden mit je 8 gleichzeitigen Uploads zu 40 MiB, Nachrichten an alle simulierten Geräte etwa alle 5 s, laufende Statusabfragen; `per_address` vorübergehend 64 | 176/176 Uploads; 295 Sammelnachrichten, 3209 Zustellungen, 0 Agentenfehler; `database is locked` 0, „Datenbanksperre gescheitert“ 0, Tracebacks 0, HTTP 5xx 0; 239 Wartezeiten über 1 s, längste 5,2 s (Grenze 15 s); `POST /api/action` p95 2,26 s (Schwelle 2 s **nicht erreicht**); Abfragen p95 höchstens 1,21 s; Platte höchstens 16 % ausgelastet, Schreiblatenz höchstens 1,65 ms | BESTANDEN nur für „keine Sperrfehler in diesem Aufbau“ |
| P17-RUECKBAU-02 | Entfernen der Testdaten, `agent.json` wiederherstellen | Simulierte Geräte, Testkonten und Testdateien entfernt, `agent.json` bytegleich, beide Agenten verbunden, `integrity_check` ok | BESTANDEN mit Abweichung (unten) |

**Grenzen zu C17-037 (bleibt offen).** Die Platte war nie nahe an der Grenze, die vermutete Ursache (langsames `fsync`) trat also nicht auf. Der alte Stand wurde nicht mit derselben Last gemessen. Prüfungsabschluss, Verteilen und Einsammeln fehlten; der Lastgenerator lief auf dem Server selbst. Gemessen mit `/proc/diskstats` statt `iostat`. Vor dem Update standen in 7 Tagen 95 Meldungen `database is locked` im Journal, unter nicht vergleichbarer Last.

**Abweichung beim Rückbau.** Reste früherer Testläufe trugen dieselben Kontonamen `lasttest1` bis `lasttest3` bzw. dieselbe Konto-ID. Das Aufräumen entfernte deshalb zusätzlich 326 alte Zeilen in `upload_sessions`, 531 in `sessions` und 1 in `device_selection`. Echte Konten (ID 1, 2) waren nicht betroffen, Dateien aus früheren Läufen blieben liegen. Stand vorher: `/var/backups/last-c17037-20261224-104117/db.sqlite` auf dem Testserver. Drei beendete Prüfungen erhielten außerdem das nachgetragene Sperrergebnis (`results.end`), wie im neuen Stand vorgesehen.

**Betriebshinweis (C17-061, P3).** `/var/lib/schullinux/collections` belegt 3,0 GB und wird bei jedem Update mitgesichert. Auf dieser VM (19 GB) sind danach 4,8 GB frei; das nächste Update bricht voraussichtlich wieder wegen Platzmangels ab.

**Nicht geprüft:** Funktionen am Gerät (Sperren, Nachrichten, Bildschirm, Prüfungsende), neues Menü, praktische Rücksicherung, Zielhardware.


## Nachtrag: Schlüsselwechsel auf der Teststellung (24.12.2026, Signatur und Bedienung Andreas, Prüfung Claude)

**Gesamturteil unverändert: BLOCKIERT.** Keine unabhängige Abnahme. Protokolle im Übergabeverzeichnis (`testserver-update-d6376c6*.log`, `testserver-update-6a222e6.log`); Zustände aus der Serverdatenbank nur lesend abgefragt.

| Nr | Prüfung | Beobachtet | Ergebnis |
| --- | --- | --- | --- |
| P17-SCHLUESSEL-01 | Brücke `d6376c6`: Server-Update, 0.9.16 freigeben, an beide Geräte verteilen | Erster Versuch ohne Änderung abgebrochen (Platz). Nach Vergrößerung der Platte durch Andreas erfolgreich. Beide Aufträge 0.9.15 → 0.9.16 `success` | BESTANDEN |
| P17-SCHLUESSEL-02 | Vertrauensordner beider Geräte nach 0.9.16 | Laut Andreas auf beiden Geräten alle drei Schlüssel | BESTANDEN (Angabe Andreas) |
| P17-SCHLUESSEL-03 | Release-Stand `6a222e6`: Server-Update | Update entfernte `5ea374e86d65911c.pub`; Server vertraut `ab3e0e03b98a5a20` und `24632ace2c212a09`; Health ok, `integrity_check` ok, `nginx -t` ok, keine Tracebacks oder `database is locked` seit dem Update | BESTANDEN |
| P17-SCHLUESSEL-04 | 0.9.17 (Release-Signatur) freigeben und verteilen | Beide Aufträge 0.9.16 → 0.9.17 nach 5 s `success`, Geräte weiter verbunden; Server vermerkt `5ea374e86d65911c` als widerrufen (durch 0.9.17) | BESTANDEN |
| P17-SCHLUESSEL-05 | Vertrauensordner beider Geräte nach 0.9.17 (nur noch zwei Schlüssel) | Laut Andreas auf beiden Geräten nur noch `24632ace2c212a09.pub` und `ab3e0e03b98a5a20.pub` | BESTANDEN (Angabe Andreas) |

**Nicht geprüft:** Wechsel auf den Reserveschlüssel, Installation des release-signierten `.deb` auf einem Gerät, Ablehnung eines dev-signierten Pakets am Gerät, Rücksicherung, Funktionen im Unterricht.

**Zur Vorgeschichte.** Beide Geräte waren am 24.12. zeitweise ohne Verbindung (letzter Kontakt 12:42 Uhr, am Abend wieder verbunden); eine Ursache wurde nicht untersucht. Beide melden denselben Hostnamen `terra-test-01`. Die Zahl abgebrochener Aufträge sank beim letzten Update von 470 auf 468; nicht untersucht.

## Nachtrag: Praktische Prüfung durch Andreas (24.12.2026, Testserver `6a222e6`, Agent 0.9.17)

**Gesamturteil unverändert: BLOCKIERT.** Rückmeldung von Andreas je Gruppe („geht“); Einzelschritte, Geräte und Browserversionen wurden nicht protokolliert.

| Nr | Prüfung | Ergebnis |
| --- | --- | --- |
| P17-UNTERRICHT-01 | Bildschirm sperren und entsperren, Nachricht, Programm oder Adresse öffnen, Vorschau und Live-Bild, Dateien verteilen und einsammeln, Internetsperre | BESTANDEN (Angabe Andreas) |
| P17-PRUEFUNG-01 | Prüfungsstart und -ende, auch mit ausgeschaltetem Gerät (Meldung „nicht gesperrt“) | BESTANDEN (Angabe Andreas) |
| P17-MENUE-01 | Gruppiertes Menü in Safari (Mac, iPad) und Firefox | BESTANDEN (Angabe Andreas) |

**Damit nicht abgedeckt:** C17-037 und Lasttest auf Zielhardware, Menü bei 390 px (C17-016), Verhalten am Anmeldebildschirm, Wake-on-LAN, Update eines Bestands mit `control_mode=legacy` oder ohne wirksame `agent.json`, Rückstufung, praktische Rücksicherung, Wechsel auf den Reserveschlüssel, Installation des release-signierten `.deb`.
