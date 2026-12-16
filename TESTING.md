# Testprotokoll v0.6.1

Stand: 16. Dezember 2026. Dieses Dokument beschreibt den Teststatus des
Stands v0.6.1, veröffentlicht am 16. Dezember 2026. Vor der Veröffentlichung wurde genau der getaggte Stand praktisch abgenommen (siehe unten).

## Automatisiert erfolgreich

`bash scripts/test.sh` prüft:

- Python-Syntax von Backend und Verwaltungswerkzeug;
- 29 Backend-, Migrations-, Sicherheits- und Release-Tests;
- CSP- und MIME-Header für externe CSS- und JavaScript-Dateien;
- CSRF-Schutz der Dateisammlung sowie Zugriffsschutz auf fremde ZIP-Archive;
- Migrationspfad einer 0.1-Datenbank mit `name`/`hash` und Gerätefeld `ip`;
- Update-Kompatibilität, Daten-/Raumerhalt und automatischen Rollback,
  einschließlich neu angelegter Anwendungsdateien und des Update-Launchers;
- Chromium-Browsertest für Anmeldung, Geräteauswahl und Dateiverwaltung;
- Live-Dialog-, Screenshot- und ZIP-Regressionstests mit simulierten Geräten;
- Verwaltung (Geräte, Räume, Benutzer), Statusendpunkt, Präsentations-, Prüfungs- und Wartungsmodus (Aktionen, Rechte, Doppelstart, SSH-Argumente, Client-Skripte gegen Injektion) gegen eine Veyon-Attrappe;
- Neue Aktionen (Eingaben sperren, Abmelden mit Bestätigung, Wake-on-LAN, Benutzerabfrage), Protokoll, Passwortwechsel mit Sitzungserneuerung, MAC nur für Administratoren; Browser-Durchklick inkl. Überlaufprüfung bei 390 px (nur gegen Mocks);
- Browsertest lokal mit `CHROMIUM_BIN=<Pfad zu Chrome/Chromium>`;
- Syntax der Debian-/Updater-/Xubuntu-Skripte;
- Hilfsskript für weitere Wartungs-Clients mit Attrappen für `ssh`, `scp` und `ssh-keyscan`.

## Kompatibilitätsprüfung

- Debian 13: standardbibliotheksbasiertes Python, systemd-Unit und
  `schullinux-update` wurden statisch und im isolierten Update-Test geprüft.
- Xubuntu: das Client-Skript verwendet Bash, systemd, OpenSSH `internal-sftp`
  und einen eingeschränkten Transferbenutzer. Die SFTP-Verteilung und der
  Abgabeabruf wurden zuvor mit dem Xubuntu-Testclient praktisch geprüft.
- Veyon 4.11.7: der Code verwendet die zentrale WebAPI
  `http://127.0.0.1:11080/api/v1`, `authentication/{host}`, den unveränderten
  Endpunkt `framebuffer`, `Connection-Uid` und Feature-Aufrufe. Ohne eine
  laufende Veyon-Instanz ist kein automatisierter Live-Integrationstest möglich.
  Die dokumentierte WebAPI bietet keine sichere browserbasierte Eingabe- oder
  Fernsteuerungsschnittstelle; daher wird Fernsteuerung nicht vorgetäuscht.

## Erforderliche Praxisabnahme

Vor einer stabilen Freigabe auf dem Debian-Testserver und mit echten
Xubuntu-Schülergeräten prüfen: Login über HTTPS:8443, Veyon-Bildschirmabruf,
Sperren/Entsperren, Nachrichten, Programm-/Webstart, Energieaktionen,
Dateiverteilung und -sammlung mit mehreren Geräten, großen Dateien und nach
einem Schülerprofil-Reset. Nginx, TLS, Veyon-Schlüssel und die SQLite-Datenbank
werden vom Update nicht verändert.

## Praxisabnahme 0.6.1

Stand `c1c570f22cc86d286c5c571e9db8c2386aca3c4a`, abgenommen von Andreas in einer getrennten Instanz auf dem Server (eigene Datenbank, nur localhost, echter Wartungsschlüssel) gegen einen Testclient (Ubuntu 26.04.1). Bestanden: Versionsanzeige, Gerät anlegen, Hinweise in Wartung und Dateien, Status, Updates prüfen mit Doppelklick, Neustart mit Anzeige "Neustart läuft", Sperre während des Neustarts, Rückkehr des Clients, Protokoll. Das Serverupdate auf 0.6.1 ist danach erfolgt.

Nicht Teil dieser Abnahme: die Punkte unter "Erforderliche Praxisabnahme" außerhalb der Wartung (Anmeldung über HTTPS:8443, Veyon-Funktionen, Dateiverteilung und -sammlung, Profil-Reset). Ebenfalls nicht praktisch geprüft: der Hinweis bei leerer `known_hosts` (nur automatischer Test) und `deployment/server/maintenance-add-client.sh` an einem echten Client (nur Attrappen).

## Installation

```bash
sudo schullinux-update v0.6.1
```

Das Update legt vor Änderungen eine Sicherung unter `/var/backups/schullinux-*`
an und stellt sie bei einem Fehler automatisch wieder her.

Bei einem bereits installierten Launcher aus v0.4.0 zunächst den in der
README beschriebenen RC-Bootstrap ausführen. Er lädt den Launcher direkt aus
dem Tag; das eigentliche Update bleibt unverändert gesichert und rollbackfähig.
