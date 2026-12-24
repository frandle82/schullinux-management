#!/bin/bash
systemctl status schullinux nginx --no-pager || true
ss -ltnp | grep -E ':8000|:8443|:8444' || true
curl -fsS --max-time 10 http://127.0.0.1:8000/api/health || true
sqlite3 /var/lib/schullinux/db.sqlite 'PRAGMA integrity_check;'
sqlite3 -header -column /var/lib/schullinux/db.sqlite 'SELECT id,username,role FROM users;'
sqlite3 /var/lib/schullinux/db.sqlite '.schema devices'
[[ -f /etc/schullinux/agent.json ]] || echo 'agent.json fehlt: keine Gerätesteuerung'
