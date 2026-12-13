#!/bin/bash
systemctl status schullinux nginx veyon --no-pager || true
ss -ltnp | grep -E ':8000|:8443|:11080' || true
curl -fsS --max-time 10 http://127.0.0.1:8000/api/health || true
sqlite3 /var/lib/schullinux/db.sqlite 'PRAGMA integrity_check;'
sqlite3 -header -column /var/lib/schullinux/db.sqlite 'SELECT id,username,role FROM users;'
sqlite3 /var/lib/schullinux/db.sqlite '.schema devices'
runuser -u schullinux -- test -r /etc/veyon/keys/private/users/key && echo 'Veyon-Schlüssel lesbar'
