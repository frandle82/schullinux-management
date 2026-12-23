# SchulLinux Management Center

Version **0.17.0** (Abnahmekandidat, Testversion, noch nicht praktisch abgenommen, nur Testserver; siehe CHANGELOG.md und docs/UEBERGABE_CODEX_0.17.0.md): Dateiverwaltung mit Übertragungswarteschlange, Upload in Stücken, Materialbibliothek und Zertifikatserneuerung; Einrichtung neuer Schülercomputer über das Dashboard (Geräteeinrichtung) und das Programm „SchulLinux Einrichtung“ ohne Fingerabdruck-Eingabe, zentrale signierte Agent-Updates, Benutzeranzeige und Screenshots ohne Veyon, Betriebsart `agent-only`. Abnahme: [docs/PRAXISABNAHME_0.14.0.md](docs/PRAXISABNAHME_0.14.0.md).

## Entwicklung mit Claude Code und Antigravity

```bash
git clone https://github.com/frandle82/schullinux-management.git
cd schullinux-management
git status --short --branch
```

Privates Repository: GitHub-Anmeldung mit Entwicklungsberechtigung erforderlich. Produktions-Deploy-Key nicht verwenden. Ordner in Antigravity öffnen oder im Terminal `claude` starten. Einstieg: [AGENTS.md](AGENTS.md), [CLAUDE.md](CLAUDE.md), [GEMINI.md](GEMINI.md), [Übergabe](docs/HANDOVER.md). Graphify optional separat einrichten. Stabilisierung-Zweig vor Weiterarbeit mit main abgleichen. Keine Produktionsinstallation aus dem Entwicklungscheckout.

**Sicherheitshinweis:** Neuinstaller und SFTP-Synchronisation haben offene Risiken (siehe deployment/README.md und docs/CURRENT_STATE.md). Keine Produktionsfreigabe. Eine kryptografische Signaturprüfung des Release-Launchers ist nicht bestätigt.

## Neu in 0.14.0: Computer einrichten, ohne Anleitung außerhalb des Dashboards
- Dashboard → **Geräteeinrichtung** → Neues Gerät einrichten (vier Schritte); am Computer mit dem Code auf `/setup` das Setup-Paket laden; ganze Räume unter „Mehrere Geräte einrichten“. Vertrauensmodell: [docs/ONBOARDING.md](docs/ONBOARDING.md), Anleitungen: [docs/ANLEITUNGEN_0.14.0.md](docs/ANLEITUNGEN_0.14.0.md), Abnahme: [docs/PRAXISABNAHME_0.14.0.md](docs/PRAXISABNAHME_0.14.0.md).

## Seit 0.13.0: Agenten zentral verwalten
- Server (Terminal am Managementserver): `sudo schullinux-update v0.14.0`. Danach im Dashboard: **Geräteeinrichtung → Agenten und Updates**, Pakete prüfen und freigeben, „Veraltete auswählen“ → Aktualisieren ([docs/AGENT_MANAGEMENT.md](docs/AGENT_MANAGEMENT.md)).
- Einmalig je vorhandenem Client (Agent 0.6.0 kann sich nicht selbst aktualisieren): [docs/CLIENT_UPDATE.md](docs/CLIENT_UPDATE.md).
- Neue Clients: Dashboard → Geräteeinrichtung → Neues Gerät einrichten, dazu [docs/CLIENT_INSTALLATION.md](docs/CLIENT_INSTALLATION.md).
- Betrieb ohne Veyon und Grenzen: [docs/VEYON_MIGRATION.md](docs/VEYON_MIGRATION.md). Sicherheit der Updates: [docs/UPDATE_SECURITY.md](docs/UPDATE_SECURITY.md).

## Hardware und Kapazitätsplanung

Verbindliche vorläufige Planungsuntergrenzen für Server, Schülergeräte, Lehrergeräte und Netzwerk nach Clientzahl: [Hardware-Mindestanforderungen](docs/HARDWARE_REQUIREMENTS.md). Die tatsächliche Kapazität muss vor Produktionsfreigabe durch Lasttests nachgewiesen werden.

## Installation

Auf dem Managementserver den freigegebenen Release-Tag auschecken und als root ausführen:

```bash
sudo bash scripts/install.sh
sudo /opt/schullinux/manage.py create-admin ADMINNAME
```

Für die bestehende Infrastruktur ist die Oberfläche über `https://10.1.1.26:8443/` erreichbar. Das Update ändert weder Nginx noch TLS; es behält `/etc/schullinux/tls.crt` und `/etc/schullinux/tls.key` unverändert bei.

Die Veyon-4.11.7-Anbindung verwendet verbindlich die zentrale lokale WebAPI `http://127.0.0.1:11080/api/v1`. Die Zielmaschine (beispielsweise `10.1.1.195`) wird über `authentication/{host}` ausgewählt. Als Schlüssel werden `users` und `/etc/veyon/keys/private/users/key` verwendet; der Schlüssel selbst wird weder in SQLite noch im Browser gespeichert.

Die verwendeten API-Aufrufe entsprechen der Veyon-WebAPI: `POST/DELETE /api/v1/authentication/{host}`, `GET /api/v1/framebuffer` und `PUT /api/v1/feature/{UUID}` mit `active` und `arguments`. Die UUIDs für Sperren, Energie, Textnachricht, Programm und Website sind im Veyon-Quellcode/der offiziellen WebAPI-Referenz geprüft.

Die Einzelansicht ist eine reine Ansicht. Maus und Tastatur eines Schülergeräts lassen sich über die Veyon-WebAPI nicht bedienen; dafür den Veyon Master verwenden.

