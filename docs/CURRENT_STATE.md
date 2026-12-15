# Stand 0.4.0
Main: Basissteuerung, Live-Vorschau, Datei-Upload/Verteilung/ZIP-Abholung, Inventar-API. Admin-Oberflächen unvollständig. Online-Anzeige und Raumauswahl fehlerhaft; Installer-Konfiguration widerspricht Bestandsinstallation; SFTP-Sync benötigt Sicherheitsreview.
Separater Zweig stabilisierung-0.4.1 enthält erste ungetestete Änderungen an app.py und static/app.js. Nicht als freigegeben behandeln. Keine aktuelle praktische Abnahme durch diese Dokumentationsänderung.

## Webinterface-Arbeitsstand (Branch feature/webinterface-funktionen, nicht freigegeben)
- Online/Offline: `/api/devices/status` prüft per TCP den Veyon-Dienstport (Standard 11100, Konfig `service_port`); die UI fragt alle 20 s ab. Echte Veyon-Abnahme am Testclient steht aus.
- Raumfilter inkl. „Ohne Raum“; „Alle auswählen/Auswahl löschen“ wirken nur auf die gefilterte Ansicht; Offline-Geräte werden nicht vorausgewählt.
- Geräte-, Raum- und Benutzerverwaltung mit Anlegen, Bearbeiten, Löschen (`static/admin.js`, PUT/DELETE-API, Schutz des letzten Administrators und des eigenen Kontos, Sitzungsende nach Passwortänderung).
- `/api/me` gibt keinen Passwort-Hash und keinen CSRF-Token mehr zurück.
- Offen: Fernsteuerung, Präsentations- und Prüfungsmodus (Veyon-Feature-UUIDs nicht am Zielsystem verifiziert; WebAPI bietet keine interaktive Fernsteuerung), zentrale Software- und Systemwartung, SFTP-Sicherheitsprüfung. Mobil getestet bei 390 px, Desktop 1280 px.
