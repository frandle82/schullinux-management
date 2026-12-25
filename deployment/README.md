# SchulLinux – zentrale Installations- und Betriebsanleitung

Stand: 13.12.2026. Referenz: Debian 13, Xubuntu XFCE/X11, Terra Mobile 1416. Die Skripte in deployment sind aus den früheren Testpaketen weiterentwickelt, aber noch nicht auf einem physischen Terra abgenommen. Kein Produktionsrelease.

## Server
Bestehender Server 10.1.1.26: HTTPS 8443, Backend 127.0.0.1:8000, Agentenkanal TCP 8444. TLS-Dateien /etc/schullinux/tls.crt und tls.key. Dienst schullinux, Datenbank /var/lib/schullinux/db.sqlite. Geräte werden ausschließlich über den SchulLinux-Agenten gesteuert; ohne `/etc/schullinux/agent.json` gibt es keine Gerätesteuerung (Abschnitt „SchulLinux-Agent“). Eine vorhandene Veyon-Installation samt Schlüsseln und Gruppen früherer Versionen wird weder genutzt noch verändert oder gelöscht.

Als root (su -) im Repository:
```bash
apt-get install sqlite3 jq openssh-client
bash deployment/server/diagnose.sh
bash deployment/server/backup.sh
schullinux-update --check
```
Nur nach Abnahme einen konkreten Release-Tag installieren. Der vorhandene Launcher verwendet den Deploy-Key /root/.ssh/schullinux_github und Checkout /opt/schullinux-repository. Benannte Tags sind nicht automatisch kryptografisch verifiziert. Backup enthält private Schlüssel und muss geschützt bleiben. Wiederherstellung nur bei gestopptem Dienst aus passendem Backup; vorher aktuelles System sichern, Archivinhalt mit tar -tzf prüfen, Datenbank und Eigentümer kontrollieren, daemon-reload, Dienst starten, nginx -t und Health prüfen.

**Neuinstallation:** scripts/install.sh bricht ab, wenn eine Installation vorhanden ist. Es wurde nicht auf einem leeren Server erprobt und installiert das Verzeichnis `client/` nicht. Vor produktivem Einsatz in einer Test-VM prüfen. Danach `/etc/schullinux/agent.json` anlegen (Abschnitt „SchulLinux-Agent“). Keine privaten Schlüssel in Git.

### Upload in Stücken: Nginx-Route und Datenverzeichnisse (ab 0.17.0)
**Nginx.** `nginx/schullinux.conf` enthält für Neuinstallationen die Route `~ "^/api/uploads(/[0-9a-f]{32})?$"` (PUT, HEAD, POST, DELETE und GET werden unverändert an das Backend gereicht; die Methodenprüfung liegt im Backend). Nur diese Route hat `proxy_request_buffering off`, `proxy_http_version 1.1`, `client_max_body_size 9m` (Abschnitt 8 MiB plus Reserve), `proxy_read_timeout`/`proxy_send_timeout` 120s sowie `Host`, `X-Real-IP` und `X-Forwarded-Proto` wie `location /`. Alle übrigen Routen bleiben unverändert, auch `/api/files/upload` mit 100m. Das Update ergänzt bestehende Installationen über `deployment/server/nginx-uploads.sh` (nach `nginx-real-ip.sh`); manuell als root:
```bash
bash /opt/schullinux/deployment/server/nginx-uploads.sh --check   # Exit 0 = vorhanden, 10 = Ergänzung nötig, nichts wird geändert
bash /opt/schullinux/deployment/server/nginx-uploads.sh           # Sicherung <conf>.bak-<Zeitstempel>, nginx -t, Neuladen
```
Das Skript ist idempotent, fasst TLS, `location /` und alle Rechte nicht an und spielt bei Fehlern von `nginx -t` (Exit 5) oder beim Neuladen (Exit 6) die Sicherung zurück. Ein abweichender, von Hand gepflegter Block für `/api/uploads` wird nicht überschrieben (Exit 4). Schlägt die Ergänzung im Update fehl, bleibt das Update gültig; der Upload in Stücken ist dann nicht erreichbar, bis das Skript erfolgreich lief. Der Client muss `Content-Length` senden (chunked Transfer-Encoding wird vom Backend nicht ausgewertet).

