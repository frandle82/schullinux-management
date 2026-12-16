#!/bin/bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root starten'; exit 1; }
cd "$(dirname "$0")"
set_student_password() {
 id schueler >/dev/null 2>&1 || { echo "Schülerkonto fehlt; zuerst basis ausführen"; exit 1; }
 passwd schueler
}
case ${1:-} in
 basis) apt-get update; apt-get install -y rsync xfce4-whiskermenu-plugin xfce4-pulseaudio-plugin xfce4-power-manager papirus-icon-theme arc-theme fonts-liberation libreoffice libreoffice-l10n-de firefox; id schueler >/dev/null 2>&1 || adduser --disabled-password --gecos '' schueler; set_student_password;;
 passwort) set_student_password;;
 informatik) apt-get install -y openjdk-21-jdk python3 thonny sqlite3 sqlitebrowser dia geany swi-prolog;;
 wine) apt-get install -y --no-install-recommends wine64;;
 localsend) [[ -f ${2:-} ]]; apt-get install "$(realpath "$2")";;
 veyon) apt-get install -y veyon; systemctl enable --now veyon.service;;
 profil) apt-get install -y rsync python3
  install -d -m 700 /opt/schule/musterprofil /var/lib/schulprofil /var/lib/schulprofil/abgaben
  # Abgaben werden beim Reset nur umbenannt; dafür muss alles auf einem Dateisystem liegen.
  for d in /home/schueler /srv/schullinux-transfer/abgabe; do
   [[ ! -d $d || $(stat -c %d "$d") == "$(stat -c %d /var/lib/schulprofil/abgaben)" ]] || { echo "Nicht unterstützt: $d liegt auf einem anderen Dateisystem als /var/lib/schulprofil"; exit 1; }
  done
  install -m 755 profilctl /usr/local/sbin/schulprofil; install -m 644 schulprofil.service /etc/systemd/system/; install -d /etc/systemd/system/lightdm.service.d; install -m 644 lightdm-reset.conf /etc/systemd/system/lightdm.service.d/
  # Schüler darf kein linger einschalten (Prozesse ohne Anmeldung).
  mkdir -p /etc/polkit-1/rules.d
  cat >/etc/polkit-1/rules.d/49-schulprofil-linger.rules <<'EOF'
polkit.addRule(function(action, subject) {
  if (subject.user == "schueler" && (action.id == "org.freedesktop.login1.set-self-linger" || action.id == "org.freedesktop.login1.set-user-linger")) {
    return polkit.Result.NO;
  }
});
EOF
  chmod 644 /etc/polkit-1/rules.d/49-schulprofil-linger.rules
  systemctl daemon-reload;;
 *) echo 'Module: basis | passwort | informatik | wine | localsend DATEI.deb | veyon | profil'; exit 2;;
esac
