# Testprotokoll

> Historischer Teil: Angaben zu Veyon und zum Präsentationsmodus gelten seit der Stabilisierung von 0.17.0 nicht mehr (docs/VEYON_DEPENDENCIES.md). Aktueller Testweg: `bash scripts/test.sh` (docs/TESTING.md).

## Abnahmekandidat 0.17.0 (19. Dezember 2026, nur Testserver, nicht praktisch abgenommen)

`bash scripts/test.sh` auf dem Inhaltscommit des Kandidaten erfolgreich (Exit 0, macOS arm64, Python 3.14.4, Chrome vorhanden): 1212 Python-Tests, davon 231 übersprungen (geerbte Basisklassen und Kanal-/Empfangstests ohne Gegenstelle, wie im unabhängigen Lauf), Update- und Rollback-Test, Profilreset-Test, Chrome-Browsertest; `nginx -t` gegen echtes Nginx **übersprungen** (nicht installiert). Simulierter Lasttest 10–200 Clients ohne Upload-Zeitlimits und ohne Agentenfehler (docs/LASTTEST_0.17.0.md, Abschnitt „Nachlauf C17-003“). Identität, Prüfsummen und Reproduktion: docs/UEBERGABE_CODEX_0.17.0.md. Nicht geprüft: Debian 13, echter Nginx, echtes SFTP, echte Clients, Firefox, Safari/iPad, Zielhardware.

Fortlaufendes Protokoll des Teststatus je Version, neueste zuerst. Zustandsbegriffe (implementiert, automatisch getestet, praktisch getestet, veröffentlicht, produktiv freigegeben) erklärt docs/CURRENT_STATE.md. **Keine Version ist produktiv freigegeben.**

## Änderungen in 0.11.1 (nur Testserver)

Python-Suite, Update- und Rollback-Test (alle Updatepfade), Profilreset-Test und Browsertest laufen über `bash scripts/test.sh`. Der Browsertest hat Zeitgrenzen je Schritt und für den Gesamtlauf, beendet Browser und Profil in jedem Fall, schreibt bei Fehlern Diagnosedaten ohne Zugangsdaten (`SLMC_DIAG_DIR`) und wird **nicht** wiederholt; Stabilitätsnachweis mit `bash tests/browser_repeat.sh 10`. Chrome in CI, lokal `CHROMIUM_BIN` setzen. Nicht geprüft: echtes iPad, echte Schülergeräte, Last auf Raspberry Pi 5.

## Änderungen in 0.10.0 (nur Testserver)

140 Python-Tests, Update/Rollback, Profilreset- und Browsertest erfolgreich (16. Dezember 2026, macOS). Vorschauen nur mit Attrappen geprüft; Abnahme: docs/archiv/PRAXISABNAHME.md P2, docs/LASTTEST.md.

## Änderungen in 0.9.2 (nur Testserver)

118 Python-Tests, Update/Rollback, Profilreset- und Browsertest erfolgreich (16. Dezember 2026, macOS). Profilreset, Abgabensicherung, Einsammeln und Wiederverbindung der Live-Ansicht sind nur mit Attrappen geprüft. Praktische Schritte: docs/archiv/PRAXISABNAHME.md, Abschnitt P1.

## Änderungen in 0.9.1 (nur Testserver)

100 Python-Tests, Update/Rollback und Browsertest erfolgreich (16. Dezember 2026, macOS). Praktisch mit der Testfassung bestätigt: Bild beim ersten Versuch an Mac und iPad. Die danach aufgeräumte Fassung lief noch nicht auf den Geräten.

## Änderungen in 0.9.0 (nur Testserver)

99 Python-Tests, Update/Rollback und Browsertest erfolgreich (16. Dezember 2026, macOS). Live-Ansicht nicht praktisch geprüft; vorab lief nur der Machbarkeitstest (Xubuntu-Client, Safari auf dem iPad).

## Änderungen in 0.8.0 (nur Testserver)

95 Python-Tests, Update/Rollback und Browsertest erfolgreich (16. Dezember 2026, macOS). Praktisch bestanden: A.7–A.10 (docs/archiv/PRAXISABNAHME.md). Die Schulnetz-Einstellung ist nicht praktisch geprüft.

## Änderungen in 0.7.0 (nicht praktisch abgenommen)

0.7.0 wird auf Entscheidung von Andreas vor der Praxisabnahme veröffentlicht, um sie auf einem Testserver durchzuführen. Stand der automatischen Tests: 92 Python-Tests, Update/Rollback und Browsertest.

`bash scripts/test.sh` erfolgreich am 16. Dezember 2026 (macOS, lokales Chrome): 42 Backend-/Release-Tests, Update/Rollback, Hilfsskript, Browsertest. Neu abgedeckt, nur gegen Attrappen: Wiederverwendung und Neuaufbau der WebAPI-Leseverbindungen (401, 429, 503, Leerlauf, volle Grenze, abschaltbar), getrennte Kontingente, Anmeldung gegen gleichzeitiges Zurücksetzen/Löschen, doppeltes Prüfungsende, parallele Aktionen, gleichzeitige Anfragen am echten Server-Socket, Geräte-Reservierung beim Prüfungsstart, Zeitstempel im Screenshot-ZIP, Vorschauen nur im Sichtbereich, Fehlerabstand und Vorrang der Einzelansicht. Nicht geprüft: echtes Veyon, Last, Debian 13 / Python 3.13. Praxisabnahme: [docs/archiv/PRAXISABNAHME.md](docs/archiv/PRAXISABNAHME.md).

## Automatisiert erfolgreich

`bash scripts/test.sh` prüft:

- Python-Syntax von Backend und Verwaltungswerkzeug;
- Backend-, Migrations-, Sicherheits- und Release-Tests;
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