**Datenverzeichnisse.** Installation und Update legen `/var/lib/schullinux/uploads` (Bestand der 0.16.0), `uploads/.sessions` und `library` mit Modus 0700 und Eigentümer `schullinux` an. Jede Ebene wird mit `O_NOFOLLOW` über Dateideskriptoren angelegt; eine Verknüpfung oder Datei an diesem Pfad bricht die Installation bzw. das Update (mit Rückbau) ab, ohne ein Ziel außerhalb zu verändern. Vorhandene Inhalte bleiben unberührt. Das Update sichert vorher das Datenverzeichnis und zusätzlich die Datenbank per SQLite-Backup-Schnittstelle (`<Sicherung>/db.sqlite.snapshot`, 0600, mit `integrity_check` geprüft); der Rückbau entfernt eine neu angelegte Bibliothek nur, wenn sie leer ist.

**Rückfall auf 0.16.0.** Die Migration ist additiv (`CREATE TABLE IF NOT EXISTS`, Eintrag in `schema_migrations`) und idempotent; 0.16.0 ignoriert die neuen Tabellen. `uploads/.sessions` und `library` passen nicht auf die Namensmuster der Aufbewahrung der 0.16.0 und werden dort weder gelöscht noch aufgeräumt. Die Nginx-Route darf bleiben: eine 0.16.0-Anwendung kennt `/api/uploads` nicht und antwortet 404. Soll sie entfernt werden, die Sicherung `/etc/nginx/sites-available/schullinux.bak-*` zurückspielen und `nginx -t` vor dem Neuladen ausführen. `update.sh` selbst verweigert eine Rückstufung; der Rückfall erfolgt von Hand aus der Sicherung.

**Rücksicherung nach erfolgreichem Update.** Den Pfad der Sicherung nennt die letzte Meldung von `update.sh` (`/var/backups/schullinux-XXXXXXXX`). Alle Änderungen seit dem Update (Aufträge, Uploads, Bibliothek, Benutzer) gehen dabei verloren. Der aktuelle Stand wird beiseitegeschoben, nicht gelöscht; dafür muss genug Platz frei sein. Als root in einer eigenen Unter-Shell (`bash`, wegen `set -e`):
```bash
set -e
B=/var/backups/schullinux-XXXXXXXX            # Pfad der Sicherung eintragen
test -d "$B/code" && test -d "$B/data"
TS=$(date +%Y%m%d-%H%M%S)
systemctl stop schullinux
mv /opt/schullinux "/opt/schullinux.vor-rueckfall-$TS"
mv /var/lib/schullinux "/var/lib/schullinux.vor-rueckfall-$TS"
cp -a "$B/code" /opt/schullinux
cp -a "$B/data" /var/lib/schullinux
if [ -f "$B/systemd/schullinux.service" ]; then cp -a "$B/systemd/schullinux.service" /etc/systemd/system/; fi
if [ -f "$B/launcher/schullinux-update" ]; then cp -a "$B/launcher/schullinux-update" /usr/local/sbin/; else rm -f /usr/local/sbin/schullinux-update; fi
systemctl daemon-reload
systemctl start schullinux
curl -fsS http://127.0.0.1:8000/api/health      # nennt die alte Version; direkt nach dem Start ggf. wiederholen
```
Bricht der Ablauf ab, ist der Dienst unter Umständen gestoppt oder unvollständig. Der bisherige Stand bleibt unter `*.vor-rueckfall-<Zeit>` erhalten. Dann die restlichen Befehle ab der abgebrochenen Stelle mit denselben Werten für `B` und `TS` einzeln ausführen; ein nur teilweise kopiertes Ziel vorher umbenennen.

