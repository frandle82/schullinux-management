#!/bin/bash
# Richtet den SchulLinux-Agenten auf einem Xubuntu-Client ein und registriert ihn.
# Aufruf: sudo bash client/install-agent-client.sh https://SERVER:8443 SERVER_TLS.crt
# Ein bereits registrierter Client wird nur aktualisiert (Zertifikate und Registrierung bleiben); mit NEU=1 davor neu registrieren.
# Fernsteuerung: FERNSTEUERUNG=1 schaltet sie frei, FERNSTEUERUNG=0 sperrt sie; ohne Angabe bleibt alles, wie es ist.
# SERVER_TLS.crt ist eine Kopie von /etc/schullinux/tls.crt des Servers (nur das Zertifikat, nie der Schluessel).
# Der Registrierungs-Token wird abgefragt (Geraete -> "Agent registrieren"), er steht nie auf der Befehlszeile.
# Zentrale Agent-Updates: schullinux-updater, Pruefschluessel und Dienstdateien werden mitinstalliert (SCHULLINUX_NO_UPDATER=1 laesst sie weg).
# Rueckrollen: Jede ersetzte Datei wird vorher als DATEI.bak gesichert. Startet der Dienst nicht, stellt das Skript die
# vorherigen Dateien wieder her; neu angelegte Dateien werden entfernt.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausfuehren'; exit 1; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
server=${1:-}; cert=${2:-}
[[ "$server" == https://* && -f "$cert" ]] || { echo "Verwendung: $0 https://SERVER:8443 SERVER_TLS.crt" >&2; exit 1; }
control=${FERNSTEUERUNG:-}; control_file=/etc/schullinux-remote-control
[[ -z "$control" || "$control" == 0 || "$control" == 1 ]] || { echo 'FERNSTEUERUNG muss 0 oder 1 sein.' >&2; exit 1; }
# Das Sperren haengt von nichts Weiterem ab: sofort, auch wenn spaeter etwas fehlschlaegt.
if [[ "$control" == 0 ]]; then rm -f "$control_file"; echo 'Fernsteuerung gesperrt.'; fi
for f in schullinux-agent schullinux-helper schullinux-session-agent schullinux-unlock units/schullinux-agent.service units/schullinux-helper.socket "units/schullinux-helper@.service"; do [[ -f "$here/$f" ]] || { echo "Fehlt: $here/$f" >&2; exit 1; }; done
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
# Abmelden, Neustart und Herunterfahren laufen ueber systemd; ohne diese Werkzeuge gaebe es nur halbe Aktionen.
for tool in systemctl systemd-run loginctl runuser; do
 command -v "$tool" >/dev/null || { echo "$tool fehlt (Pakete systemd und util-linux): ohne sie arbeitet der Agent nicht." >&2; exit 1; }
done
command -v xdg-open >/dev/null || echo 'Hinweis: xdg-open fehlt, Webseiten koennen nicht geoeffnet werden: apt-get install xdg-utils' >&2
openssl x509 -in "$cert" -noout || { echo 'Keine gueltige Zertifikatsdatei.' >&2; exit 1; }
id slmc-agent >/dev/null 2>&1 || useradd --system --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin slmc-agent
work=$(mktemp -d)
restore=(); fresh=()
rollback() {
 trap - ERR
 echo 'Fehler: stelle die vorherigen Agent-Dateien wieder her.' >&2
 local f
 # ${a[@]+...}: auch eine leere Liste ist unter set -u und in aelteren Bash-Versionen zulaessig.
 for f in ${restore[@]+"${restore[@]}"}; do { cp -p -- "$f.bak" "$f.rb" && mv -f -- "$f.rb" "$f"; } || echo "Nicht wiederhergestellt: $f (Sicherung: $f.bak)" >&2; done
 for f in ${fresh[@]+"${fresh[@]}"}; do rm -f -- "$f" "$f.new"; done
 rm -rf -- "$work"
 systemctl daemon-reload || true
 systemctl restart schullinux-agent.service || true
 exit 1
}
trap rollback ERR
# put MODUS QUELLE ZIEL: sichert eine abweichende Vorversion als ZIEL.bak (nur dann, damit ein zweiter Lauf mit
# denselben Dateien die Sicherung der echten Vorversion nicht ueberschreibt) und ersetzt dann atomar.
put() {
 local mode=$1 src=$2 dst=$3
 if [[ -e "$dst" ]]; then
  if ! cmp -s "$src" "$dst"; then
   cp -p -- "$dst" "$dst.bak.new"
   mv -f -- "$dst.bak.new" "$dst.bak"
   restore+=("$dst")
  fi
 else
  fresh+=("$dst")
 fi
 install -m "$mode" -o root -g root "$src" "$dst.new"
 mv -f -- "$dst.new" "$dst"
}
install -d -m 755 -o root -g root /usr/local/libexec /usr/local/sbin
# Vorabprüfung vor der ersten Änderung: Fehlt etwas, bleibt das System unverändert (ein exit nach den ersten put-Aufrufen löste keinen Rollback aus).
updater=${SCHULLINUX_NO_UPDATER:-0}
if [[ "$updater" != 1 ]]; then
 [[ -f "$here/schullinux-updater" ]] || { echo "Fehlt: $here/schullinux-updater" >&2; exit 1; }
 trust="$here/trust"; [[ -d "$trust" ]] || trust="$here/../deployment/trust"
 compgen -G "$trust/*.pub" >/dev/null || { echo "Keine Pruefschluessel (*.pub) in $trust" >&2; exit 1; }
fi
put 755 "$here/schullinux-agent" /usr/local/libexec/schullinux-agent
put 755 "$here/schullinux-helper" /usr/local/libexec/schullinux-helper
put 755 "$here/schullinux-session-agent" /usr/local/libexec/schullinux-session-agent
# Notfallfreigabe der Sperren: nur fuer root (die Datei fuer die Sitzung legt der Befehl selbst an).
put 750 "$here/schullinux-unlock" /usr/local/sbin/schullinux-unlock
if [[ "$updater" != 1 ]]; then
 put 755 "$here/schullinux-updater" /usr/local/libexec/schullinux-updater
 install -d -m 755 -o root -g root /etc/schullinux-update /etc/schullinux-update/trust
 for key in "$trust"/*.pub; do
  # Dauerhaft widerrufene Schluessel (/etc/schullinux-update/revoked) werden auch von einem aelteren Installer nicht wieder vertraut.
  id=$(openssl pkey -pubin -in "$key" -outform DER 2>/dev/null | sha256sum | cut -c1-16) || id=
  if [[ -n "$id" && -f /etc/schullinux-update/revoked ]] && grep -qx "$id" /etc/schullinux-update/revoked; then
   echo "Pruefschluessel $id ist widerrufen und wird nicht eingetragen."
   continue
  fi
  put 644 "$key" "/etc/schullinux-update/trust/$(basename "$key")"
 done
fi
install -d -m 755 /etc/xdg/autostart
cat >"$work/autostart" <<'EOF'
[Desktop Entry]
Type=Application
Name=SchulLinux Sitzungs-Agent
Exec=/usr/local/libexec/schullinux-session-agent
NoDisplay=true
EOF
put 644 "$work/autostart" /etc/xdg/autostart/schullinux-session-agent.desktop
# Root-Helfer: nur der Agent darf den Socket oeffnen; der Agent selbst bleibt ohne Sonderrechte. Die Dienstdateien sind dieselben
# wie in den Update-Paketen (client/units), damit ein Update sie ohne Abweichung ersetzen kann.
put 644 "$here/units/schullinux-helper.socket" /etc/systemd/system/schullinux-helper.socket
put 644 "$here/units/schullinux-helper@.service" /etc/systemd/system/schullinux-helper@.service
install -d -m 700 -o slmc-agent -g slmc-agent /var/lib/schullinux-agent
put 644 "$cert" /etc/schullinux-agent-server.crt
if [[ ${NEU:-0} != 1 && -s /var/lib/schullinux-agent/agent.json && -s /var/lib/schullinux-agent/client.crt ]]; then
 echo 'Bereits registriert; nur die Programme werden aktualisiert (neu registrieren: NEU=1).'
else
 IFS= read -rsp 'Registrierungs-Token: ' token; echo
 printf '%s\n' "$token" | runuser -u slmc-agent -- /usr/local/libexec/schullinux-agent enroll --server "$server" --server-cert /etc/schullinux-agent-server.crt
fi
put 644 "$here/units/schullinux-agent.service" /etc/systemd/system/schullinux-agent.service
systemctl daemon-reload
systemctl enable --now schullinux-helper.socket
systemctl enable schullinux-agent.service
systemctl restart schullinux-agent.service
# Der Dienst muss laufen bleiben: ein sofortiger Absturz (Restart=on-failure, RestartSec=10) zeigt sich als "activating".
for _ in 1 2 3 4 5; do
 sleep 1
 systemctl is-active --quiet schullinux-agent.service || { echo 'Der Agent-Dienst laeuft nicht.' >&2; rollback; }
done
trap - ERR
rm -rf -- "$work"
# Erst zum Schluss: Ein abgebrochener Lauf schaltet nichts frei. Der Agent prueft die Datei bei jeder Meldung.
if [[ "$control" == 1 ]]; then
 rm -f "$control_file"
 : >"$control_file"
 chmod 644 "$control_file"
 echo 'Fernsteuerung freigeschaltet (nutzbar nach der naechsten Anmeldung des Schuelers).'
fi
[[ -f /etc/schullinux-internet.conf ]] || echo 'Hinweis: Fuer die Internetsperre fehlt der Filter (install-maintenance-client.sh SCHLUESSEL.pub SCHULNETZ).'
echo 'Hinweis: Neue Unterrichtsaktionen (Sperren, Nachricht, Programme) stehen nach der naechsten Anmeldung des Schuelers bereit; vorherige Dateien liegen als *.bak vor.'
echo 'Notfallfreigabe der Sperren am Client: sudo schullinux-unlock'
echo 'Agent eingerichtet. Im Dashboard erscheint das Geraet nach etwa 30 Sekunden als "Agent verbunden".'
