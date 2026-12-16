#!/bin/bash
# Richtet den SchulLinux-Agenten auf einem Xubuntu-Client ein und registriert ihn.
# Aufruf: sudo bash client/install-agent-client.sh https://SERVER:8443 SERVER_TLS.crt
# Ein bereits registrierter Client wird nur aktualisiert; mit NEU=1 davor neu registrieren.
# Fernsteuerung: FERNSTEUERUNG=1 schaltet sie frei, FERNSTEUERUNG=0 sperrt sie; ohne Angabe bleibt alles, wie es ist.
# SERVER_TLS.crt ist eine Kopie von /etc/schullinux/tls.crt des Servers (nur das Zertifikat, nie der Schluessel).
# Der Registrierungs-Token wird abgefragt (Geraete -> "Agent registrieren"), er steht nie auf der Befehlszeile.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausfuehren'; exit 1; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
server=${1:-}; cert=${2:-}
[[ "$server" == https://* && -f "$cert" ]] || { echo "Verwendung: $0 https://SERVER:8443 SERVER_TLS.crt" >&2; exit 1; }
control=${FERNSTEUERUNG:-}; control_file=/etc/schullinux-remote-control
[[ -z "$control" || "$control" == 0 || "$control" == 1 ]] || { echo 'FERNSTEUERUNG muss 0 oder 1 sein.' >&2; exit 1; }
# Das Sperren haengt von nichts Weiterem ab: sofort, auch wenn spaeter etwas fehlschlaegt.
if [[ "$control" == 0 ]]; then rm -f "$control_file"; echo 'Fernsteuerung gesperrt.'; fi
for f in schullinux-agent schullinux-helper schullinux-session-agent; do [[ -f "$here/$f" ]] || { echo "Fehlt: $here/$f" >&2; exit 1; }; done
python3 -I -c 'import gi
for n in ("Gst","GstWebRTC","GstSdp","Gtk"): gi.require_version(n,"3.0" if n=="Gtk" else "1.0")
from gi.repository import Gst
Gst.init(None)
raise SystemExit(0 if all(Gst.ElementFactory.find(e) for e in ("ximagesrc","x264enc","webrtcbin","nicesrc","dtlsenc","srtpenc","h264parse","rtph264pay")) else 1)' 2>/dev/null \
 || { echo 'Pakete fuer die Live-Ansicht fehlen: apt-get install python3-gi gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-bad-1.0 gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-x gstreamer1.0-nice' >&2; exit 1; }
if [[ "$control" == 1 || ( -z "$control" && -f "$control_file" ) ]]; then
 python3 -I -c 'import ctypes, gi
gi.require_version("Gst","1.0")
from gi.repository import Gst
Gst.init(None)
for name in ("libX11.so.6","libXtst.so.6","libXext.so.6"): ctypes.CDLL(name)
raise SystemExit(0 if all(Gst.ElementFactory.find(e) for e in ("sctpenc","sctpdec")) else 1)' 2>/dev/null \
  || { echo 'Fuer die Fernsteuerung fehlen Pakete: apt-get install libx11-6 libxtst6 libxext6 gstreamer1.0-plugins-bad' >&2; [[ "$control" != 1 ]] || exit 1; }
fi
command -v openssl >/dev/null || { echo 'openssl fehlt: apt-get install openssl' >&2; exit 1; }
openssl x509 -in "$cert" -noout || { echo 'Keine gueltige Zertifikatsdatei.' >&2; exit 1; }
id slmc-agent >/dev/null 2>&1 || useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin slmc-agent
install -d -m 755 -o root -g root /usr/local/libexec
install -m 755 -o root -g root "$here/schullinux-agent" /usr/local/libexec/schullinux-agent
install -m 755 -o root -g root "$here/schullinux-helper" /usr/local/libexec/schullinux-helper
install -m 755 -o root -g root "$here/schullinux-session-agent" /usr/local/libexec/schullinux-session-agent
install -d -m 755 /etc/xdg/autostart
cat >/etc/xdg/autostart/schullinux-session-agent.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=SchulLinux Sitzungs-Agent
Exec=/usr/local/libexec/schullinux-session-agent
NoDisplay=true
EOF
chmod 644 /etc/xdg/autostart/schullinux-session-agent.desktop
# Root-Helfer: nur der Agent darf den Socket oeffnen; der Agent selbst bleibt ohne Sonderrechte.
cat >/etc/systemd/system/schullinux-helper.socket <<'EOF'
[Unit]
Description=SchulLinux Root-Helfer (Socket)
[Socket]
ListenStream=/run/schullinux-helper.sock
SocketUser=slmc-agent
SocketGroup=slmc-agent
SocketMode=0600
Accept=yes
MaxConnections=4
[Install]
WantedBy=sockets.target
EOF
cat >/etc/systemd/system/schullinux-helper@.service <<'EOF'
[Unit]
Description=SchulLinux Root-Helfer
[Service]
ExecStart=/usr/local/libexec/schullinux-helper
StandardInput=socket
StandardOutput=socket
StandardError=journal
RuntimeMaxSec=120
EOF
install -d -m 700 -o slmc-agent -g slmc-agent /var/lib/schullinux-agent
install -m 644 -o root -g root "$cert" /etc/schullinux-agent-server.crt
if [[ ${NEU:-0} != 1 && -s /var/lib/schullinux-agent/agent.json && -s /var/lib/schullinux-agent/client.crt ]]; then
 echo 'Bereits registriert; nur die Programme werden aktualisiert (neu registrieren: NEU=1).'
else
 IFS= read -rsp 'Registrierungs-Token: ' token; echo
 printf '%s\n' "$token" | runuser -u slmc-agent -- /usr/local/libexec/schullinux-agent enroll --server "$server" --server-cert /etc/schullinux-agent-server.crt
fi
cat >/etc/systemd/system/schullinux-agent.service <<'EOF'
[Unit]
Description=SchulLinux Agent
After=network-online.target
Wants=network-online.target
[Service]
User=slmc-agent
ExecStart=/usr/local/libexec/schullinux-agent run
Restart=on-failure
RestartSec=10
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
RuntimeDirectory=schullinux-agent
RuntimeDirectoryMode=0755
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now schullinux-helper.socket
systemctl enable schullinux-agent.service
systemctl restart schullinux-agent.service
# Erst zum Schluss: Ein abgebrochener Lauf schaltet nichts frei. Der Agent prueft die Datei bei jeder Meldung.
if [[ "$control" == 1 ]]; then
 rm -f "$control_file"
 : >"$control_file"
 chmod 644 "$control_file"
 echo 'Fernsteuerung freigeschaltet (nutzbar nach der naechsten Anmeldung des Schuelers).'
fi
[[ -f /etc/schullinux-internet.conf ]] || echo 'Hinweis: Fuer die Internetsperre fehlt der Filter (install-maintenance-client.sh SCHLUESSEL.pub SCHULNETZ).'
echo 'Agent eingerichtet. Im Dashboard erscheint das Geraet nach etwa 30 Sekunden als "Agent verbunden".'
