#!/bin/bash
# Installiert oder erneuert das Profilwerkzeug (schulprofil) samt Dienst, LightDM-Kopplung und Linger-Verbot.
# Benutzt von "setup.sh profil" und, für ein vorhandenes veraltetes Werkzeug, von install-transfer-client.sh.
# Schaltet den Profilreset weder ein noch aus und berührt weder Musterprofil noch gesicherte Abgaben.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausführen' >&2; exit 1; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
for d in profilctl schulprofil.service lightdm-reset.conf; do [[ -f $here/$d ]] || { echo "Fehlt: $here/$d" >&2; exit 1; }; done
install -d -m 700 /var/lib/schulprofil /var/lib/schulprofil/abgaben
# Vorherige Fassung aufheben (nur für root lesbar).
if [[ -e /usr/local/sbin/schulprofil ]]; then
 alt=$(mktemp -d "/var/lib/schulprofil/vorher-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
 cp -a /usr/local/sbin/schulprofil "$alt/"
 for d in /etc/systemd/system/schulprofil.service /etc/systemd/system/lightdm.service.d/lightdm-reset.conf; do [[ ! -e $d ]] || cp -a "$d" "$alt/"; done
fi
install -m 644 "$here/schulprofil.service" /etc/systemd/system/
install -d /etc/systemd/system/lightdm.service.d
install -m 644 "$here/lightdm-reset.conf" /etc/systemd/system/lightdm.service.d/
# Schüler darf kein linger einschalten (Prozesse ohne Anmeldung).
mkdir -p /etc/polkit-1/rules.d
cat >/etc/polkit-1/rules.d/49-schulprofil-linger.rules <<'REGEL'
polkit.addRule(function(action, subject) {
  if (subject.user == "schueler" && (action.id == "org.freedesktop.login1.set-self-linger" || action.id == "org.freedesktop.login1.set-user-linger")) {
    return polkit.Result.NO;
  }
});
REGEL
chmod 644 /etc/polkit-1/rules.d/49-schulprofil-linger.rules
install -m 755 "$here/profilctl" /usr/local/sbin/schulprofil
systemctl daemon-reload
