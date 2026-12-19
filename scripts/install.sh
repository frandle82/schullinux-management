#!/bin/bash
# Installation auf Debian 13; bestehende SQLite-Datenbank wird nie überschrieben.
# Dateiliste und Rechte der Anwendung teilt sich dieses Skript mit update.sh (scripts/lib-files.sh).
# SCHULLINUX_TEST_MODE=1 (nur für tests/test_install.sh): Pfade aus SCHULLINUX_*-Variablen, ohne root, apt, systemd, nginx und Netz.
set -Eeuo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
TEST=${SCHULLINUX_TEST_MODE:-0}
if [[ $TEST == 1 ]]; then
 APP_DIR=${SCHULLINUX_APP_DIR:?} DATA_DIR=${SCHULLINUX_DATA_DIR:?} ETC_DIR=${SCHULLINUX_ETC_DIR:?} UNIT_FILE=${SCHULLINUX_UNIT_FILE:?}
 NGINX_AVAILABLE=${SCHULLINUX_NGINX_AVAILABLE:?} NGINX_ENABLED=${SCHULLINUX_NGINX_ENABLED:?} UPDATER_BIN=${SCHULLINUX_UPDATER_BIN:?} TLS_BITS=2048
else
 [[ $EUID == 0 ]] || { echo 'Als root ausführen'; exit 1; }
 APP_DIR=/opt/schullinux DATA_DIR=/var/lib/schullinux ETC_DIR=/etc/schullinux UNIT_FILE=/etc/systemd/system/schullinux.service
 NGINX_AVAILABLE=/etc/nginx/sites-available/schullinux NGINX_ENABLED=/etc/nginx/sites-enabled/schullinux UPDATER_BIN=/usr/local/sbin/schullinux-update TLS_BITS=4096
fi
src=$(cd "$(dirname "$0")/.." && pwd)
[[ -f "$src/app.py" && -f "$src/VERSION" && -f "$src/scripts/lib-files.sh" ]] || { echo 'Release-Verzeichnis ungültig'; exit 1; }
cd "$src"
. scripts/lib-files.sh
sl_check_release || { echo 'Release unvollständig'; exit 1; }
[[ ! -e "$APP_DIR/app.py" && ! -e "$DATA_DIR/db.sqlite" ]] || { echo 'Bestehende Installation: Release-Updater verwenden'; exit 1; }
trap 'echo "Installation abgebrochen (Zeile $LINENO); es wurde nichts gelöscht. Nach Behebung der Ursache $APP_DIR/app.py entfernen (nur falls $DATA_DIR/db.sqlite fehlt) und erneut starten." >&2' ERR
if [[ $TEST != 1 ]]; then
 apt-get update
 apt-get install -y --no-install-recommends python3 python3-bcrypt nginx openssl curl git ca-certificates sqlite3 openssh-client
fi
# Erst prüfen, dann etwas am System ändern: ein Syntaxfehler darf keine halbe Installation hinterlassen.
sl_compile
# Verzeichnis: Modus, Eigentümer, Gruppe, Pfad (Eigentümer nur als root; im Testmodus läuft alles unter dem aktuellen Konto).
mkdir_owned() { if [[ $TEST == 1 ]]; then install -d -m "$1" "$4"; else install -d -o "$2" -g "$3" -m "$1" "$4"; fi; }
if [[ $TEST != 1 ]]; then
 id -u schullinux >/dev/null 2>&1 || useradd --system --home /var/lib/schullinux --shell /usr/sbin/nologin schullinux
 getent group veyon-lehrer >/dev/null || groupadd --system veyon-lehrer
 usermod -aG veyon-lehrer schullinux