Ist die Datenbank in `data/` beschädigt, liegt ein geprüfter Stand in `$B/db.sqlite.snapshot` (nach `/var/lib/schullinux/db.sqlite` kopieren, `db.sqlite-wal` und `db.sqlite-shm` entfernen, Eigentümer `schullinux`).

### Wake-on-LAN

`/etc/schullinux/veyon.json` wird nur noch für die optionalen Einträge `"wol_broadcast"` (Standard `255.255.255.255`) und `"wol_port"` (Standard 9) gelesen; der Dateiname bleibt für bestehende Installationen erhalten. Die Datei darf fehlen. Andere Einträge älterer Versionen werden ignoriert.

## Client
Xubuntu LTS minimal installieren, schuladmin als Administrator, XFCE X11, schueler ohne sudo. Snapshot/Backup erstellen. Repository-Dateien auf Client kopieren, keine GitHub-Deploy-Schlüssel auf Schülergeräten.
```bash
cd deployment/client
sudo bash setup.sh basis
sudo bash setup.sh informatik
# optional:
sudo bash setup.sh wine
sudo bash setup.sh localsend /pfad/LocalSend.deb
```
Das Modul basis fragt das gemeinsame Schülerpasswort verdeckt zweimal ab. Für bestehende Clients genügt sudo bash setup.sh passwort. Das vereinbarte Passwort wird nicht in Git gespeichert. Die bestehende Sitzung bleibt erhalten; die lokale Bildschirmsperre kann mit dem Schülerpasswort aufgehoben werden. Autologin und Bildschirmsperre durch die Lehrkraft sind davon unabhängig. Schülerkonto ohne sudo belassen.

Paketnamen auf Zielversion prüfen; keine erzwungenen Paketüberschreibungen. JavaEditor/GuiPy und IoStick-Ersatz separat testen. Als schueler im grafischen Terminal bash desktop.sh starten. XFCE-Leiste unten, Whisker-Menü links, Fensterknöpfe, Status und Uhr rechts. Optional sudo bash panel-sperre.sh (betrifft auch Admin). LocalSend eindeutiger Gerätename, Empfangsbestätigung, Verschlüsselung, kein Auto-Accept. LocalSend 53317 TCP/UDP nur im erlaubten Netz. Keine pauschalen Firewallfreigaben. Testclient 10.1.1.195 im Management Center registrieren.

## Profilreset (destruktiv)
Vorher alle Schülerdateien sichern. Kein Overlayroot verwenden; findmnt / prüfen. Schüler abmelden, auf Textkonsole als schuladmin anmelden.
```bash
sudo systemctl stop lightdm
sudo bash setup.sh profil
sudo schulprofil sichern
sudo schulprofil an
sudo reboot
```
LightDM-Autologin bei Bedarf separat in /etc/lightdm/lightdm.conf.d/50-schule.conf konfigurieren: [Seat:*], autologin-user=schueler, autologin-user-timeout=0. Reset löscht Änderungen im Schülerhome einschließlich Unterricht; Abgaben werden vorher gesichert (siehe unten). Keine echten Zugangsdaten im Muster. Wartung: schulprofil aus, neu starten, Muster bearbeiten, abmelden, LightDM stoppen, erneut sichern und aktivieren. Rettung: schulprofil aus; systemctl restart schulprofil; systemctl restart lightdm. Kein vollständiger Festplattenschutz. Vor Klonen individuelle Hostnamen, SSH-Hostkeys, machine-id, LocalSend-Identität und Netzwerkzuordnung planen. Keine privaten Schlüssel klonen.

