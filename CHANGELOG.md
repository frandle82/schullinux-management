# Änderungsprotokoll

## Unveröffentlicht

- Fehlerbehebung bei Datenbanken mit der alten Textspalte `devices.room`: Die Geräteliste zeigt den zugeordneten Raum (vorher den alten Text, bei neuen Geräten „Ohne Raum“). Die Übernahme aus der alten Spalte läuft nur noch beim ersten Anlegen von `room_id`, sodass entfernte Zuordnungen und gelöschte Räume bei einem Dienststart nicht mehr zurückkehren. Die Spalte bleibt erhalten, es werden keine Daten gelöscht.

## v0.6.1

- Gemeinsamer Verbindungsstatus für Wartung und Dateiübertragung (`GET /api/connections`, `ready` in `GET /api/maintenance`): "bereit" erst, wenn Schlüsseldatei und `known_hosts` vorhanden und nicht leer sind. Wartungs- und Dateiansicht zeigen denselben Hinweis, ob der Kanal fehlt, unvollständig oder leer ist. Die beiden SSH-Kanäle bleiben getrennt.
- Wartung: Ein Neustart-Auftrag bleibt aktiv, bis der Client wieder antwortet (höchstens 10 Minuten). Dashboard zeigt "Neustart läuft, Client offline seit …", weitere Aktionen für das Gerät sind währenddessen gesperrt, die Rückmeldung nennt den Grund.
- Neues Hilfsskript `deployment/server/maintenance-add-client.sh` zum Einrichten weiterer Wartungs-Clients (Hostschlüssel nur nach Fingerabdruckvergleich, nur gegen Attrappen getestet). Es wird nicht vom Update installiert.
- Regressionstest, dass `/api/me` weder Passwort noch CSRF-Token ausgibt. README: Störung "Wartung nicht eingerichtet" durch Rechte an `/etc/schullinux`.
- Keine Datenbankmigration, keine Änderung an Nginx, TLS oder der Veyon-Konfiguration.

## v0.6.0

- Neue Dashboard-Aktionen: Eingaben sperren/freigeben, angemeldeten Benutzer abmelden (mit Bestätigung), Geräte per Wake-on-LAN einschalten und angemeldete Benutzer anzeigen. Die Veyon-UUIDs stammen aus dem Quellcode 4.11.7; die Wirkung von Eingabesperre und Abmelden über die WebAPI ist noch am echten Client zu bestätigen.
- Geräte erhalten eine optionale MAC-Adresse (additive Migration, Spalte `mac`). Wake-on-LAN sendet das Magic Packet vom Server (Konfiguration `wol_broadcast`, `wol_port` in `veyon.json`), da die Veyon-WebAPI ohne MAC-Adresse nichts senden kann.
- Protokoll-Ansicht für Administratoren (`GET /api/audit`) mit Filter und Limit.
- Jeder Benutzer kann das eigene Passwort ändern (`POST /api/me/password`); alle Sitzungen des Kontos werden erneuert, andere Anmeldungen beendet.
- Der Rollback-Testhaken in `scripts/update.sh` löst jetzt auch unter macOS-Bash 3.2 den Fehler-Trap aus.

## v0.5.0

- Echter Online-Status in der Oberfläche (20-Sekunden-Abfrage, Online/Offline/Deaktiviert), „Ohne Raum“-Filter, raumbezogene Auswahl.
- Geräte-, Raum- und Benutzerverwaltung mit Anlegen, Bearbeiten, Löschen.
- Präsentationsmodus über die Veyon-Demo-Funktionen (nur gegen Mock getestet).
- Zentrale Wartung (nur Administratoren): Zustand abfragen, Updates prüfen und installieren, Neustart über einen eingeschränkten SSH-Kanal mit vier festen Aktionen (nur gegen Attrappen getestet).
- Prüfungsmodus: Prüfung starten (Dateien, Dauer, Nachricht), Aufsicht, Hinweise, Beenden mit Einsammeln und Sperre; Zustand in SQLite (nur gegen Mock getestet).
- Gemeinsame Agentenregeln, Claude-Code-Skills und Antigravity-Vorbereitung.
- Das Update installiert jetzt auch die Wartungs-Clientdateien (`install-maintenance-client.sh`, `schullinux-maint`, `schullinux-maint-gate`) nach `/opt/schullinux/client` und prüft die Gesundheitsabfrage genau auf `0.5.0`.

## v0.5.0-rc.2

- Korrigiert den Live-Bildabruf hinter HTTPS: Bildschirmbilder werden jetzt
  per authentifiziertem `fetch` mit CSRF-Header geladen, nicht mehr über ein
  nicht authentifiziertes `<img>`-Element.

## v0.5.0-rc.1

- Live-Bildschirmdialog per Doppelklick oder Gerätekarte, Vollbild und Einzel-Screenshot.
- ZIP-Download für bis zu 50 ausgewählte Bildschirmbilder mit begrenzter Parallelität und Audit-Eintrag.
- Einstellbare Aktualisierung (5, 10, 15, 30, 60 Sekunden); nur sichtbare Vorschauen werden aktualisiert.
- Tatsächlicher Veyon-Dienststatus über Port 11100 und Rücksicht auf Raumfilter.
- Keine browserbasierte Fernsteuerung: Veyon 4.11.7 WebAPI stellt dafür keine dokumentierte, sichere Eingabe-Schnittstelle bereit.

## Bekannte Einschränkung

Maus- und Tastatureingaben werden bewusst nicht simuliert. Für Fernsteuerung ist der native Veyon Master zu verwenden, bis eine offiziell dokumentierte und abgesicherte Veyon-WebAPI existiert.
