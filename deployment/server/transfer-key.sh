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
if [[ -e /etc/schullinux/transfer.json ]]; then
 echo 'Bestehende transfer.json beibehalten.'
 runuser -u schullinux -- python3 -I - <<'PY' || echo 'WARNUNG: /etc/schullinux/transfer.json prüfen, sonst scheitert das Einsammeln am Prüfungsende.' >&2
import json,os,sys
cfg=json.load(open('/etc/schullinux/transfer.json'))
bad=[k for k in ('identity_file','known_hosts') if not (os.path.isfile(str(cfg.get(k,''))) and os.access(str(cfg.get(k,'')),os.R_OK))]
if bad:sys.exit('Für den Dienstnutzer fehlend oder nicht lesbar: '+', '.join(bad))
PY
 exit 0
fi
install -m 640 -o root -g schullinux /dev/null /etc/schullinux/transfer.json
printf '{"identity_file":"%s/id_ed25519","known_hosts":"%s/known_hosts","user":"slmc-transfer","connect_timeout":10}\n' "$d" "$d" > /etc/schullinux/transfer.json
echo "Öffentlicher Schlüssel: $d/id_ed25519.pub"
echo 'Hostschlüssel jedes Clients separat verifizieren und in known_hosts eintragen.'