**Bestehende Clients** erhalten die Änderungen nicht durch ein Server-Update. Als Administrator bei abgemeldetem Schüler nacheinander erneut ausführen: `cd deployment/client && sudo bash setup.sh profil`, danach (falls Dateitransfer eingerichtet) `sudo bash client/install-transfer-client.sh`. Das Muster muss nicht neu gesichert werden. Für die stabilere Live-Ansicht außerdem `sudo bash client/install-agent-client.sh https://SERVER:8443 SERVER_TLS.crt` (kein neuer Token nötig, der Agent muss Version 0.3.1 melden).

**Was der Reset vorher beendet:** Er entfernt crontab, at-Aufträge und linger des Kontos `schueler`, trägt es dauerhaft in `/etc/cron.deny` (und eine vorhandene `/etc/at.deny`) ein, stoppt den Benutzerdienst und beendet übrige Schülerprozesse. Lässt sich das nicht vollständig durchführen, wird nichts zurückgesetzt und LightDM startet nicht (`journalctl -u schulprofil`). Ein manueller `schulprofil reset` wird bei angemeldetem Schüler verweigert.

**Prüfungsstart:** Alte Abgaben werden beim Start einer Prüfung in dieselbe Sicherung verschoben (Agent ab 0.9.7, aktueller Transfer-Installer). Ohne eingerichteten Profilreset werden diese Sicherungen nicht automatisch nach 14 Tagen gelöscht.

**Gesicherte Abgaben:** Vor dem Löschen werden `~/Abgabe` und der Inhalt des Austauschordners `abgabe/` nach `/var/lib/schulprofil/abgaben/<UTC-Zeit>-<Kennung>/` verschoben (nur root). Gelingt das nicht, bleibt alles unverändert. Voraussetzung: `/home`, `/srv` und `/var/lib` auf demselben Dateisystem; `setup.sh profil` bricht sonst ab. Jeder Reset, der Abgaben wegsichert, wird in `/var/lib/schulprofil/abgaben-reset` vermerkt; eine Prüfung, während der das geschah, gilt für das Gerät nie als vollständig. Dafür müssen Profilreset (`setup.sh profil`) und danach der Transfer-Installer auf dem Client aktualisiert sein, sonst meldet der Server höchstens „unverifiziert“.
```bash
sudo schulprofil abgaben                 # Sicherungen auflisten
sudo schulprofil zurueckholen ORDNER     # in den Austauschordner legen, dann im Dashboard einsammeln
```
Zurückgeholte Dateien heißen `frueher-<ORDNER>_<Name>`, Unterordner werden aufgelöst, Sonderzeichen ersetzt; Links und versteckte Dateien bleiben außen vor, vorhandene Dateien werden nie überschrieben. Je Datei gelten 100 MiB, für alle zurückgeholten zusammen 200 Dateien bzw. 500 MiB. Was beim nächsten Reset noch im Austauschordner liegt, wird erneut gesichert. Sicherungen werden beim Reset nach 14 Tagen gelöscht und im Journal mit Ordnername und Dateizahl vermerkt; wegen möglicher falscher Uhrzeit erst, wenn Resets sie an mindestens drei verschiedenen Tagen gesehen haben (bei selten genutzten Geräten also später). Ohne Reset wird nichts gelöscht. Grenzen gegen volles Speichermedium: je Reset höchstens 1 GiB bzw. 2000 Dateien (was darüber liegt, wird mit Warnung im Journal verworfen), alle Sicherungen zusammen 5 GiB (dann weichen die ältesten vor Ablauf der 14 Tage, mit Warnung). Ein Reset endet nach spätestens 15 Minuten; danach bleibt LightDM aus, die Administration kann sich anmelden.

**Rückbau:** `sudo schulprofil aus`; `/etc/systemd/system/lightdm.service.d/lightdm-reset.conf`, `/etc/systemd/system/schulprofil.service`, `/usr/local/sbin/schulprofil` und `/etc/polkit-1/rules.d/49-schulprofil-linger.rules` entfernen, `sudo systemctl daemon-reload`; bei Bedarf die Zeile `schueler` aus `/etc/cron.deny` und `/etc/at.deny` löschen. `/var/lib/schulprofil/abgaben` erst nach dem Einsammeln entfernen.

