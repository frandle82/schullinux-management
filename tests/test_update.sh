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
[[ -f "$app/agent_server.py" && -f "$app/agent_update.py" && -f "$app/onboarding.py" && -f "$app/client/schullinux_school.py" && -f "$app/client/schullinux-setup-gui" && -f "$app/client/desktop/de.schullinux.setup.policy" && -f "$app/static/setup.html" && -f "$app/client/schullinux-updater" && -f "$app/client/schullinux-client-setup" && -f "$app/client/units/schullinux-agent.service" ]]
ls "$app"/deployment/trust/*.pub >/dev/null
target=$(cat VERSION)
[[ "$(cat "$app/VERSION")" == "$target" ]]
# Updatepfade: jede ältere Veröffentlichung (und dieselbe Version erneut) führt auf die Zielversion; Daten bleiben erhalten, Rückstufung wird verweigert.
run_update(){ SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh; }
for from in 0.11.0 0.12.0 "$target"; do
 printf '%s\n' "$from" > "$app/VERSION"; run_update >/dev/null
 [[ "$(cat "$app/VERSION")" == "$target" ]]
 python3 - "$data/db.sqlite" <<'PY'
import sqlite3,sys
c=sqlite3.connect(sys.argv[1]); assert c.execute("SELECT name FROM devices WHERE id=7").fetchone()[0]=='PC-7'; assert c.execute("SELECT username FROM users WHERE id=1").fetchone()[0]=='lehrer'
PY
done
printf '99.0.0\n' > "$app/VERSION"; printf 'neuere Anwendung\n' > "$app/app.py"
if run_update >/dev/null 2>&1; then echo 'Rückstufung wurde nicht verweigert'; exit 1; fi
[[ "$(cat "$app/app.py")" == 'neuere Anwendung' && "$(cat "$app/VERSION")" == '99.0.0' ]]
rm -rf "$app/client"
printf 'old application\n' > "$app/app.py"; printf 'old unit\n' > "$unit"; printf 'old launcher\n' > "$launcher"
if SCHULLINUX_TEST_MODE=1 SCHULLINUX_FORCE_FAIL_AFTER_COPY=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh; then exit 1; fi
[[ "$(cat "$app/app.py")" == 'old application' ]]
[[ "$(cat "$unit")" == 'old unit' ]]
[[ "$(cat "$launcher")" == 'old launcher' ]]
[[ ! -e "$app/client" ]]
# Ungültige installierte VERSION, Zehnerstellen (0.11.9 < 0.11.10) und ungültige Archivversion.
printf 'kaputt\n' > "$app/VERSION"; printf 'unverändert\n' > "$app/app.py"
if run_update >/dev/null 2>&1; then echo 'Ungültige VERSION nicht verweigert'; exit 1; fi
[[ "$(cat "$app/app.py")" == 'unverändert' ]]
printf '0.11.9\n' > "$app/VERSION"
stage=$(mktemp -d); tar --exclude=./.git --exclude=./graphify-out -cf - . | tar -xf - -C "$stage"; printf '0.11.10\n' > "$stage/VERSION"
(cd "$stage" && SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh >/dev/null 2>&1)
[[ "$(cat "$app/VERSION")" == '0.11.10' ]]
printf '1.0.0-rc1\n' > "$stage/VERSION"
if (cd "$stage" && SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh >/dev/null 2>&1); then echo 'Ungültige Archivversion nicht verweigert'; exit 1; fi
rm -rf "$stage"
echo 'Update- und Rollback-Test erfolgreich.'
