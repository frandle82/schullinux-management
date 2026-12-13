#!/bin/bash
# Installation auf Debian 13; bestehende SQLite-Datenbank wird nie überschrieben.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausführen'; exit 1; }
src=$(cd "$(dirname "$0")/.." && pwd)
[[ -f "$src/app.py" && -f "$src/VERSION" ]] || { echo 'Release-Verzeichnis ungültig'; exit 1; }
apt-get update
apt-get install -y --no-install-recommends python3 nginx openssl curl git ca-certificates
id -u schullinux >/dev/null 2>&1 || useradd --system --home /var/lib/schullinux --shell /usr/sbin/nologin schullinux
install -d -o schullinux -g schullinux -m 750 /opt/schullinux /var/lib/schullinux /etc/schullinux /etc/schullinux/tls
install -m 644 "$src/app.py" "$src/manage.py" "$src/VERSION" /opt/schullinux/
rm -rf /opt/schullinux/static
cp -a "$src/static" /opt/schullinux/
chown -R schullinux:schullinux /opt/schullinux /var/lib/schullinux
[[ -f /etc/schullinux/veyon.json ]] || cat > /etc/schullinux/veyon.json <<'EOF'
{"scheme":"https","port":11080,"key_name":"default","key_file":"/etc/veyon/keys/private/default/key","verify_tls":true}
EOF
chmod 600 /etc/schullinux/veyon.json
if [[ ! -s /etc/schullinux/tls/fullchain.pem || ! -s /etc/schullinux/tls/privkey.pem ]]; then
 openssl req -x509 -newkey rsa:4096 -sha256 -nodes -days 365 -subj '/CN=schullinux-management' -keyout /etc/schullinux/tls/privkey.pem -out /etc/schullinux/tls/fullchain.pem
 chmod 600 /etc/schullinux/tls/privkey.pem
fi
install -m 644 "$src/systemd/schullinux.service" /etc/systemd/system/schullinux.service
install -m 644 "$src/nginx/schullinux.conf" /etc/nginx/sites-available/schullinux
install -m 755 "$src/scripts/schullinux-update" /usr/local/sbin/schullinux-update
if [[ -f /root/.ssh/schullinux_github && ! -d /opt/schullinux-repository/.git ]]; then
 GIT_SSH_COMMAND='ssh -i /root/.ssh/schullinux_github -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes' git clone git@github.com:frandle82/schullinux-management.git /opt/schullinux-repository
elif [[ ! -f /root/.ssh/schullinux_github ]]; then
 echo 'Hinweis: Der Deploy-Key /root/.ssh/schullinux_github fehlt; schullinux-update ist erst nach dessen Bereitstellung nutzbar.' >&2
fi
ln -sfn /etc/nginx/sites-available/schullinux /etc/nginx/sites-enabled/schullinux
rm -f /etc/nginx/sites-enabled/default
systemctl daemon-reload
systemctl enable --now schullinux nginx
curl -fsS http://127.0.0.1:8000/api/health
echo 'Installation abgeschlossen. Danach /opt/schullinux/manage.py create-admin ADMIN ausführen.'