## Dateitransfer (0.4.0)
Server: bash deployment/server/transfer-key.sh erzeugt bei Bedarf einen separaten SFTP-Schlüssel und transfer.json. Bestehende Konfiguration bleibt erhalten. Nur die .pub-Datei auf Clients übertragen. Hostschlüssel über lokale Clientkonsole (ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub) verifizieren; ssh-keyscan-Ausgabe erst nach Fingerprintvergleich in die konfigurierte known_hosts aufnehmen. StrictHostKeyChecking nicht deaktivieren.

Client: client/install-transfer-client.sh und client/schullinux-transfer-sync gemeinsam in ein nur für Administratoren beschreibbares Verzeichnis kopieren (nicht /tmp). Die Synchronisation liest und schreibt nur mit den Rechten des jeweiligen Kontos; Abgaben sind auf 200 Dateien bzw. 500 MiB im Ziel begrenzt, 1 GiB bleibt frei, Überschreitungen stehen im Journal (`journalctl -u schullinux-transfer-sync`). Die Absicherung von Abgleich und Profilreset ist noch nicht am echten Client abgenommen (docs/archiv/PRAXISABNAHME.md, Abschnitt P1). Bis dahin nur Testgeräte, kein Schülerbetrieb.

Bestehende Clients: zuerst bei installiertem Profilreset `sudo bash setup.sh profil`, danach den Transfer-Installer erneut ausführen (gemeinsame Sperre). Ein Server-Update ändert die Clients nicht.

openssh-server vorab installieren; öffentlichen Schlüssel lokal bereitstellen; sudo bash client/install-transfer-client.sh /root/slmc-transfer.pub. Prüfen: sshd -t, systemctl status ssh schullinux-transfer-sync.timer. TCP 22 nur vom Managementserver zulassen. Übertragung kann bis zu einer Minute dauern. Abgaben vor Neustart einsammeln; keine automatische Löschung ohne abgestimmte Aufbewahrungsregeln.

## Zentrale Wartung (0.5.0, nur Administratoren)
Die Wartung nutzt einen eigenen SSH-Kanal, getrennt vom SFTP-Transfer. Es gibt vier feste Aktionen: `status`, `check` (apt-get update und Simulation), `upgrade` (apt-get upgrade, nur wenn kein Schüler angemeldet ist) und `reboot` (nach 10 Sekunden). Freie Befehle und Paketinstallationen sind nicht möglich.

Server: `sudo bash deployment/server/maintenance-key.sh` erzeugt `id_maint_ed25519` (Dienstbenutzer `schullinux`) und `/etc/schullinux/maintenance.json`. Hostschlüssel jedes Clients prüfen und in `/var/lib/schullinux/ssh/known_hosts` eintragen (`StrictHostKeyChecking=yes`).

Client (als root, Schüler abgemeldet): `.pub`-Datei des Servers übertragen und `sudo bash client/install-maintenance-client.sh id_maint_ed25519.pub` ausführen. Das Skript legt den gesperrten Benutzer `slmc-maint` an, installiert `/usr/local/libexec/schullinux-maint` und `-gate`, schreibt `authorized_keys` mit `restrict,command="…-gate"`, eine sudoers-Datei mit genau vier Aufrufen (ohne Platzhalter) und `/etc/ssh/sshd_config.d/schullinux-maint.conf` (kein TTY, keine Weiterleitung, kein Passwort).

