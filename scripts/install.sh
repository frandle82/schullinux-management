#!/bin/bash
# Installation auf Debian 13; bestehende SQLite-Datenbank wird nie überschrieben.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausführen'; exit 1; }
src=$(cd "$(dirname "$0")/.." && pwd)
[[ -f "$src/app.py" && -f "$src/VERSION" ]] || { echo 'Release-Verzeichnis ungültig'; exit 1; }
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
[[ ! -e /opt/schullinux/app.py && ! -e /var/lib/schullinux/db.sqlite ]] || { echo 'Bestehende Installation: Release-Updater verwenden'; exit 1; }
apt-get update
apt-get install -y --no-install-recommends python3 python3-bcrypt nginx openssl curl git ca-certificates sqlite3 openssh-client
id -u schullinux >/dev/null 2>&1 || useradd --system --home /var/lib/schullinux --shell /usr/sbin/nologin schullinux
install -d -o root -g root -m 755 /opt/schullinux
install -d -o schullinux -g schullinux -m 750 /var/lib/schullinux
install -d -o root -g schullinux -m 750 /etc/schullinux
getent group veyon-lehrer >/dev/null || groupadd --system veyon-lehrer
usermod -aG veyon-lehrer schullinux
install -m 644 "$src/app.py" "$src/manage.py" "$src/agent_server.py" "$src/agent_update.py" "$src/VERSION" /opt/schullinux/
rm -rf /opt/schullinux/static
cp -a "$src/static" /opt/schullinux/
install -d -m 755 /opt/schullinux/deployment/trust /opt/schullinux/agent-packages
install -m 644 "$src"/deployment/trust/*.pub /opt/schullinux/deployment/trust/
install -d -m 755 /opt/schullinux/deployment/server
install -m 755 "$src"/deployment/server/*.sh /opt/schullinux/deployment/server/
[[ ! -d "$src/agent-packages" ]] || cp -a "$src/agent-packages/." /opt/schullinux/agent-packages/
chown -R root:root /opt/schullinux
[[ -f /etc/schullinux/veyon.json ]] || cat > /etc/schullinux/veyon.json <<'EOF'
{"api_url":"http://127.0.0.1:11080/api/v1","key_name":"users","key_file":"/etc/veyon/keys/private/users/key"}
EOF
chown root:schullinux /etc/schullinux/veyon.json
chmod 640 /etc/schullinux/veyon.json
if [[ ! -e /etc/schullinux/tls.crt && ! -e /etc/schullinux/tls.key ]]; then
 openssl req -x509 -newkey rsa:4096 -sha256 -nodes -days 365 -subj '/CN=schullinux-management' -keyout /etc/schullinux/tls.key -out /etc/schullinux/tls.crt
 chmod 600 /etc/schullinux/tls.key
fi
[[ -s /etc/schullinux/tls.crt && -s /etc/schullinux/tls.key ]] || { echo 'TLS-Paar unvollständig'; exit 1; }
install -m 644 "$src/systemd/schullinux.service" /etc/systemd/system/schullinux.service
install -m 644 "$src/nginx/schullinux.conf" /etc/nginx/sites-available/schullinux
install -m 755 "$src/scripts/schullinux-update" /usr/local/sbin/schullinux-update
if [[ -f /root/.ssh/schullinux_github && ! -d /opt/schullinux-repository/.git ]]; then
 GIT_SSH_COMMAND='ssh -i /root/.ssh/schullinux_github -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes' git clone git@github.com:frandle82/schullinux-management.git /opt/schullinux-repository
elif [[ ! -f /root/.ssh/schullinux_github ]]; then
 echo 'Hinweis: Der Deploy-Key /root/.ssh/schullinux_github fehlt; schullinux-update ist erst nach dessen Bereitstellung nutzbar.' >&2
fi
ln -sfn /etc/nginx/sites-available/schullinux /etc/nginx/sites-enabled/schullinux
nginx -t
systemctl daemon-reload
systemctl enable --now schullinux nginx
curl --retry 10 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:8000/api/health
# Neuinstallation ohne Veyon-Altbestand: Betriebsart agent-only (kein Veyon-Zugriff). Bestehende Installationen behalten ihre Betriebsart.
runuser -u schullinux -- env SCHULLINUX_DATA_DIR=/var/lib/schullinux SCHULLINUX_DB=/var/lib/schullinux/db.sqlite python3 /opt/schullinux/manage.py set-control-mode agent-only --only-if-unset
echo 'Installation abgeschlossen. Danach runuser -u schullinux -- python3 /opt/schullinux/manage.py create-admin ADMIN ausführen.'
