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
 profil) apt-get install -y rsync; install -d -m 700 /opt/schule/musterprofil; install -m 755 profilctl /usr/local/sbin/schulprofil; install -m 644 schulprofil.service /etc/systemd/system/; install -d /etc/systemd/system/lightdm.service.d; install -m 644 lightdm-reset.conf /etc/systemd/system/lightdm.service.d/; systemctl daemon-reload;;
 *) echo 'Module: basis | passwort | informatik | wine | localsend DATEI.deb | veyon | profil'; exit 2;;
esac