Weitere Clients einrichten (Server, als root): `deployment/server/maintenance-add-client.sh` liegt nur im Repository-Checkout, nicht unter `/opt/schullinux`. Das Skript auf den Server kopieren (Prüfsumme vergleichen) und ausführen: `sudo bash maintenance-add-client.sh [-u ADMIN] HOST...` oder `-f DATEI` mit einer Adresse je Zeile. Je Client fragt es den Fingerabdruck ab, den man an der Konsole des Clients mit `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` abliest. Nur bei exakter Übereinstimmung wird der Hostschlüssel in `known_hosts` eingetragen; ein abweichender bestehender Eintrag wird nie überschrieben. Danach installiert es den Kanal per Administrator-SSH (Hostschlüssel als Vertrauensanker, einmalige Passwortabfrage, Schüler abgemeldet bestätigen) und testet ihn. Mit `--nur-vertrauen` entfällt die Installation (Client bereits eingerichtet). Die Client-Skripte werden aus `/opt/schullinux/client/` übernommen.

Störung "Wartung nicht eingerichtet" trotz vorhandener `maintenance.json`: Der Dienstbenutzer `schullinux` muss `/etc/schullinux` betreten und die Datei lesen können (Verzeichnis und Datei für die Gruppe `schullinux` lesbar, die Datei bleibt für andere gesperrt). Prüfen: `ls -ld /etc/schullinux; ls -l /etc/schullinux; sudo -u schullinux cat /etc/schullinux/maintenance.json`. Nach einer Rechteänderung `sudo systemctl restart schullinux`. Zugleich kann das Journal melden, dass `veyon.json` (falls vorhanden) nicht lesbar ist. Beim ersten Server lag die Ursache an den Rechten von `/etc/schullinux`; nach der Korrektur und einem Dienstneustart war die Wartung nutzbar.

Rückbau auf einem Client: `sudo rm /etc/ssh/authorized_keys/slmc-maint /etc/sudoers.d/schullinux-maint /etc/ssh/sshd_config.d/schullinux-maint.conf /usr/local/libexec/schullinux-maint /usr/local/libexec/schullinux-maint-gate; sudo userdel slmc-maint; sudo systemctl reload ssh`.

Sicherheitsmodell: Wer den privaten Schlüssel auf dem Server besitzt, kann auf allen Clients diese vier Aktionen als root auslösen (Updates einspielen, Neustart). Der Schlüssel ist daher nur für den Dienstbenutzer lesbar (0600) und darf nie ins Repository. Praxisabnahme an einem Testclient vor dem Einsatz: Status, Updatesuche, Update mit abgemeldetem Schüler, Verweigerung bei angemeldetem Schüler, Neustart.

## Internetsperre
Sperrt nur das Konto `schueler`: erreichbar bleiben der Client selbst, das Schulnetz und die in der Ansicht „Internet“ freigegebenen Domains (mit Subdomains). Web-Zugriffe (TCP 80/443) gehen durch einen lokalen Filter (von systemd gehaltener Port 812), der bei HTTPS den Namen aus der SNI prüft und nichts entschlüsselt; freigegebenes HTTP wird nur auf HTTPS umgeleitet. DNS-Anfragen des Schülerkontos (Port 53, an jeden Server) beantwortet derselbe Dienst: öffentlich nur A/AAAA für freigegebene Domains, dazu einteilige Namen, `.lan`, `.intern`, `.internal`, `.home.arpa`, `.fritz.box` und die eingerichteten Namensendungen. Alles andere, auch QUIC, wird abgewiesen. Scheitert beim Booten der Aufbau der Regeln, startet LightDM nicht. Bei eingerichtetem Schulnetz darf das Konto `schueler` dauerhaft (auch ohne Sperre) keine eigenen Netzwerk-, VPN- oder Hotspot-Profile anlegen; vorhandene Verbindungen bleiben nutzbar, neue WLANs richtet die Administration ein.

Einrichtung je Client (zusätzlich zur Wartung): `sudo apt-get install nftables`, dann `sudo bash client/install-maintenance-client.sh id_maint_ed25519.pub 10.1.1.0/24` (Schulnetz anpassen; weitere Argumente sind zusätzliche Netze oder interne Namensendungen wie `schule.lan`, nötig, wenn Schulserver unter einem eigenen Domainnamen erreicht werden) bzw. auf dem Server `maintenance-add-client.sh -n 10.1.1.0/24 HOST...`. Client-Dateien einschließlich `schullinux-internet` müssen beisammen liegen.

