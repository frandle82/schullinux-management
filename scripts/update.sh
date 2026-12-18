#!/bin/bash
# In-Place-Update: keine Neuinstallation, keine Änderung an Nginx oder TLS.
set -Eeuo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
[[ $EUID == 0 || ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || { echo 'Als root ausführen'; exit 1; }
cd "$(dirname "$0")/.."
new_version=$(cat VERSION)
[[ "$new_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'Ungültige Version im Update-Archiv'; exit 1; }
[[ -f app.py && -f manage.py && -f agent_server.py && -f agent_update.py && -f onboarding.py && -f client/schullinux_school.py && -f client/schullinux-setup-helper && -f client/schullinux-setup-gui && -d client/desktop && -f static/setup.html && -f client/schullinux-updater && -f client/schullinux-client-setup && -d client/units && -d deployment/trust && -f deployment/server/transfer-key.sh && -f deployment/server/maintenance-key.sh && -f client/schullinux-agent && -f client/schullinux-helper && -f client/schullinux-session-agent && -f client/schullinux-unlock && -f client/install-agent-client.sh && -f static/index.html && -f static/style.css && -f static/app.js && -f static/preview.js && -f static/live.js && -f static/streams.js && -f static/control.js && -f client/install-transfer-client.sh && -f client/schullinux-transfer-sync && -f client/install-maintenance-client.sh && -f client/schullinux-maint && -f client/schullinux-maint-gate && -f client/schullinux-internet && -f systemd/schullinux.service && -f scripts/schullinux-update ]] || { echo 'Release unvollständig'; exit 1; }
APP_DIR=${SCHULLINUX_APP_DIR:-/opt/schullinux}
DATA_DIR=${SCHULLINUX_DATA_DIR:-/var/lib/schullinux}
UNIT_FILE=${SCHULLINUX_UNIT_FILE:-/etc/systemd/system/schullinux.service}
BACKUP_BASE=${SCHULLINUX_BACKUP_BASE:-/var/backups}
UPDATER_BIN=${SCHULLINUX_UPDATER_BIN:-/usr/local/sbin/schullinux-update}
[[ "$APP_DIR" == /opt/schullinux || ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || { echo 'Ungültiges Anwendungsverzeichnis'; exit 1; }
[[ "$DATA_DIR" == /var/lib/schullinux || ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || { echo 'Ungültiges Datenverzeichnis'; exit 1; }
[[ "$UPDATER_BIN" == /usr/local/sbin/schullinux-update || ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || { echo 'Ungültiger Updater-Pfad'; exit 1; }
[[ -f "$APP_DIR/app.py" && -f "$DATA_DIR/db.sqlite" ]] || { echo 'Bestehende 0.1-Installation fehlt'; exit 1; }
# Keine Rückstufung: Datenbank-Migrationen sind nicht umkehrbar. Eine unbekannte alte Version (sehr alte Installation) wird zugelassen.
if [[ -f "$APP_DIR/VERSION" ]]; then
 old_version=$(cat "$APP_DIR/VERSION")
 [[ "$old_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'Die installierte VERSION-Datei ist ungültig; bitte prüfen'; exit 1; }
 [[ "$(printf '%s\n%s\n' "$old_version" "$new_version" | sort -V | head -n1)" == "$old_version" ]] || { echo "Rückstufung von $old_version auf $new_version wird nicht unterstützt"; exit 1; }
else old_version=""; fi
python3 -m py_compile app.py manage.py agent_server.py agent_update.py onboarding.py client/schullinux_school.py
SCHULLINUX_APP_DIR="$APP_DIR" SCHULLINUX_DATA_DIR="$DATA_DIR" SCHULLINUX_DB="$DATA_DIR/db.sqlite" python3 manage.py check-compatibility
mkdir -p "$BACKUP_BASE"
backup=$(mktemp -d "$BACKUP_BASE/schullinux-XXXXXXXX")
chmod 700 "$backup"
restore() {
 trap - ERR
 echo "Update fehlgeschlagen; stelle Sicherung wieder her: $backup" >&2
 [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || systemctl stop schullinux || true
 # Entfernt auch Dateien, die erst durch den abgebrochenen Updateversuch entstanden sind.
 while IFS= read -r -d '' item; do [[ -e "$backup/code/${item##*/}" ]] || rm -rf -- "$item"; done < <(find "$APP_DIR" -mindepth 1 -maxdepth 1 -print0)
 while IFS= read -r -d '' item; do [[ -e "$backup/data/${item##*/}" ]] || rm -rf -- "$item"; done < <(find "$DATA_DIR" -mindepth 1 -maxdepth 1 -print0)
 cp -a "$backup/code/." "$APP_DIR/"
 cp -a "$backup/data/." "$DATA_DIR/"
 [[ -f "$backup/systemd/schullinux.service" ]] && cp -a "$backup/systemd/schullinux.service" "$UNIT_FILE"
 if [[ -f "$backup/launcher/schullinux-update" ]]; then cp -a "$backup/launcher/schullinux-update" "$UPDATER_BIN"; else rm -f -- "$UPDATER_BIN"; fi
 [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || { systemctl daemon-reload; systemctl start schullinux; }
 exit 1
}
[[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || systemctl stop schullinux
trap '[[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || systemctl start schullinux' ERR
cp -a "$APP_DIR" "$backup/code"
cp -a "$DATA_DIR" "$backup/data"
mkdir -p "$backup/systemd"
[[ -f "$UNIT_FILE" ]] && cp -a "$UNIT_FILE" "$backup/systemd/schullinux.service"
mkdir -p "$backup/launcher"
[[ -f "$UPDATER_BIN" ]] && cp -a "$UPDATER_BIN" "$backup/launcher/schullinux-update"
trap restore ERR
# Nur Anwendung und Service-Unit werden aktualisiert. Vorhandene Nginx-/TLS-Konfiguration bleibt unverändert.
install -d -m 755 "$APP_DIR/static"
install -m 644 app.py manage.py agent_server.py agent_update.py onboarding.py VERSION "$APP_DIR/"
cp -a static/. "$APP_DIR/static/"
install -d -m 755 "$APP_DIR/client"
install -m 755 client/install-transfer-client.sh "$APP_DIR/client/install-transfer-client.sh"
install -m 755 client/schullinux-transfer-sync "$APP_DIR/client/schullinux-transfer-sync"
for f in install-maintenance-client.sh schullinux-maint schullinux-maint-gate schullinux-internet install-agent-client.sh schullinux-agent schullinux-helper schullinux-session-agent schullinux-unlock schullinux-updater schullinux-client-setup schullinux-setup-helper schullinux-setup-gui; do install -m 755 "client/$f" "$APP_DIR/client/$f"; done
install -m 644 client/schullinux_school.py "$APP_DIR/client/schullinux_school.py"
install -d -m 755 "$APP_DIR/client/desktop"
install -m 644 client/desktop/* "$APP_DIR/client/desktop/"
# Agent-Verwaltung: Einheiten, Vertrauensschlüssel (öffentlich) und signierte Pakete. Vorhandene Pakete bleiben erhalten.
install -d -m 755 "$APP_DIR/client/units" "$APP_DIR/deployment/trust" "$APP_DIR/agent-packages"
install -m 644 client/units/* "$APP_DIR/client/units/"
install -m 644 deployment/trust/*.pub "$APP_DIR/deployment/trust/"
install -d -m 755 "$APP_DIR/deployment/server"
install -m 755 deployment/server/*.sh "$APP_DIR/deployment/server/"  # Einrichtungsskripte des Servers (z. B. transfer-key.sh) liegen danach unter /opt/schullinux
[[ ! -d agent-packages ]] || cp -a agent-packages/. "$APP_DIR/agent-packages/"
install -m 644 systemd/schullinux.service "$UNIT_FILE"
install -d -m 755 "$(dirname "$UPDATER_BIN")"
install -m 755 scripts/schullinux-update "$UPDATER_BIN"
[[ ${SCHULLINUX_FORCE_FAIL_AFTER_COPY:-0} != 1 ]] || false # Testhaken; "|| false" löst auch in Bash 3.2 (macOS) den ERR-Trap aus
if [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]]; then
 SCHULLINUX_DATA_DIR="$DATA_DIR" SCHULLINUX_DB="$DATA_DIR/db.sqlite" python3 "$APP_DIR/manage.py" migrate
else
 chown -R schullinux:schullinux "$DATA_DIR"
 runuser -u schullinux -- env SCHULLINUX_DATA_DIR="$DATA_DIR" SCHULLINUX_DB="$DATA_DIR/db.sqlite" python3 "$APP_DIR/manage.py" migrate
fi
if [[ ${SCHULLINUX_TEST_MODE:-0} != 1 ]]; then
 systemctl daemon-reload
 systemctl start schullinux
 ok=0
 for i in {1..20}; do
  if systemctl is-active --quiet schullinux && curl -fsS --max-time 2 http://127.0.0.1:8000/api/health | grep -Eq "\"version\": *\"${new_version//./\\.}\""; then ok=1; break; fi
  sleep 1
 done
 [[ $ok == 1 ]]
fi
trap - ERR
echo "Update ${old_version:-unbekannt} → $new_version erfolgreich. Sicherung: $backup"
