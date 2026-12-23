#!/bin/bash
# Installiert den ausschließlich für SFTP bestimmten Austauschkanal auf Xubuntu-Clients.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausführen'; exit 1; }
key_file=${1:-}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
[[ -f "$here/schullinux-transfer-sync" ]] || { echo "Fehlt: $here/schullinux-transfer-sync" >&2; exit 1; }
# Die Datei läuft später als root: nichts übernehmen, was Schüler ablegen oder ändern können.
[[ -z $(find "$here" "$here/schullinux-transfer-sync" -maxdepth 0 \( -user schueler -o -perm -002 -o -type l \)) ]] || { echo "Unsicherer Ablageort: $here (nicht /tmp oder Schülerverzeichnisse verwenden)" >&2; exit 1; }
# Reset und Synchronisation müssen dieselbe Sperre benutzen; ältere Profilwerkzeuge löschen außerdem Abgaben
# ohne Sicherung bzw. ~/Arbeitsdateien und das Manifest ohne Rücksicht.
if [[ -e /usr/local/sbin/schulprofil ]] && ! { grep -q '/run/schullinux-transfer/lock' /usr/local/sbin/schulprofil && grep -q 'zurueckholen' /usr/local/sbin/schulprofil && grep -q 'Arbeitsdateien' /usr/local/sbin/schulprofil && grep -q 'abgaben-reset' /usr/local/sbin/schulprofil; }; then
 veraltet=1
else
 veraltet=0
