# Stand 0.4.0
Main: Basissteuerung, Live-Vorschau, Datei-Upload/Verteilung/ZIP-Abholung, Inventar-API. Admin-Oberflächen unvollständig. Online-Anzeige und Raumauswahl fehlerhaft; Installer-Konfiguration widerspricht Bestandsinstallation; SFTP-Sync benötigt Sicherheitsreview.
Separater Zweig stabilisierung-0.4.1 enthält erste ungetestete Änderungen an app.py und static/app.js. Nicht als freigegeben behandeln. Keine aktuelle praktische Abnahme durch diese Dokumentationsänderung.

## Webinterface-Arbeitsstand (Branch feature/webinterface-funktionen, enthält entwicklung-0.5.0 rc.5, nicht freigegeben)
- Online/Offline: `/api/devices/status` prüft per TCP den Veyon-Dienstport (Standard 11100, Konfig `service_port`); die UI fragt alle 20 s ab. Echte Veyon-Abnahme am Testclient steht aus.
- Raumfilter inkl. „Ohne Raum“; „Alle auswählen/Auswahl löschen“ wirken nur auf die gefilterte Ansicht; Offline-Geräte werden nicht vorausgewählt.
- Geräte-, Raum- und Benutzerverwaltung mit Anlegen, Bearbeiten, Löschen (`static/admin.js`, PUT/DELETE-API, Schutz des letzten Administrators und des eigenen Kontos, Sitzungsende nach Passwortänderung).
- `/api/me` gibt keinen Passwort-Hash und keinen CSRF-Token mehr zurück.
- Präsentationsmodus: `POST /api/presentation` startet den Veyon-Demo-Server (`e4b6e743-…`) auf dem Quellgerät und Vollbild-/Fenster-Demo (`7b6231bd-…`/`ae45c3db-…`) auf den Empfängern. UUIDs und camelCase-Argumente stammen aus dem Veyon-4.11.7-Quellcode (plugins/demo/DemoFeaturePlugin.cpp), Standardport 11400 (Konfig `demo_server_port`). Nur gegen Mock getestet; offen ist, ob die Demo nach dem Schließen der WebAPI-Verbindung weiterläuft (Veyon-Master sendet Start periodisch). Beenden sendet Stop an alle beteiligten, ausgewählten Geräte.
- Einzelansicht, Vollbild und Screenshots: Live-Dialog aus entwicklung-0.5.0 (Codex, rc.1 bis rc.5); Bildabruf per `fetch` mit CSRF-Header und Datenbild (CSP-sicher). Interaktive Fernsteuerung ist mit der Veyon-WebAPI 4.11.7 nicht möglich (kein Endpunkt für Maus/Tastatur); dafür bleibt der native Veyon Master.
- Offen: Prüfungsmodus, zentrale Software- und Systemwartung, SFTP-Sicherheitsprüfung. Mobil getestet bei 390 px, Desktop 1280 px.

- Zusammenführung: Codex-Variante `refreshStatus`/`d.online` entfällt zugunsten des gemeinsamen `status`-Maps (20-s-Abfrage, TCP-Port über `service_port`). Browsertest mit `CHROMIUM_BIN` auf macOS lauffähig. Noch nicht eingearbeitet: die lokalen Commits von stabilisierung-0.4.1 (Merge-Commit, Doku).