Schulnetz ändern: Administratoren tragen in der Ansicht „Internet“ private Netze und interne Endungen ein. Endungen müssen intern sein (`.lan`, `.intern`, `.internal`, `.home.arpa`, `.fritz.box`); Schulserver unter einer öffentlichen Domain gehören in die Liste der freigegebenen Seiten. Die Netze werden bei jedem Sperren mitgeschickt und ersetzen auf dem Client `/etc/schullinux-internet.conf`; ein leeres Feld ändert dort nichts. Die Ersteinrichtung mit einem Netz bleibt je Client nötig. Ältere Client-Stände lehnen das Sperren mit vorgegebenen Netzen ab („Client veraltet“).

Notfall am Client (auch wenn LightDM nicht startet): `sudo /usr/local/libexec/schullinux-internet off`, dann `sudo systemctl restart lightdm`. Die Sperre bleibt sonst auch nach Neustarts bestehen. Rückbau zusätzlich: `/usr/local/libexec/schullinux-internet`, `/etc/systemd/system/schullinux-internet{.service,.socket,-rules.service}`, `/etc/systemd/system/lightdm.service.d/schullinux-internet.conf`, `/etc/schullinux-internet.conf`, `/var/lib/schullinux-internet`, `/etc/polkit-1/rules.d/49-schullinux-internet.rules`, danach `systemctl daemon-reload`.

Grenzen: Proxys oder Tunnel im Schulnetz umgehen die Sperre. Die Namensauflösung über D-Bus bzw. Varlink von systemd-resolved (`resolvectl`) wird nicht gefiltert; ein eigens dafür geschriebenes Tunnelprogramm könnte das nutzen. Steht in `/etc/nsswitch.conf` bei `hosts:` das Modul `resolve`, umgeht jede Auflösung den Filter (der Installer warnt). Freigaben gelten für alle Subdomains, etwa `google.com` auch für `script.google.com`; möglichst genau freigeben. Ein `nft flush ruleset` oder `systemctl reload nftables` von Hand entfernt die Sperre bis zum erneuten Sperren. Eine Anmeldung auf der Textkonsole wird bei fehlgeschlagenem Regelaufbau nicht verhindert. Wer eine freigegebene Seite bei einem großen Hoster nutzt, kann unter Umständen andere Seiten desselben Servers erreichen. Seiten ohne SNI oder mit verschlüsseltem ClientHello (ECH) werden blockiert. Kein Schutz, wenn Schüler root-Rechte haben.

## Abnahme
Anmeldung, tatsächliches Livebild, Sperren/Entsperren, Nachricht, Webseite, Programm, Screenshot, Vollbild, Dateiverteilung und Einsammeln, Neustart/Herunterfahren zuletzt. HTTP 200 allein ist kein Ausführungsnachweis. Test mit mehreren Geräten, Profilreset, Offline-Client, großen Dateien, fehlerhaften Dateinamen, Backup/Restore. Vor 20–50 Geräten Lasttest und physischer Pilot. Prüfungsmodus separat entwickeln. Diagnose: bash deployment/client/diagnose.sh bzw. deployment/server/diagnose.sh.

## Historische Reparaturen
0.2.3 benötigte lokal Benutzer-ID- und Rollenreparatur, Migration ip -> host, framebuffer ohne Query, PNG-Erkennung, 30s Timeout, 2s nach Login und 5s nach Aktion, Nachrichtenargument text, Traceback-Protokollierung. Diese Referenz nicht blind auf neuere Versionen anwenden. Release-Migration und Funktionsregression separat prüfen.

## SchulLinux-Agent (für die Gerätesteuerung erforderlich)

