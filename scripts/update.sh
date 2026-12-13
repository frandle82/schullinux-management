#!/bin/bash
set -Eeuo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
[[ $EUID == 0 ]] || { echo 'Als root ausführen'; exit 1; }
cd "$(dirname "$0")/.."
[[ -f app.py && -f manage.py && -f static/index.html && -f VERSION && -f systemd/schullinux.service && -f nginx/schullinux.conf ]] || { echo 'Release unvollständig'; exit 1; }
[[ -f /opt/schullinux/app.py && -f /var/lib/schullinux/db.sqlite ]] || { echo 'Bestehende Installation fehlt'; exit 1; }
exec 9>/run/lock/schullinux-update.lock
flock -n 9
python3 -m py_compile app.py manage.py
backup=$(mktemp -d /var/backups/schullinux-XXXXXXXX)
chmod 700 "$backup"
systemctl stop schullinux
if ! cp -a /opt/schullinux "$backup/code" || ! cp -a /var/lib/schullinux "$backup/data"; then
 systemctl start schullinux
 exit 1
fi
rollback() {
 trap - ERR
 echo "Update fehlgeschlagen; stelle Sicherung wieder her: $backup"
 systemctl stop schullinux || true
 cp -a "$backup/code/." /opt/schullinux/
 cp -a "$backup/data/." /var/lib/schullinux/
 systemctl start schullinux
 exit 1
}
trap rollback ERR
install -m 644 app.py manage.py VERSION /opt/schullinux/
cp -r static/. /opt/schullinux/static/
install -m 644 systemd/schullinux.service /etc/systemd/system/schullinux.service
install -m 644 nginx/schullinux.conf /etc/nginx/sites-available/schullinux
ln -sfn /etc/nginx/sites-available/schullinux /etc/nginx/sites-enabled/schullinux
systemctl daemon-reload
nginx -t
systemctl start schullinux
ok=0
for i in {1..20}; do
 if systemctl is-active --quiet schullinux && curl -fsS --max-time 2 http://127.0.0.1:8000/api/health >/dev/null; then ok=1; break; fi
 sleep 1
done
[[ $ok == 1 ]]
systemctl reload nginx
trap - ERR
echo "Update erfolgreich. Sicherung: $backup"
