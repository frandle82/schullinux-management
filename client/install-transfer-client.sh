#!/bin/bash
# Installiert den ausschließlich für SFTP bestimmten Austauschkanal auf Xubuntu-Clients.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausführen'; exit 1; }
key_file=${1:-}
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
install -d -m 755 /home/schueler/Unterricht /home/schueler/Abgabe
chown -R schueler:schueler /home/schueler/Unterricht /home/schueler/Abgabe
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
cat >/usr/local/libexec/schullinux-transfer-sync <<'EOF'
#!/bin/bash
set -Eeuo pipefail
install -d -m 755 /home/schueler/Unterricht /home/schueler/Abgabe
find /srv/schullinux-transfer/unterricht -maxdepth 1 -type f -print0 | while IFS= read -r -d '' f; do install -m 640 -o schueler -g schueler "$f" "/home/schueler/Unterricht/$(basename "$f")"; done
find /home/schueler/Abgabe -maxdepth 1 -type f -print0 | while IFS= read -r -d '' f; do install -m 640 -o slmc-transfer -g slmc-transfer "$f" "/srv/schullinux-transfer/abgabe/$(basename "$f")"; done
EOF
chmod 750 /usr/local/libexec/schullinux-transfer-sync
cat >/etc/systemd/system/schullinux-transfer-sync.service <<'EOF'
[Service]
Type=oneshot
ExecStart=/usr/local/libexec/schullinux-transfer-sync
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
  AllowTcpForwarding no
  X11Forwarding no
  PermitTTY no
EOF
systemctl daemon-reload
systemctl enable --now schullinux-transfer-sync.timer
sshd -t
systemctl reload ssh
if [[ -z "$key_file" ]]; then
 echo 'Vorhandener Schlüssel wurde beibehalten. Für eine Ersteinrichtung: sudo install -m 600 -o slmc-transfer -g slmc-transfer KEYDATEI /etc/ssh/authorized_keys/slmc-transfer'
else
 echo 'SFTP-Transferkonto und Schlüsselzugang eingerichtet.'
fi