Der Agent meldet die Erreichbarkeit und führt Bildschirmabruf, Aktionen, Prüfungsabläufe und die Internetsperre aus. Für die Sperre muss der Filter wie oben unter „Internetsperre“ eingerichtet sein (`install-maintenance-client.sh … SCHULNETZ`).

1. Server: `/etc/schullinux/agent.json` anlegen (Format in docs/AGENT_PROTOCOL.md), `chown root:schullinux`, `chmod 640`, dann `systemctl restart schullinux`. In der Firewall TCP 8444 nur aus dem Schulnetz freigeben.
Live-Ansicht (docs/LIVE_VIEW.md): Der Client braucht zusätzlich GStreamer; das Installationsskript nennt die Pakete. Die Übertragung startet erst nach der nächsten Anmeldung des Schülers. Das iPad muss bei aktiver Internetsperre in den Schulnetzen liegen, zwischen iPad und Client muss UDP erlaubt sein.

2. Eine Kopie von `/etc/schullinux/tls.crt` auf den Client bringen (nie `tls.key`).
3. Dashboard → Geräte → „Agent registrieren“, am Client `sudo bash client/install-agent-client.sh https://SERVER:8443 tls.crt` und den Token einfügen.

Abschalten: `agent.json` entfernen und den Dienst neu starten; am Client `systemctl disable --now schullinux-agent`.

Bestehende Clients bringen (0.11.1 ändert keine Client-Dateien, Agent bleibt 0.5.0): [docs/CLIENT_UPDATE.md](../docs/CLIENT_UPDATE.md).

### Fernsteuerung (0.11.0, Standard: aus)

Vertrag und Bedrohungsmodell: docs/REMOTE_CONTROL.md. Voraussetzungen je Client: eingerichteter Agent, X11-Sitzung, `libxtst6` und die GStreamer-Elemente `sctpenc`/`sctpdec` (`gstreamer1.0-plugins-bad`). Server und Client müssen auf demselben Stand sein.

```bash
sudo FERNSTEUERUNG=1 bash client/install-agent-client.sh https://SERVER:8443 tls.crt   # freischalten (kein neuer Token)
sudo FERNSTEUERUNG=0 bash client/install-agent-client.sh https://SERVER:8443 tls.crt   # sperren
```

Ohne `FERNSTEUERUNG` ändert ein erneuter Installerlauf nichts an der Freischaltung. Nach dem Freischalten oder einem Update muss sich der Schüler neu anmelden. Sofort sperren ohne Installer: `sudo rm /etc/schullinux-remote-control`; eine laufende Steuerung endet mit der nächsten Meldung des Agenten (wenige Sekunden, höchstens etwa 35). Vor einer Rückkehr auf eine ältere Client-Version die Datei ebenso entfernen.

Grenzen:
- **Keine Passwörter über die Fernsteuerung eingeben.** Der Sitzungs-Agent läuft als Schüler; ein Schülerprogramm kann ihn ersetzen, das Bild fälschen und Eingaben mitlesen, oder ihn beenden und damit die Steuerung abbrechen.
- Gesteuert wird nur die angemeldete Schülersitzung, nicht der Anmeldebildschirm.
- Eine Steuerung endet nach spätestens 5 Minuten, außerdem nach 6 Sekunden ohne Nachricht vom Browser, nach 2 Minuten ohne Eingabe und nach 35 Sekunden ohne Abgleich mit dem Agenten. Ein Abbruch durch den Server kann bis zu 35 Sekunden brauchen.
- Bildschirmsperre oder Vollbildfenster können den roten Hinweis verdecken.
- Stürzt der Sitzungs-Agent ab, startet er neu und gibt gehaltene Tasten frei. Wird auch sein Elternprozess beendet, bleibt eine gehaltene Taste bis zur Neuanmeldung gedrückt.
- Noch nicht am echten Gerät abgenommen; bis dahin nur auf Testclients freischalten.