fi
mkdir_owned 755 root root "$APP_DIR"
mkdir_owned 750 schullinux schullinux "$DATA_DIR"
mkdir_owned 750 root schullinux "$ETC_DIR"
# Upload in Stücken und Bibliothek (0.17.0): uploads/.sessions und library, Modus 0700, Eigentümer des Dienstes (Verknüpfungen werden abgelehnt).
if [[ $TEST == 1 ]]; then sl_prepare_data_dirs "$DATA_DIR"; else sl_prepare_data_dirs "$DATA_DIR" schullinux; fi
sl_install_release . "$APP_DIR"
[[ $TEST == 1 ]] || chown -R root:root "$APP_DIR"
[[ -f "$ETC_DIR/veyon.json" ]] || cat > "$ETC_DIR/veyon.json" <<'EOF'
{"api_url":"http://127.0.0.1:11080/api/v1","key_name":"users","key_file":"/etc/veyon/keys/private/users/key"}
EOF
[[ $TEST == 1 ]] || chown root:schullinux "$ETC_DIR/veyon.json"
chmod 640 "$ETC_DIR/veyon.json"
# Vorhandene TLS-Dateien bleiben unangetastet; nur ein neues Paar bekommt die Rechte (Schlüssel 0600, Zertifikat lesbar für den Dienst).
if [[ ! -e "$ETC_DIR/tls.crt" && ! -e "$ETC_DIR/tls.key" ]]; then
 (umask 077; openssl req -x509 -newkey "rsa:$TLS_BITS" -sha256 -nodes -days 365 -subj '/CN=schullinux-management' -keyout "$ETC_DIR/tls.key" -out "$ETC_DIR/tls.crt")
 chmod 600 "$ETC_DIR/tls.key"
 chmod 644 "$ETC_DIR/tls.crt"
fi
[[ -s "$ETC_DIR/tls.crt" && -s "$ETC_DIR/tls.key" ]] || { echo 'TLS-Paar unvollständig'; exit 1; }
sl_install_system . "$UNIT_FILE" "$UPDATER_BIN"
install -d -m 755 "$(dirname "$NGINX_AVAILABLE")" "$(dirname "$NGINX_ENABLED")"
install -m 644 nginx/schullinux.conf "$NGINX_AVAILABLE"
if [[ $TEST != 1 ]]; then
 if [[ -f /root/.ssh/schullinux_github && ! -d /opt/schullinux-repository/.git ]]; then
  GIT_SSH_COMMAND='ssh -i /root/.ssh/schullinux_github -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes' git clone git@github.com:frandle82/schullinux-management.git /opt/schullinux-repository
 elif [[ ! -f /root/.ssh/schullinux_github ]]; then
  echo 'Hinweis: Der Deploy-Key /root/.ssh/schullinux_github fehlt; schullinux-update ist erst nach dessen Bereitstellung nutzbar.' >&2
 fi
fi
ln -sfn "$NGINX_AVAILABLE" "$NGINX_ENABLED"
if [[ $TEST != 1 ]]; then
 nginx -t
 systemctl daemon-reload
 systemctl enable --now schullinux nginx
 curl --retry 10 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:8000/api/health
fi
# Neuinstallation ohne Veyon-Altbestand: Betriebsart agent-only (kein Veyon-Zugriff). Bestehende Installationen behalten ihre Betriebsart.
# Als Dienstbenutzer, damit db.sqlite, db.sqlite-wal und db.sqlite-shm nicht root gehören (der Dienst schreibt sie unter ReadWritePaths=/var/lib/schullinux).
if [[ $TEST == 1 ]]; then
 SCHULLINUX_DATA_DIR="$DATA_DIR" SCHULLINUX_DB="$DATA_DIR/db.sqlite" python3 "$APP_DIR/manage.py" set-control-mode agent-only --only-if-unset
else
 runuser -u schullinux -- env SCHULLINUX_DATA_DIR=/var/lib/schullinux SCHULLINUX_DB=/var/lib/schullinux/db.sqlite python3 /opt/schullinux/manage.py set-control-mode agent-only --only-if-unset
fi
trap - ERR
echo 'Installation abgeschlossen. Danach runuser -u schullinux -- python3 /opt/schullinux/manage.py create-admin ADMIN ausführen.'
