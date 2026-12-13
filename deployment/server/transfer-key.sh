#!/bin/bash
set -Eeuo pipefail
[[ $EUID == 0 ]]
d=/var/lib/schullinux/ssh
install -d -m 700 -o schullinux -g schullinux "$d"
if [[ ! -e "$d/id_ed25519" ]]; then
 runuser -u schullinux -- ssh-keygen -q -t ed25519 -N '' -f "$d/id_ed25519"
fi
runuser -u schullinux -- touch "$d/known_hosts"
chmod 600 "$d/known_hosts"
[[ ! -e /etc/schullinux/transfer.json ]] || { echo 'Bestehende transfer.json beibehalten; Pfade prüfen'; exit 0; }
install -m 640 -o root -g schullinux /dev/null /etc/schullinux/transfer.json
printf '{"identity_file":"%s/id_ed25519","known_hosts":"%s/known_hosts","user":"slmc-transfer","connect_timeout":10}\n' "$d" "$d" > /etc/schullinux/transfer.json
echo "Öffentlicher Schlüssel: $d/id_ed25519.pub"
echo 'Hostschlüssel jedes Clients separat verifizieren und in known_hosts eintragen.'
