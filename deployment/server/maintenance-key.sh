#!/bin/bash
# Erzeugt einen eigenen SSH-Schluessel fuer die zentrale Wartung (getrennt vom SFTP-Transferschluessel)
# und legt /etc/schullinux/maintenance.json an. Bestehende Konfiguration bleibt erhalten.
set -Eeuo pipefail
[[ $EUID == 0 ]]
d=/var/lib/schullinux/ssh
install -d -m 700 -o schullinux -g schullinux "$d"
if [[ ! -e "$d/id_maint_ed25519" ]]; then
 runuser -u schullinux -- ssh-keygen -q -t ed25519 -N '' -C schullinux-maint -f "$d/id_maint_ed25519"
fi
runuser -u schullinux -- touch "$d/known_hosts"
chmod 600 "$d/known_hosts"
[[ ! -e /etc/schullinux/maintenance.json ]] || { echo 'Bestehende maintenance.json beibehalten; Pfade pruefen'; exit 0; }
install -m 640 -o root -g schullinux /dev/null /etc/schullinux/maintenance.json
printf '{"identity_file":"%s/id_maint_ed25519","known_hosts":"%s/known_hosts","user":"slmc-maint","connect_timeout":10}\n' "$d" "$d" > /etc/schullinux/maintenance.json
echo "Oeffentlicher Schluessel: $d/id_maint_ed25519.pub"
echo 'Nur die .pub-Datei auf die Clients uebertragen (client/install-maintenance-client.sh).'
echo 'Hostschluessel jedes Clients separat verifizieren und in known_hosts eintragen.'
