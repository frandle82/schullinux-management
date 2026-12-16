#!/bin/bash
# Richtet den Wartungskanal auf einem Xubuntu-Client ein: Benutzer slmc-maint, SSH-Schluessel mit
# Forced-Command, sudo nur fuer feste Aufrufe. Aufruf im Repository: sudo bash client/install-maintenance-client.sh SERVER_SCHLUESSEL.pub [SCHULNETZ...]
# Mit SCHULNETZ (z. B. 10.1.1.0/24) wird zusaetzlich die Internetsperre eingerichtet; weitere Argumente
# sind Netze oder interne Namensendungen (z. B. schule.lan), die waehrend der Sperre aufloesbar bleiben.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausfuehren'; exit 1; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
key_file=${1:-}
[[ -n "$key_file" && -f "$key_file" && -r "$key_file" ]] || { echo "Verwendung: $0 OEFFENTLICHER_SCHLUESSEL.pub" >&2; exit 1; }
ssh-keygen -lf "$key_file" >/dev/null || { echo 'Keine gueltige oeffentliche SSH-Schluesseldatei.' >&2; exit 1; }
[[ $(grep -c . "$key_file") == 1 ]] || { echo 'Die Schluesseldatei muss genau einen Schluessel enthalten.' >&2; exit 1; }
shift
for f in schullinux-maint schullinux-maint-gate schullinux-internet; do [[ -f "$here/$f" ]] || { echo "Fehlt: $here/$f" >&2; exit 1; }; done
if (($#)); then
 command -v nft >/dev/null || { echo 'nftables fehlt: apt-get install nftables' >&2; exit 1; }
 python3 -I -B -c 'import importlib.machinery,sys
loader=importlib.machinery.SourceFileLoader("internet",sys.argv[1])
ns={"__name__":"internet"};exec(loader.get_code("internet"),ns);ns["parse_conf"]("\n".join(sys.argv[2:]))' "$here/schullinux-internet" "$@" || { echo 'Ungueltiges Schulnetz oder Namensendung' >&2; exit 1; }
 ! grep -Eq '^hosts:.*[[:space:]]resolve([[:space:]]|$)' /etc/nsswitch.conf || echo 'WARNUNG: nsswitch.conf nutzt "resolve"; Namensaufloesung umgeht dann den DNS-Filter.' >&2
fi
id slmc-maint >/dev/null 2>&1 || useradd --system --home-dir /nonexistent --no-create-home --shell /bin/bash slmc-maint
passwd -l slmc-maint >/dev/null
install -d -m 755 -o root -g root /usr/local/libexec /etc/ssh/authorized_keys
install -m 755 -o root -g root "$here/schullinux-maint" /usr/local/libexec/schullinux-maint
install -m 755 -o root -g root "$here/schullinux-maint-gate" /usr/local/libexec/schullinux-maint-gate
install -m 755 -o root -g root "$here/schullinux-internet" /usr/local/libexec/schullinux-internet
if (($#)); then
 printf '%s\n' "$@" >/etc/schullinux-internet.conf
 chmod 644 /etc/schullinux-internet.conf
fi
# Regeln und Filter getrennt: Die Regeln stehen vor dem Anmeldebildschirm; scheitert das, startet er nicht.
cat >/etc/systemd/system/schullinux-internet-rules.service <<'EOF'
[Unit]
Description=SchulLinux Internetsperre (Firewall-Regeln)
ConditionPathExists=/var/lib/schullinux-internet/domains
After=nftables.service
PartOf=nftables.service
Before=lightdm.service display-manager.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/libexec/schullinux-internet apply
[Install]
WantedBy=multi-user.target
EOF
# Ohne IPv6 im Kernel darf keine [::1]-Zeile stehen, sonst startet der ganze Socket nicht.
{
 printf '[Unit]\nDescription=SchulLinux Internetfilter (Ports)\n[Socket]\nFreeBind=yes\n'
 addresses=(127.0.0.1)
 [[ ! -e /proc/net/if_inet6 ]] || addresses+=('[::1]')
 for a in "${addresses[@]}"; do printf 'ListenStream=%s:812\nListenStream=%s:813\nListenDatagram=%s:813\n' "$a" "$a" "$a"; done
 printf '[Install]\nWantedBy=sockets.target\n'
} >/etc/systemd/system/schullinux-internet.socket
cat >/etc/systemd/system/schullinux-internet.service <<'EOF'
[Unit]
Description=SchulLinux Internetfilter
StartLimitIntervalSec=0
[Service]
ExecStart=/usr/local/libexec/schullinux-internet proxy
DynamicUser=yes
Restart=on-failure
RestartSec=2
EOF
# Bewusst kein Requires=: ein Neustart der Regel-Unit wuerde sonst LightDM und damit die Sitzung beenden.
install -d -m 755 /etc/systemd/system/lightdm.service.d
printf '[Unit]\nWants=schullinux-internet-rules.service\nAfter=schullinux-internet-rules.service\n[Service]\nExecStartPre=/usr/local/libexec/schullinux-internet check\n' >/etc/systemd/system/lightdm.service.d/schullinux-internet.conf
if [[ -f /etc/schullinux-internet.conf && -d /etc/polkit-1/rules.d ]]; then
 # Eigene VPN- oder WLAN-Profile des Schuelerkontos wuerden die Sperre umgehen.
 cat >/etc/polkit-1/rules.d/49-schullinux-internet.rules <<'EOF'
polkit.addRule(function(action, subject) {
 if (subject.user == "schueler" && (action.id.indexOf("org.freedesktop.NetworkManager.settings.modify.") == 0 ||
     action.id.indexOf("org.freedesktop.NetworkManager.wifi.share.") == 0)) return polkit.Result.NO;
});
EOF
 chmod 644 /etc/polkit-1/rules.d/49-schullinux-internet.rules
fi
systemctl daemon-reload
if [[ -f /etc/schullinux-internet.conf ]]; then
 systemctl enable schullinux-internet-rules.service
 systemctl enable schullinux-internet.socket
 # Geaenderte Ports werden erst nach einem Neustart des Sockets uebernommen.
 systemctl stop schullinux-internet.socket schullinux-internet.service
 systemctl start schullinux-internet.socket
 # Laeuft die Sperre bereits, uebernehmen Regeln und Filter den neuen Stand.
 # Laeuft die Sperre, gelten geaenderte Netze sofort.
 [[ ! -e /var/lib/schullinux-internet/domains ]] || /usr/local/libexec/schullinux-internet apply
fi
pub=$(tr -d '\r\n' <"$key_file")
tmp=; sudo_tmp=; trap 'rm -f "$tmp" "$sudo_tmp"' EXIT
tmp=$(mktemp)
printf 'restrict,command="/usr/local/libexec/schullinux-maint-gate" %s\n' "$pub" >"$tmp"
# sshd liest die Datei mit den Rechten des Kontos; sie ist root-eigen und fuer alle lesbar (nur oeffentlicher Schluessel).
install -m 644 -o root -g root "$tmp" /etc/ssh/authorized_keys/slmc-maint
sudo_tmp=$(mktemp)
cat >"$sudo_tmp" <<'EOF'
slmc-maint ALL=(root) NOPASSWD: /usr/local/libexec/schullinux-maint status, /usr/local/libexec/schullinux-maint check, /usr/local/libexec/schullinux-maint upgrade, /usr/local/libexec/schullinux-maint reboot, /usr/local/libexec/schullinux-maint internet-on, /usr/local/libexec/schullinux-maint internet-off, /usr/local/libexec/schullinux-maint internet-status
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
echo 'Wartungskanal eingerichtet (Benutzer slmc-maint, Aktionen: status, check, upgrade, reboot, internet-on/off/status).'
