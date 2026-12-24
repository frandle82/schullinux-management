#!/bin/bash
set -Eeuo pipefail
[[ $EUID == 0 ]]
umask 077
dest=/var/backups/schullinux-manual-$(date +%Y%m%d-%H%M%S)
mkdir "$dest"
systemctl stop schullinux
trap 'systemctl start schullinux' EXIT
sqlite3 /var/lib/schullinux/db.sqlite ".backup $dest/db.sqlite"
sqlite3 "$dest/db.sqlite" 'PRAGMA integrity_check;' | grep -x ok
extra=()
[[ -d /etc/veyon ]] && extra=(/etc/veyon)  # Altbestand früherer Installationen: mitsichern, nie verändern
tar -czf "$dest/system.tar.gz" /opt/schullinux /var/lib/schullinux /etc/schullinux /etc/nginx /etc/systemd/system/schullinux.service ${extra[@]+"${extra[@]}"}
echo "$dest"