fi
# Die neue Fassung liegt dem Client-Paket bei (profil/), im Quellbaum unter deployment/client.
profil=$here/profil; [[ -d $profil ]] || profil=$here/../deployment/client
if ((veraltet)); then
 [[ -f $profil/profil-einspielen.sh && -z $(find "$profil" "$profil"/* -maxdepth 0 \( -user schueler -o -perm -002 -o -type l \)) ]] \
  || { echo 'Zuerst das Profilwerkzeug aktualisieren: cd deployment/client && sudo bash setup.sh profil' >&2; exit 1; }
 command -v rsync >/dev/null || { echo 'rsync fehlt: apt-get install rsync' >&2; exit 1; }
 # Sicherungen entstehen durch Umbenennen; wie bei "setup.sh profil" muss alles auf einem Dateisystem liegen.
 [[ ! -d /var/lib/schulprofil ]] || [[ $(stat -c %d /var/lib/schulprofil) == $(stat -c %d /home) ]] \
  || { echo '/var/lib/schulprofil und /home liegen auf verschiedenen Dateisystemen.' >&2; exit 1; }
fi
if [[ -n "$key_file" && ( ! -f "$key_file" || ! -r "$key_file" ) ]]; then
 echo "Öffentliche Schlüsseldatei nicht lesbar: $key_file" >&2
 exit 1
fi
if [[ -n "$key_file" ]] && ! ssh-keygen -lf "$key_file" >/dev/null; then
 echo 'Keine gültige öffentliche SSH-Schlüsseldatei.' >&2
 exit 1
fi
install -d -m 755 -o root -g root /srv/schullinux-transfer
install -d -m 750 -o slmc-transfer -g slmc-transfer /srv/schullinux-transfer/unterricht /srv/schullinux-transfer/abgabe 2>/dev/null || {
 useradd --system --home /srv/schullinux-transfer --shell /usr/sbin/nologin slmc-transfer
 install -d -m 750 -o slmc-transfer -g slmc-transfer /srv/schullinux-transfer/unterricht /srv/schullinux-transfer/abgabe
}
[[ ! -L /home/schueler && ! -L /home/schueler/Unterricht && ! -L /home/schueler/Abgabe && ! -L /home/schueler/Arbeitsdateien ]] || { echo "Unsichere Verzeichnisse"; exit 1; }
# Der Profilreset verschiebt Abgaben nur durch Umbenennen; über Dateisystemgrenzen scheiterte jeder Reset.
[[ ! -e /usr/local/sbin/schulprofil ]] || [[ $(stat -c %d /srv/schullinux-transfer/abgabe) == $(stat -c %d /home) ]] \
 || { echo '/srv und /home liegen auf verschiedenen Dateisystemen; Abgaben könnten nicht gesichert werden.' >&2; exit 1; }
# Ein laufender Abgleich arbeitet mit der Kennung des Schülers: erst abwarten, dann prüfen.
install -d -m 700 /run/schullinux-transfer
exec 9>/run/schullinux-transfer/lock
flock -x 9
# Reste einer früheren Abschluss-ID (Prüfungsabschluss) gehören nicht in die neue Installation.
rm -f /run/schullinux-transfer/closure /run/schullinux-transfer/closure.result
! pgrep -u schueler >/dev/null || { echo "Schüler vor Installation abmelden"; exit 1; }
# Erst jetzt ersetzen: Schüler abgemeldet, und die Sperre schließt einen gleichzeitigen Reset aus.
if ((veraltet)); then
 bash "$profil/profil-einspielen.sh"
 echo 'Veraltetes Profilwerkzeug aktualisiert (vorherige Fassung unter /var/lib/schulprofil).'
fi
# Bestehende Ordner und Dateien bleiben unverändert; Arbeitsdateien kommt neu hinzu. Der Abgleich schützt
# Unterricht danach selbst (0555) und legt Schülerkopien nur an, wo noch keine Datei liegt (idempotent).
for d in Unterricht Abgabe Arbeitsdateien; do
  # Schülerkontrollierte Symlinks nie folgen (sonst chmod/chown auf Ziele außerhalb des Profils)
  [[ ! -L /home/schueler/$d ]] || rm -f "/home/schueler/$d"
done
install -d -m 755 /home/schueler/Unterricht /home/schueler/Abgabe
install -d -m 700 /home/schueler/Arbeitsdateien
chown -h schueler:schueler /home/schueler/Unterricht /home/schueler/Abgabe /home/schueler/Arbeitsdateien
# Zustand des Abgleichs (erkennt bearbeitete Dateien): nur für root, bleibt bei erneuter Installation erhalten.
install -d -m 700 -o root -g root /var/lib/schullinux-transfer
install -d -m 755 -o root -g root /etc/ssh/authorized_keys
if [[ -n "$key_file" ]]; then
 install -m 600 -o slmc-transfer -g slmc-transfer "$key_file" /etc/ssh/authorized_keys/slmc-transfer
elif [[ ! -e /etc/ssh/authorized_keys/slmc-transfer ]]; then
 install -m 600 -o slmc-transfer -g slmc-transfer /dev/null /etc/ssh/authorized_keys/slmc-transfer
fi
# sshd prüft diese Datei mit den Rechten des Transferkontos. Daher muss sie
# diesem Konto gehören, während das Elternverzeichnis root-kontrolliert bleibt.
chown slmc-transfer:slmc-transfer /etc/ssh/authorized_keys/slmc-transfer
chmod 600 /etc/ssh/authorized_keys/slmc-transfer
install -d -m 755 /usr/local/libexec
install -m 750 -o root -g root "$here/schullinux-transfer-sync" /usr/local/libexec/schullinux-transfer-sync
# Fähigkeit "exam-close/1" (Abschluss-ID, docs/KONZEPT_0.17.0 Abschnitt 8.6): Der Agent meldet sie nur, wenn diese root-eigene Datei
# existiert; sie wird erst nach der Installation einer Synchronisation mit dem Kennzeichen CLOSURE_PROTOCOL = 1 angelegt.
if grep -q '^CLOSURE_PROTOCOL = 1$' /usr/local/libexec/schullinux-transfer-sync; then
 rm -f /etc/schullinux-transfer-closure
 (umask 022; printf 'exam-close/1\n' >/etc/schullinux-transfer-closure)
 chown root:root /etc/schullinux-transfer-closure
else
 rm -f /etc/schullinux-transfer-closure
fi
# Fähigkeit "exam-start/1" (alte Abgaben vor einer Prüfung wegsichern), nur mit passender Synchronisation.
rm -f /etc/schullinux-transfer-start
if grep -q '^EXAM_START_PROTOCOL = 1$' /usr/local/libexec/schullinux-transfer-sync; then
 (umask 022; printf 'exam-start/1\n' >/etc/schullinux-transfer-start)
 chown root:root /etc/schullinux-transfer-start
fi
cat >/etc/systemd/system/schullinux-transfer-sync.service <<'EOF'
[Unit]
# Viele schnelle Auslösungen durch den Abgabeordner dürfen den Dienst nicht sperren.
StartLimitIntervalSec=0
[Service]
Type=oneshot
TimeoutStartSec=10min
# Fasst mehrere Speichervorgänge kurz hintereinander zu einem Lauf zusammen.
ExecStartPre=/bin/sleep 2
ExecStart=/usr/local/libexec/schullinux-transfer-sync
EOF
# Abgaben sofort bereitstellen (und das Manifest erneuern), nicht erst beim nächsten Minutentakt. Der Zeitgeber bleibt Rückfall.
cat >/etc/systemd/system/schullinux-transfer-sync.path <<'EOF'
[Unit]
Description=SchulLinux Abgabeordner beobachten
[Path]
PathChanged=/home/schueler/Abgabe
Unit=schullinux-transfer-sync.service
[Install]
WantedBy=paths.target
EOF
cat >/etc/systemd/system/schullinux-transfer-sync.timer <<'EOF'
[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
[Install]
WantedBy=timers.target
EOF
cat >/etc/ssh/sshd_config.d/schullinux-transfer.conf <<'EOF'
Match User slmc-transfer
  ChrootDirectory /srv/schullinux-transfer
  ForceCommand internal-sftp
  AuthorizedKeysFile /etc/ssh/authorized_keys/slmc-transfer
  PasswordAuthentication no
  DisableForwarding yes
  AllowTcpForwarding no
  X11Forwarding no
  PermitTTY no
Match all
EOF
systemctl daemon-reload
systemctl enable --now schullinux-transfer-sync.timer schullinux-transfer-sync.path
sshd -t
systemctl reload ssh
if [[ -z "$key_file" ]]; then
 echo 'Vorhandener Schlüssel wurde beibehalten. Für eine Ersteinrichtung: sudo install -m 600 -o slmc-transfer -g slmc-transfer KEYDATEI /etc/ssh/authorized_keys/slmc-transfer'
else
 echo 'SFTP-Transferkonto und Schlüsselzugang eingerichtet.'
fi
