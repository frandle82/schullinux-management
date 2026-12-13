#!/bin/bash
# Installiert den ausschließlich für SFTP bestimmten Austauschkanal auf Xubuntu-Clients.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausführen'; exit 1; }
install -d -m 755 -o root -g root /srv/schullinux-transfer
install -d -m 750 -o slmc-transfer -g slmc-transfer /srv/schullinux-transfer/unterricht /srv/schullinux-transfer/abgabe 2>/dev/null || {
 useradd --system --home /srv/schullinux-transfer --shell /usr/sbin/nologin slmc-transfer
 install -d -m 750 -o slmc-transfer -g slmc-transfer /srv/schullinux-transfer/unterricht /srv/schullinux-transfer/abgabe
}
install -d -m 755 /home/schueler/Unterricht /home/schueler/Abgabe
chown -R schueler:schueler /home/schueler/Unterricht /home/schueler/Abgabe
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
  AllowTcpForwarding no
  X11Forwarding no
  PermitTTY no
EOF
systemctl daemon-reload
systemctl enable --now schullinux-transfer-sync.timer
systemctl reload ssh
echo 'Jetzt nur den öffentlichen Management-Schlüssel in /srv/schullinux-transfer/.ssh/authorized_keys hinterlegen.'
