#!/bin/bash
# Richtet den Wartungskanal auf einem Xubuntu-Client ein: Benutzer slmc-maint, SSH-Schluessel mit
# Forced-Command, sudo nur fuer vier feste Aufrufe. Aufruf im Repository: sudo bash client/install-maintenance-client.sh SERVER_SCHLUESSEL.pub
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausfuehren'; exit 1; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
key_file=${1:-}
[[ -n "$key_file" && -f "$key_file" && -r "$key_file" ]] || { echo "Verwendung: $0 OEFFENTLICHER_SCHLUESSEL.pub" >&2; exit 1; }
ssh-keygen -lf "$key_file" >/dev/null || { echo 'Keine gueltige oeffentliche SSH-Schluesseldatei.' >&2; exit 1; }
[[ $(grep -c . "$key_file") == 1 ]] || { echo 'Die Schluesseldatei muss genau einen Schluessel enthalten.' >&2; exit 1; }
for f in schullinux-maint schullinux-maint-gate; do [[ -f "$here/$f" ]] || { echo "Fehlt: $here/$f" >&2; exit 1; }; done
id slmc-maint >/dev/null 2>&1 || useradd --system --home-dir /nonexistent --no-create-home --shell /bin/bash slmc-maint
passwd -l slmc-maint >/dev/null
install -d -m 755 -o root -g root /usr/local/libexec /etc/ssh/authorized_keys
install -m 755 -o root -g root "$here/schullinux-maint" /usr/local/libexec/schullinux-maint
install -m 755 -o root -g root "$here/schullinux-maint-gate" /usr/local/libexec/schullinux-maint-gate
pub=$(tr -d '\r\n' <"$key_file")
tmp=; sudo_tmp=; trap 'rm -f "$tmp" "$sudo_tmp"' EXIT
tmp=$(mktemp)
printf 'restrict,command="/usr/local/libexec/schullinux-maint-gate" %s\n' "$pub" >"$tmp"
# sshd liest die Datei mit den Rechten des Kontos; sie ist root-eigen und fuer alle lesbar (nur oeffentlicher Schluessel).
install -m 644 -o root -g root "$tmp" /etc/ssh/authorized_keys/slmc-maint
sudo_tmp=$(mktemp)
cat >"$sudo_tmp" <<'EOF'
slmc-maint ALL=(root) NOPASSWD: /usr/local/libexec/schullinux-maint status, /usr/local/libexec/schullinux-maint check, /usr/local/libexec/schullinux-maint upgrade, /usr/local/libexec/schullinux-maint reboot
EOF
visudo -cf "$sudo_tmp" >/dev/null || { echo 'sudoers-Regel ungueltig' >&2; exit 1; }
install -m 440 -o root -g root "$sudo_tmp" /etc/sudoers.d/schullinux-maint
cat >/etc/ssh/sshd_config.d/schullinux-maint.conf <<'EOF'
Match User slmc-maint
  AuthorizedKeysFile /etc/ssh/authorized_keys/slmc-maint
  PasswordAuthentication no
  KbdInteractiveAuthentication no
  DisableForwarding yes
  AllowTcpForwarding no
  X11Forwarding no
  PermitTTY no
  PermitUserRC no
Match all
EOF
sshd -t
systemctl reload ssh
echo 'Wartungskanal eingerichtet (Benutzer slmc-maint, Aktionen: status, check, upgrade, reboot).'