Optionale Einträge in `/etc/schullinux/veyon.json` (noch nicht veröffentlicht, siehe CHANGELOG.md): `webapi_connection_limit`, `session_reuse`, `preview_width`. Erklärung in [deployment/README.md](deployment/README.md), „Viele Geräte“.

## Update und Rollback

Die GitHub-Releases haben **keine Release-Assets**. Der vorhandene Deploy-Key-Launcher lädt benannte Release-Tags direkt aus dem Repository; es gibt kein Archiv, das heruntergeladen werden muss. Für eine Neuinstallation den Tag auschecken (das von GitHub erzeugte Source-Archiv enthält denselben Stand). Ein Update wird so ausgeführt:

```bash
sudo schullinux-update v0.14.0
```

Bei einer vorhandenen Installation bis einschließlich v0.4.0 akzeptiert der
bereits installierte Launcher noch keine RC-Tags. Einmalig als `root` den
aktuellen Launcher aus dem signierten Tag laden und ausführen:

```bash
repo=/opt/schullinux-repository
export GIT_SSH_COMMAND='ssh -i /root/.ssh/schullinux_github -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes'
git -C "$repo" fetch --tags origin
git -C "$repo" show v0.4.1-rc.1:scripts/schullinux-update >/tmp/schullinux-update-rc
chmod 700 /tmp/schullinux-update-rc
/tmp/schullinux-update-rc v0.4.1-rc.1
rm -f /tmp/schullinux-update-rc
```

Der In-Place-Updater aktualisiert danach auch den Launcher; spätere RC-Tags
können wieder direkt mit `schullinux-update` installiert werden.

Der Installer installiert den Launcher nach `/usr/local/sbin/schullinux-update`. Existiert der bereits verwendete Deploy-Key `/root/.ssh/schullinux_github`, legt er außerdem den schreibgeschützten Checkout unter `/opt/schullinux-repository` an. Fehlt der Schlüssel, wird die Installation nicht unsicher umgangen; der Hinweis nennt die noch notwendige Bereitstellung.

`scripts/update.sh` prüft zuerst die bestehende Anwendung und SQLite-Datenbank (`PRAGMA integrity_check`), migriert Tabellen nicht destruktiv und sichert Code, Datenbank und die geänderte Systemd-Unit nach `/var/backups/schullinux-*`. Bei Fehlern stellt es alles automatisch wieder her. Nginx- und TLS-Dateien werden nicht angefasst.

Jede Sicherung enthält eine Vollkopie aller Daten, auch der Abgaben. Nach einem erfolgreichen Update bleiben die zwei neuesten Sicherungen des Skripts erhalten, ältere werden mit Meldung gelöscht (`SCHULLINUX_BACKUP_KEEP`); anders benannte Ordner bleiben unberührt. Wer einen älteren Stand länger braucht, kopiert ihn an einen anderen Ort. Reicht der Platz nicht (Sicherung plus Reserve von 10 %, mindestens 2 GiB), bricht das Update ab, bevor etwas geändert wird.

## Tests

```bash
python3 -m py_compile app.py manage.py
python3 -m unittest -v tests/test_app.py
SCHULLINUX_TEST_MODE=1 bash tests/test_update.sh
```

Das vollständige Testprotokoll und die noch erforderliche Praxisabnahme stehen
in [TESTING.md](TESTING.md).

## SFTP-Testclient für Dateiverteilung

Auf jedem Xubuntu-Testclient den öffentlichen Schlüssel des Managementservers
beispielsweise nach `/root/slmc-transfer.pub` kopieren und dann ausführen:

```bash
sudo bash /opt/schullinux/client/install-transfer-client.sh /root/slmc-transfer.pub
```

Das Skript richtet ausschließlich den Benutzer `slmc-transfer` für `internal-sftp`
ein. Sein Schlüssel liegt in `/etc/ssh/authorized_keys/slmc-transfer`; die Datei
gehört dem Transferkonto, damit `sshd` sie beim Schlüsseltest lesen kann. Das
Elternverzeichnis bleibt root-kontrolliert. Passwortlogin, Terminal und
Weiterleitungen bleiben deaktiviert. Die Ordner `unterricht` und `abgabe` im
SFTP-Chroot werden einmal pro Minute mit `/home/schueler/Unterricht/` bzw.
`/home/schueler/Abgabe/` synchronisiert.

Der SFTP-Datentransfer wurde mit einem Xubuntu-Testclient praktisch geprüft.
Nach dem Update erscheint in der Seitenleiste der Bereich **Dateien**. Dort
können Lehrkräfte Dateien hochladen, Empfänger nach Raum oder Gerät auswählen,
verteilen und Abgaben als ZIP-Archiv herunterladen. Die Originaldateien im
Schülerordner werden nicht gelöscht.

## Erforderliche Praxistests

Vor dem Einsatz müssen ein echtes Veyon-4.11.7-Schülergerät und die Schul-PKI geprüft werden: Schlüsselauthentifizierung, TLS-Zertifikatskette, Bildschirmbild, Sperren/Entsperren, Nachricht, Start von erlaubtem Programm/HTTPS-URL sowie Neustart/Herunterfahren. Ablauf: [docs/PRAXISABNAHME.md](docs/PRAXISABNAHME.md). Die Dateiverwaltung muss zusätzlich mit mehreren Geräten, großen Dateien und einem automatischen Schülerprofil-Reset abgenommen werden. Diese Funktionen lassen sich ohne reale Endgeräte nicht aussagekräftig automatisiert bestätigen.
