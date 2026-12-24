#!/bin/bash
# In-Place-Update: keine Neuinstallation, keine Änderung an TLS. Nginx wird nur ergänzt: Zeile X-Real-IP (deployment/server/nginx-real-ip.sh) und Route /api/uploads für den Upload in Stücken
# (deployment/server/nginx-uploads.sh); beide mit Sicherung, nginx -t und Rollback. Datenbankmigrationen sind additiv (IF NOT EXISTS) und idempotent; vor dem Update entstehen Dateikopie und SQLite-Sicherung.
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
ETC_DIR=${SCHULLINUX_ETC_DIR:-/etc/schullinux}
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
# Sicherungen enthalten eine Vollkopie aller Daten (C17-053): Es bleiben nur die neuesten erhalten, und kopiert wird nur, wenn danach genug Platz für den Betrieb bleibt.
BACKUP_KEEP=${SCHULLINUX_BACKUP_KEEP:-2}
[[ "$BACKUP_KEEP" =~ ^[1-9][0-9]*$ ]] || { echo 'SCHULLINUX_BACKUP_KEEP muss eine Zahl ab 1 sein'; exit 1; }
[[ ${SCHULLINUX_BACKUP_RESERVE_MB:-0} =~ ^[0-9]+$ ]] || { echo 'SCHULLINUX_BACKUP_RESERVE_MB muss eine Zahl sein'; exit 1; }
# Von diesem Skript angelegte Sicherungen: schullinux- und genau acht Zeichen, mit code/ und data/. Andere Ordner (z. B. von Hand angelegte) bleiben unberührt.
list_backups() { # neueste zuerst
 local d found=()
 for d in "$BACKUP_BASE"/schullinux-????????; do
  [[ "${d##*/}" =~ ^schullinux-[A-Za-z0-9]{8}$ && -d "$d" && ! -L "$d" && -d "$d/code" && -d "$d/data" ]] && found+=("$d")
 done
 [[ ${#found[@]} == 0 ]] || ls -1td -- "${found[@]}"
}
# Platzprüfung vor dem Anhalten des Dienstes: Liegen Sicherung und Daten auf demselben Dateisystem, muss die Mindestreserve der Anwendung (10 %, mindestens 2 GiB) frei bleiben.
need_kb=$({ du -sk "$APP_DIR" "$DATA_DIR" "$DATA_DIR/db.sqlite" 2>/dev/null || true; } | awk '{s+=$1} END {print s+0}')
read -r total_kb free_kb mount_point < <(df -Pk "$BACKUP_BASE" | awk 'NR==2 {print $2, $4, $6}')
reserve_kb=0
if [[ "$mount_point" == "$(df -Pk "$DATA_DIR" | awk 'NR==2 {print $6}')" ]]; then
 if [[ -n ${SCHULLINUX_BACKUP_RESERVE_MB:-} ]]; then reserve_kb=$((SCHULLINUX_BACKUP_RESERVE_MB*1024))
 else reserve_kb=$((total_kb/10)); [[ $reserve_kb -ge 2097152 ]] || reserve_kb=2097152; fi
fi
if ((free_kb < need_kb + reserve_kb)); then
 echo "Zu wenig Speicherplatz für die Sicherung in $BACKUP_BASE: $((free_kb/1024)) MB frei, $(((need_kb+reserve_kb)/1024)) MB nötig (Sicherung $((need_kb/1024)) MB, Reserve $((reserve_kb/1024)) MB). Es wurde nichts geändert." >&2
 echo 'Vorhandene Sicherungen (neueste zuerst); nicht mehr benötigte nach Prüfung von Hand entfernen:' >&2
 while IFS= read -r old; do [[ -z "$old" ]] || du -sh "$old" >&2; done < <(list_backups)
 exit 1
fi
backup=$(mktemp -d "$BACKUP_BASE/schullinux-XXXXXXXX")
chmod 700 "$backup"
restore() {
 trap - ERR
 echo "Update fehlgeschlagen; stelle Sicherung wieder her: $backup" >&2
 [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || systemctl stop schullinux || true
 # Entfernt auch Dateien, die erst durch den abgebrochenen Updateversuch entstanden sind.
 while IFS= read -r -d '' item; do [[ -e "$backup/code/${item##*/}" ]] || rm -rf -- "$item"; done < <(find "$APP_DIR" -mindepth 1 -maxdepth 1 -print0)
 # Erst im abgebrochenen Versuch entstandene Verzeichnisse für Uploads und Bibliothek werden nur entfernt, wenn sie leer sind (keine stillen Löschungen von Nutzerdateien).
 [[ -e "$backup/data/uploads/.sessions" ]] || rmdir -- "$DATA_DIR/uploads/.sessions" 2>/dev/null || true
 while IFS= read -r -d '' item; do
  [[ -e "$backup/data/${item##*/}" ]] && continue
  if [[ ${item##*/} == library || ${item##*/} == uploads ]]; then rmdir -- "$item" 2>/dev/null || echo "Hinweis: $item enthält Dateien und bleibt erhalten." >&2; else rm -rf -- "$item"; fi
 done < <(find "$DATA_DIR" -mindepth 1 -maxdepth 1 -print0)
 cp -a "$backup/code/." "$APP_DIR/"
 cp -a "$backup/data/." "$DATA_DIR/"
 [[ -f "$backup/systemd/schullinux.service" ]] && cp -a "$backup/systemd/schullinux.service" "$UNIT_FILE"
 if [[ -f "$backup/launcher/schullinux-update" ]]; then cp -a "$backup/launcher/schullinux-update" "$UPDATER_BIN"; else rm -f -- "$UPDATER_BIN"; fi
 [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || { systemctl daemon-reload; systemctl start schullinux; }
 exit 1
}
[[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || systemctl stop schullinux
# Scheitert schon das Kopieren, wird die unvollständige Sicherung entfernt (sie würde sonst den Platz belegen) und der Dienst wieder gestartet.
trap 'rm -rf -- "$backup"; [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]] || systemctl start schullinux' ERR
cp -a "$APP_DIR" "$backup/code"
cp -a "$DATA_DIR" "$backup/data"
sl_backup_db "$DATA_DIR/db.sqlite" "$backup/db.sqlite.snapshot"  # konsistenter Stand der Datenbank (Backup-Schnittstelle), unabhängig von WAL-Dateien
mkdir -p "$backup/systemd"
[[ -f "$UNIT_FILE" ]] && cp -a "$UNIT_FILE" "$backup/systemd/schullinux.service"
mkdir -p "$backup/launcher"
[[ -f "$UPDATER_BIN" ]] && cp -a "$UPDATER_BIN" "$backup/launcher/schullinux-update"
trap restore ERR
# Anwendung und Service-Unit werden aktualisiert. Vorhandene Nginx-/TLS-Konfiguration bleibt unverändert (Ausnahme: die Zeile X-Real-IP, siehe unten).
# Welche Dateien installiert werden, steht in scripts/lib-files.sh (Client-Installer wie schullinux-unlock, Einheiten, Vertrauensschlüssel, Server-Skripte, Pakete).
sl_install_release . "$APP_DIR"
sl_install_system . "$UNIT_FILE" "$UPDATER_BIN"
# Altdatei entfernen, die frühere Versionen ausgeliefert haben und dieses Release nicht mehr enthält (bei Fehlern stellt restore sie wieder her).
[[ -e static/presentation.js ]] || rm -f -- "$APP_DIR/static/presentation.js"
[[ ${SCHULLINUX_FORCE_FAIL_AFTER_COPY:-0} != 1 ]] || false # Testhaken; "|| false" löst auch in Bash 3.2 (macOS) den ERR-Trap aus
# Upload in Stücken und Bibliothek (0.17.0): uploads/.sessions und library (0700, Dienstbenutzer); eine Verknüpfung im Datenverzeichnis bricht das Update ab (Rückbau).
if [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]]; then sl_prepare_data_dirs "$DATA_DIR"
else chown -R schullinux:schullinux "$DATA_DIR"; sl_prepare_data_dirs "$DATA_DIR" schullinux; fi
if [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]]; then
 SCHULLINUX_DATA_DIR="$DATA_DIR" SCHULLINUX_DB="$DATA_DIR/db.sqlite" python3 "$APP_DIR/manage.py" migrate
else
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
# Nginx-Ergänzungen (X-Real-IP seit 0.15.1, Route /api/uploads seit 0.17.0) erst nach erfolgreichem Start: ein Fehler dort macht das Update nicht rückgängig;
# das jeweilige Skript spielt seine eigene Sicherung zurück. Im Testmodus nur mit gesetztem SCHULLINUX_NGINX_CONF (sonst würde der Produktivpfad angefasst).
nginx_step() { # Skript, Meldung bei Fehler
 bash "$APP_DIR/deployment/server/$1" || echo "Hinweis: $2 Manuell: sudo bash $APP_DIR/deployment/server/$1" >&2
}
if [[ ${SCHULLINUX_TEST_MODE:-0} != 1 || -n ${SCHULLINUX_NGINX_CONF:-} ]]; then
 nginx_step nginx-real-ip.sh "Die Nginx-Ergänzung X-Real-IP wurde nicht übernommen (die Registrierungsbegrenzung je Adresse fehlt dann; es gilt nur die gemeinsame Obergrenze)."
 nginx_step nginx-uploads.sh "Die Nginx-Route /api/uploads wurde nicht übernommen (die Konfiguration blieb unverändert oder wurde aus der Sicherung zurückgespielt); der Upload in Stücken ist bis dahin nicht erreichbar, alle übrigen Funktionen laufen weiter."
fi
trap - ERR
# Erst nach erfolgreichem Update: ältere Sicherungen dieses Skripts entfernen. Die neue zählt mit und wird nie gelöscht; jede Löschung wird genannt.
kept=1
while IFS= read -r old; do
 [[ -n "$old" && "$old" != "$backup" ]] || continue
 if ((kept < BACKUP_KEEP)); then kept=$((kept+1)); continue; fi
 if rm -rf -- "$old"; then echo "Alte Sicherung entfernt: $old"; else echo "Hinweis: Alte Sicherung konnte nicht entfernt werden: $old" >&2; fi
done < <(list_backups)
echo "Update ${old_version:-unbekannt} → $new_version erfolgreich. Sicherung: $backup"
if ! (cd "$APP_DIR" && SCHULLINUX_AGENT_CONFIG="$ETC_DIR/agent.json" python3 -B -c 'import sys,agent_server; sys.exit(0 if agent_server.config() else 1)') >/dev/null 2>&1; then
 echo "WARNUNG: $ETC_DIR/agent.json fehlt, ist ungültig oder nicht aktiviert. Ohne diese Datei ist KEINE Gerätesteuerung möglich (Status, Bildschirm, Sperren, Nachrichten, Prüfungen). Einrichten nach deployment/README.md, Abschnitt \"SchulLinux-Agent\", danach: systemctl restart schullinux" >&2
fi
