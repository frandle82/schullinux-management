#!/bin/bash
set -Eeuo pipefail
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
app="$root/opt/schullinux"; data="$root/var/lib/schullinux"; unit="$root/etc/systemd/system/schullinux.service"; launcher="$root/usr/local/sbin/schullinux-update"; backup="$root/backups"
mkdir -p "$app/static" "$data" "$(dirname "$unit")" "$(dirname "$launcher")"
printf 'old application\n' > "$app/app.py"; printf 'old unit\n' > "$unit"; printf 'old launcher\n' > "$launcher"; printf 'nginx und tls bleiben extern\n' > "$root/nginx.conf"
python3 - "$data/db.sqlite" <<'PY'
import sqlite3,sys
c=sqlite3.connect(sys.argv[1]); c.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT,password TEXT); CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT,host TEXT,room TEXT); INSERT INTO users VALUES(1,'lehrer','hash'); INSERT INTO devices VALUES(7,'PC-7','10.1.1.195','Raum 1');"); c.commit()
PY
SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh
python3 - "$data/db.sqlite" <<'PY'
import sqlite3,sys
c=sqlite3.connect(sys.argv[1]); assert c.execute("SELECT name FROM devices WHERE id=7").fetchone()[0]=='PC-7'; assert c.execute("SELECT name FROM rooms WHERE name='Raum 1'").fetchone(); assert c.execute("SELECT role FROM users WHERE id=1").fetchone()[0]=='lehrkraft'; assert c.execute("SELECT version FROM schema_migrations WHERE version='0.3.0'").fetchone()
PY
[[ "$(cat "$root/nginx.conf")" == 'nginx und tls bleiben extern' ]]
grep -q -- '-rc\\.' "$launcher"
for f in install-transfer-client.sh schullinux-transfer-sync install-maintenance-client.sh schullinux-maint schullinux-maint-gate schullinux-internet install-agent-client.sh schullinux-agent schullinux-helper; do [[ -x "$app/client/$f" ]]; done
[[ -f "$app/agent_server.py" ]]
[[ "$(cat "$app/VERSION")" == '0.11.0' ]]
rm -rf "$app/client"
printf 'old application\n' > "$app/app.py"; printf 'old unit\n' > "$unit"; printf 'old launcher\n' > "$launcher"
if SCHULLINUX_TEST_MODE=1 SCHULLINUX_FORCE_FAIL_AFTER_COPY=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh; then exit 1; fi
[[ "$(cat "$app/app.py")" == 'old application' ]]
[[ "$(cat "$unit")" == 'old unit' ]]
[[ "$(cat "$launcher")" == 'old launcher' ]]
[[ ! -e "$app/client" ]]
echo 'Update- und Rollback-Test erfolgreich.'
