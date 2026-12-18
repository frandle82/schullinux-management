#!/bin/bash
# In-Place-Update: keine Neuinstallation, keine Änderung an TLS. Nginx wird nur um die Zeile X-Real-IP ergänzt (deployment/server/nginx-real-ip.sh: Sicherung, nginx -t, Rollback).
set -Eeuo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
[[ $EUID == 0 || ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || { echo 'Als root ausführen'; exit 1; }
cd "$(dirname "$0")/.."
[[ -f scripts/lib-files.sh ]] || { echo 'Release unvollständig: scripts/lib-files.sh fehlt'; exit 1; }
. scripts/lib-files.sh  # gemeinsame Dateiliste mit install.sh; läuft aus dem Release-Checkout des Launchers
new_version=$(cat VERSION)
[[ "$new_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'Ungültige Version im Update-Archiv'; exit 1; }
sl_check_release || { echo 'Release unvollständig'; exit 1; }  # Dateiliste: scripts/lib-files.sh (u. a. client/schullinux-transfer-sync, schullinux-unlock)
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
sl_compile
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
# Anwendung und Service-Unit werden aktualisiert. Vorhandene Nginx-/TLS-Konfiguration bleibt unverändert (Ausnahme: die Zeile X-Real-IP, siehe unten).
# Welche Dateien installiert werden, steht in scripts/lib-files.sh (Client-Installer wie schullinux-unlock, Einheiten, Vertrauensschlüssel, Server-Skripte, Pakete).
sl_install_release . "$APP_DIR"
sl_install_system . "$UNIT_FILE" "$UPDATER_BIN"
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
# Nginx-Ergänzung (0.15.1) erst nach erfolgreichem Start: ein Fehler dort macht das Update nicht rückgängig; das Skript spielt seine eigene Sicherung zurück.
if [[ ${SCHULLINUX_TEST_MODE:-0} != 1 ]]; then
 bash "$APP_DIR/deployment/server/nginx-real-ip.sh" || echo "Hinweis: Die Nginx-Ergänzung X-Real-IP wurde nicht übernommen (die Registrierungsbegrenzung je Adresse fehlt dann; es gilt nur die gemeinsame Obergrenze). Manuell: sudo bash $APP_DIR/deployment/server/nginx-real-ip.sh" >&2
fi
trap - ERR
echo "Update ${old_version:-unbekannt} → $new_version erfolgreich. Sicherung: $backup"
